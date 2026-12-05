from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import logging
import re

from django.conf import settings
from django.core.mail import get_connection, send_mail
from django.db import close_old_connections, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from apps.accounts.models import InvitationOutbox, PasswordSetupToken, User
from apps.audit.services import log_audit

logger = logging.getLogger(__name__)

_OUTBOX_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="csl-outbox")
_STALE_PROCESSING_MINUTES = 5


def blacklist_user_refresh_tokens(user: User) -> None:
    """Revoke all outstanding refresh tokens for a user on password change, reset, or deactivation."""
    for tok in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=tok)


def sanitize_delivery_error(exc: Exception) -> str:
    """Return a concise non-secret error description stripped of any URLs or query parameters."""
    msg = re.sub(r"https?://\S+", "[url]", str(exc))
    msg = re.sub(r"(token|password|secret)=[^&\s]+", r"\1=[redacted]", msg, flags=re.IGNORECASE)
    return f"{type(exc).__name__}: {msg}"[:250]


def send_email_message(*, recipient_email: str, subject: str, body: str) -> tuple[bool, str]:
    """Send an email with explicit connection timeout; never raise unhandled exceptions."""
    try:
        conn = get_connection(timeout=getattr(settings, "EMAIL_TIMEOUT", 10), fail_silently=False)
        sent_count = send_mail(
            subject=subject,
            message=body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[recipient_email],
            connection=conn,
            fail_silently=False,
        )
        if sent_count > 0:
            return True, ""
        return False, "Email backend reported zero messages delivered."
    except Exception as exc:
        err = sanitize_delivery_error(exc)
        logger.warning("Email delivery failed (%s)", err)
        return False, err


def send_invitation_email(*, user: User, subject: str, body: str) -> bool:
    """Backward-compatible wrapper returning boolean delivery status without masking SMTP errors."""
    delivered, _ = send_email_message(recipient_email=user.email, subject=subject, body=body)
    return delivered


def build_invitation_email_body(*, body_prefix: str, setup_url: str, valid_hours: int) -> str:
    return (
        f"{body_prefix}\n\n"
        f"Set your password using this secure one-time link (valid for {valid_hours} hours):\n"
        f"{setup_url}\n"
    )


def _worker_run_outbox_item(outbox_id, raw_token: str | None = None) -> None:
    try:
        process_invitation_outbox_item(outbox_id, raw_token=raw_token)
    except Exception:
        logger.exception("Unhandled error processing InvitationOutbox id=%s", outbox_id)
    finally:
        close_old_connections()


def dispatch_invitation_outbox(outbox_id, *, raw_token: str | None = None) -> None:
    """Dispatch outbox delivery asynchronously in production or synchronously when configured."""
    if getattr(settings, "INVITATION_ASYNC_DISPATCH", True):
        _OUTBOX_EXECUTOR.submit(_worker_run_outbox_item, outbox_id, raw_token)
    else:
        process_invitation_outbox_item(outbox_id, raw_token=raw_token)


def enqueue_password_setup_invitation(
    user: User,
    *,
    subject: str,
    body_prefix: str,
    purpose: str = PasswordSetupToken.Purpose.SETUP,
    valid_hours: int = 48,
    dispatch: bool = True,
) -> InvitationOutbox:
    """Persist hashed token + PENDING outbox row atomically and schedule delivery strictly on commit."""
    now = timezone.now()
    InvitationOutbox.objects.filter(
        user=user,
        purpose=purpose,
        status__in=[InvitationOutbox.Status.PENDING, InvitationOutbox.Status.FAILED],
    ).update(
        status=InvitationOutbox.Status.FAILED,
        next_retry_at=None,
        last_error="Superseded by newer invitation.",
        updated_at=now,
    )
    token_obj, raw_token, _ = PasswordSetupToken.issue_for_user(
        user, purpose=purpose, valid_hours=valid_hours
    )
    outbox = InvitationOutbox.objects.create(
        user=user,
        token=token_obj,
        purpose=purpose,
        subject=subject,
        body_prefix=body_prefix,
        valid_hours=valid_hours,
        status=InvitationOutbox.Status.PENDING,
    )
    if dispatch:
        transaction.on_commit(lambda oid=outbox.id, tok=raw_token: dispatch_invitation_outbox(oid, raw_token=tok))
    return outbox


def process_invitation_outbox_item(
    outbox_id, *, raw_token: str | None = None, force: bool = False
) -> str | None:
    """Claim one outbox entry using SKIP LOCKED, send outside DB locks, and record SENT/FAILED."""
    now = timezone.now()
    stale_cutoff = now - timedelta(minutes=_STALE_PROCESSING_MINUTES)

    with transaction.atomic():
        eligible = Q(status=InvitationOutbox.Status.PENDING) | Q(
            status=InvitationOutbox.Status.PROCESSING, locked_at__lte=stale_cutoff
        )
        if force:
            eligible |= Q(status=InvitationOutbox.Status.FAILED)
        else:
            eligible |= Q(status=InvitationOutbox.Status.FAILED, next_retry_at__isnull=True) | Q(
                status=InvitationOutbox.Status.FAILED, next_retry_at__lte=now
            )

        item = (
            InvitationOutbox.objects.select_for_update(skip_locked=True)
            .select_related("user")
            .filter(id=outbox_id)
            .filter(eligible)
            .first()
        )
        if item is None:
            return None

        if not item.user.is_active:
            item.status = InvitationOutbox.Status.FAILED
            item.locked_at = None
            item.next_retry_at = None
            item.last_error = "Account is inactive."
            item.save(update_fields=["status", "locked_at", "next_retry_at", "last_error", "updated_at"])
            return item.status

        item.status = InvitationOutbox.Status.PROCESSING
        item.locked_at = now
        item.attempt_count += 1

        can_reuse_initial = (
            raw_token is not None
            and item.attempt_count == 1
            and item.token is not None
            and item.token.used_at is None
            and item.token.expires_at > now
        )
        if can_reuse_initial:
            token_obj = item.token
            setup_url = f"{settings.FRONTEND_BASE_URL}/setup-password?uid={item.user_id}&token={raw_token}"
        else:
            token_obj, _, setup_url = PasswordSetupToken.issue_for_user(
                item.user, purpose=item.purpose, valid_hours=item.valid_hours
            )
            item.token = token_obj

        item.save(update_fields=["status", "locked_at", "attempt_count", "token", "updated_at"])
        recipient_email = item.user.email
        subject = item.subject
        body = build_invitation_email_body(
            body_prefix=item.body_prefix, setup_url=setup_url, valid_hours=item.valid_hours
        )
        token_id = token_obj.id
        attempt_count = item.attempt_count
        max_attempts = item.max_attempts

    # Network SMTP I/O runs strictly outside database transactions/locks.
    delivered, err_msg = send_email_message(recipient_email=recipient_email, subject=subject, body=body)
    done_now = timezone.now()

    with transaction.atomic():
        item = InvitationOutbox.objects.select_for_update().get(id=outbox_id)
        if delivered:
            item.status = InvitationOutbox.Status.SENT
            item.sent_at = done_now
            item.locked_at = None
            item.next_retry_at = None
            item.last_error = ""
        else:
            PasswordSetupToken.objects.filter(id=token_id, used_at__isnull=True).update(used_at=done_now)
            item.status = InvitationOutbox.Status.FAILED
            item.locked_at = None
            item.last_error = err_msg or "Email delivery failed."
            if attempt_count < max_attempts:
                item.next_retry_at = done_now + timedelta(minutes=min(60, 2**attempt_count))
            else:
                item.next_retry_at = None
        item.save(update_fields=["status", "sent_at", "locked_at", "next_retry_at", "last_error", "updated_at"])
        return item.status


def process_pending_invitation_outbox(*, limit: int = 50, force: bool = False) -> dict:
    """Process due PENDING, retryable FAILED, and stale PROCESSING outbox records safely."""
    now = timezone.now()
    stale_cutoff = now - timedelta(minutes=_STALE_PROCESSING_MINUTES)
    due_q = (
        Q(status=InvitationOutbox.Status.PENDING)
        | Q(status=InvitationOutbox.Status.PROCESSING, locked_at__lte=stale_cutoff)
        | (
            Q(status=InvitationOutbox.Status.FAILED)
            if force
            else Q(status=InvitationOutbox.Status.FAILED, next_retry_at__lte=now)
        )
    )
    candidate_ids = list(
        InvitationOutbox.objects.filter(due_q).order_by("created_at").values_list("id", flat=True)[:limit]
    )
    counts = {"processed": 0, "sent": 0, "failed": 0, "skipped": 0}
    for oid in candidate_ids:
        result = process_invitation_outbox_item(oid, force=force)
        if result is None:
            counts["skipped"] += 1
        elif result == InvitationOutbox.Status.SENT:
            counts["processed"] += 1
            counts["sent"] += 1
        else:
            counts["processed"] += 1
            counts["failed"] += 1
    return counts


def resend_user_invitation(
    user: User,
    *,
    subject: str,
    body_prefix: str,
    request=None,
    college_id=None,
    batch_id=None,
) -> InvitationOutbox:
    """Idempotently enqueue a fresh setup invitation for an active user who has not yet set their password."""
    with transaction.atomic():
        locked_user = User.objects.select_for_update().get(id=user.id)
        if not locked_user.is_active:
            raise ValidationError({"detail": "Cannot send invitation to an inactive account."})
        if not locked_user.must_change_password:
            raise ValidationError(
                {"detail": "Account password has already been set. Use Reset Password instead."}
            )

        now = timezone.now()
        recent_inflight = (
            InvitationOutbox.objects.filter(
                user=locked_user,
                purpose=PasswordSetupToken.Purpose.SETUP,
                status__in=[InvitationOutbox.Status.PENDING, InvitationOutbox.Status.PROCESSING],
                created_at__gte=now - timedelta(seconds=15),
            )
            .order_by("-created_at")
            .first()
        )
        if recent_inflight is not None:
            return recent_inflight

        outbox = enqueue_password_setup_invitation(
            locked_user,
            subject=subject,
            body_prefix=body_prefix,
            purpose=PasswordSetupToken.Purpose.SETUP,
            valid_hours=48,
            dispatch=True,
        )
        log_audit(
            action="ACCOUNT_INVITATION_RESENT",
            target_type="User",
            target_id=locked_user.id,
            college_id=college_id,
            batch_id=batch_id,
            after_data={"outbox_id": str(outbox.id)},
            request=request,
        )
        return outbox


def extract_latest_invitation_meta(user: User) -> dict:
    """Read latest outbox delivery metadata without emitting extra queries when prefetched."""
    transient = getattr(user, "_latest_outbox", None)
    if transient is None:
        prefetched = getattr(user, "_prefetched_objects_cache", {})
        if "invitation_outbox_entries" in prefetched:
            entries = list(prefetched["invitation_outbox_entries"])
            transient = entries[0] if entries else None
        else:
            transient = user.invitation_outbox_entries.order_by("-created_at").first()

    if transient is None:
        return {
            "invitation_delivery_status": None,
            "invitation_last_error": None,
            "invitation_sent_at": None,
            "invitation_email_sent": None,
        }
    return {
        "invitation_delivery_status": transient.status,
        "invitation_last_error": transient.last_error or None,
        "invitation_sent_at": transient.sent_at,
        "invitation_email_sent": (
            True
            if transient.status == InvitationOutbox.Status.SENT
            else False
            if transient.status == InvitationOutbox.Status.FAILED
            else None
        ),
    }


def issue_password_setup_invitation(
    user: User,
    *,
    subject: str,
    body_prefix: str,
    purpose: str = PasswordSetupToken.Purpose.SETUP,
    valid_hours: int = 48,
) -> bool:
    """Synchronous bounded-timeout helper preserved for explicit reset flows and compatibility."""
    token_obj, _, setup_url = PasswordSetupToken.issue_for_user(
        user, purpose=purpose, valid_hours=valid_hours
    )
    body = build_invitation_email_body(body_prefix=body_prefix, setup_url=setup_url, valid_hours=valid_hours)
    delivered = send_invitation_email(user=user, subject=subject, body=body)
    if not delivered:
        token_obj.used_at = timezone.now()
        token_obj.save(update_fields=["used_at"])
    return delivered


def issue_password_reset_invitation(user: User, request=None, college_id=None, batch_id=None) -> bool:
    """Reset password, revoke existing tokens, and deliver one-time setup link strictly via email."""
    user.set_unusable_password()
    user.must_change_password = True
    user.save(update_fields=["password", "must_change_password", "updated_at"])
    blacklist_user_refresh_tokens(user)

    delivered = issue_password_setup_invitation(
        user,
        subject="CSL Platform — Password Reset Invitation",
        body_prefix=f"Hello {user.full_name},\n\nAn administrator triggered a password reset for your CSL Platform account.",
        purpose=PasswordSetupToken.Purpose.RESET,
        valid_hours=48,
    )
    log_audit(
        action="ADMIN_TRIGGERED_PASSWORD_RESET",
        target_type="User",
        target_id=user.id,
        college_id=college_id,
        batch_id=batch_id,
        after_data={"email_delivered": delivered},
        request=request,
    )
    return delivered
