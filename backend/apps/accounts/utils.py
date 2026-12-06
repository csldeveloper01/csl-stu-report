from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import logging
import re
import urllib.request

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
    msg = re.sub(r"(token|password|secret|api_?key)=[^&\s]+", r"\1=[redacted]", msg, flags=re.IGNORECASE)
    return f"{type(exc).__name__}: {msg}"[:250]


def _send_via_https_provider(*, recipient_email: str, subject: str, body: str, provider: str) -> tuple[bool, str]:
    api_key = getattr(settings, "EMAIL_API_KEY", "")
    if not api_key:
        return False, f"EMAIL_PROVIDER={provider} is missing EMAIL_API_KEY."
    timeout = getattr(settings, "EMAIL_TIMEOUT", 10)
    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", "")

    if provider == "resend":
        url = "https://api.resend.com/emails"
        payload = {"from": from_email, "to": [recipient_email], "subject": subject, "text": body}
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    elif provider == "brevo":
        url = "https://api.brevo.com/v3/smtp/email"
        payload = {
            "sender": {"email": from_email},
            "to": [{"email": recipient_email}],
            "subject": subject,
            "textContent": body,
        }
        headers = {"api-key": api_key, "Content-Type": "application/json"}
    else:
        return False, f"Unsupported EMAIL_PROVIDER '{provider}'."

    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if 200 <= resp.status < 300:
                return True, ""
            return False, f"HTTPS provider {provider} returned HTTP {resp.status}."
    except Exception as exc:
        err = sanitize_delivery_error(exc)
        logger.warning("HTTPS email delivery failed (%s)", err)
        return False, err


def send_email_message(*, recipient_email: str, subject: str, body: str) -> tuple[bool, str]:
    """Send an email via configured SMTP/HTTPS transport with strict production misconfig guards."""
    provider = getattr(settings, "EMAIL_PROVIDER", "django").lower()
    if provider in ("resend", "brevo"):
        return _send_via_https_provider(
            recipient_email=recipient_email, subject=subject, body=body, provider=provider
        )

    backend = getattr(settings, "EMAIL_BACKEND", "")
    if (
        not settings.DEBUG
        and not getattr(settings, "RUNNING_TESTS", False)
        and backend.endswith("console.EmailBackend")
    ):
        err = "Misconfigured: console.EmailBackend cannot deliver emails in production (DEBUG=False)."
        logger.error(err)
        return False, err

    try:
        resolved_backend = (
            "config.email_backend.SafeSMTPEmailBackend"
            if backend == "django.core.mail.backends.smtp.EmailBackend" and getattr(settings, "EMAIL_FORCE_IPV4", True)
            else None
        )
        conn = get_connection(
            backend=resolved_backend,
            timeout=getattr(settings, "EMAIL_TIMEOUT", 10),
            fail_silently=False,
        )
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


def build_invitation_email_body(*, body_prefix: str, setup_url: str, valid_hours: int, purpose: str) -> str:
    action_text = "reset your password" if purpose == PasswordSetupToken.Purpose.RESET else "set your password and activate your account"
    return (
        f"{body_prefix}\n\n"
        f"Use this secure one-time link to {action_text} (valid for {valid_hours} hours):\n"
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
    """Dispatch non-blocking outbox delivery after DB commit; cron command remains durable backup."""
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


def _is_user_eligible_for_outbox_purpose(user: User, purpose: str) -> tuple[bool, str]:
    if user.onboarding_status == User.OnboardingStatus.SUSPENDED:
        return False, "Account is suspended."
    if purpose == PasswordSetupToken.Purpose.SETUP:
        if user.onboarding_status in (
            User.OnboardingStatus.PENDING_REGISTRATION,
            User.OnboardingStatus.INVITATION_SENT,
        ):
            return True, ""
        if user.is_active:
            return False, "Account registration is already active."
        return False, "Account is inactive or suspended."
    # RESET purpose requires an active registered account
    if not user.is_active or user.onboarding_status != User.OnboardingStatus.ACTIVE:
        return False, "Password reset is only permitted for active registered accounts."
    return True, ""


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

        allowed, reject_reason = _is_user_eligible_for_outbox_purpose(item.user, item.purpose)
        if not allowed:
            item.status = InvitationOutbox.Status.FAILED
            item.locked_at = None
            item.next_retry_at = None
            item.last_error = reject_reason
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
            body_prefix=item.body_prefix,
            setup_url=setup_url,
            valid_hours=item.valid_hours,
            purpose=item.purpose,
        )
        token_id = token_obj.id
        attempt_count = item.attempt_count
        max_attempts = item.max_attempts
        purpose = item.purpose

    # Network SMTP/HTTPS I/O executes strictly outside database locks.
    delivered, err_msg = send_email_message(recipient_email=recipient_email, subject=subject, body=body)
    done_now = timezone.now()

    with transaction.atomic():
        item = InvitationOutbox.objects.select_for_update().select_related("user").get(id=outbox_id)
        if delivered:
            item.status = InvitationOutbox.Status.SENT
            item.sent_at = done_now
            item.locked_at = None
            item.next_retry_at = None
            item.last_error = ""
            if (
                purpose == PasswordSetupToken.Purpose.SETUP
                and item.user.onboarding_status == User.OnboardingStatus.PENDING_REGISTRATION
            ):
                item.user.onboarding_status = User.OnboardingStatus.INVITATION_SENT
                item.user.save(update_fields=["onboarding_status", "updated_at"])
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
    """Idempotently enqueue a fresh setup invitation for a pending/unactivated account."""
    with transaction.atomic():
        locked_user = User.objects.select_for_update().get(id=user.id)
        if locked_user.onboarding_status == User.OnboardingStatus.SUSPENDED:
            raise ValidationError({"detail": "Cannot send invitation to a suspended account."})
        if locked_user.onboarding_status == User.OnboardingStatus.ACTIVE or not locked_user.must_change_password:
            raise ValidationError(
                {"detail": "Account registration is already active. Use Reset Password instead."}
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


def enqueue_admin_password_reset(user: User, request=None, college_id=None, batch_id=None) -> InvitationOutbox:
    """Queue an admin-triggered password reset via outbox without destroying valid passwords prematurely."""
    with transaction.atomic():
        locked_user = User.objects.select_for_update().get(id=user.id)
        if not locked_user.is_active or locked_user.onboarding_status != User.OnboardingStatus.ACTIVE:
            raise ValidationError(
                {"detail": "Password reset is only available for active registered accounts. Use Resend Invite for pending accounts."}
            )
        outbox = enqueue_password_setup_invitation(
            locked_user,
            subject="CSL Platform — Password Reset Invitation",
            body_prefix=f"Hello {locked_user.full_name},\n\nAn administrator triggered a password reset for your CSL Platform account.",
            purpose=PasswordSetupToken.Purpose.RESET,
            valid_hours=48,
            dispatch=True,
        )
        log_audit(
            action="ADMIN_TRIGGERED_PASSWORD_RESET",
            target_type="User",
            target_id=locked_user.id,
            college_id=college_id,
            batch_id=batch_id,
            after_data={"outbox_id": str(outbox.id), "status": outbox.status},
            request=request,
        )
        return outbox


def admin_set_user_password(
    user: User,
    *,
    new_password: str,
    request=None,
    college_id=None,
    batch_id=None,
) -> User:
    """Set or reset a user's password directly by Super Admin without email dependency."""
    with transaction.atomic():
        locked_user = User.objects.select_for_update().get(id=user.id)
        if locked_user.onboarding_status == User.OnboardingStatus.SUSPENDED:
            raise ValidationError(
                {"detail": "Cannot reset password for a suspended account. Reactivate the account first."}
            )

        now = timezone.now()
        locked_user.set_password(new_password)
        locked_user.is_active = True
        locked_user.must_change_password = False
        locked_user.onboarding_status = User.OnboardingStatus.ACTIVE
        locked_user.save(
            update_fields=["password", "is_active", "must_change_password", "onboarding_status", "updated_at"]
        )
        PasswordSetupToken.objects.filter(user=locked_user, used_at__isnull=True).update(used_at=now)
        blacklist_user_refresh_tokens(locked_user)
        log_audit(
            action="ADMIN_PASSWORD_RESET",
            target_type="User",
            target_id=locked_user.id,
            college_id=college_id,
            batch_id=batch_id,
            after_data={"role": locked_user.role, "is_active": True, "onboarding_status": locked_user.onboarding_status},
            request=request,
        )
        return locked_user


def toggle_user_account_status(user: User, *, request=None, college_id=None, batch_id=None) -> User:
    """Safely suspend an account or restore it to ACTIVE vs PENDING_REGISTRATION/INVITATION_SENT."""
    with transaction.atomic():
        locked = User.objects.select_for_update().get(id=user.id)
        before = {"is_active": locked.is_active, "onboarding_status": locked.onboarding_status}

        if locked.onboarding_status == User.OnboardingStatus.SUSPENDED:
            if not locked.must_change_password and locked.has_usable_password():
                locked.is_active = True
                locked.onboarding_status = User.OnboardingStatus.ACTIVE
            else:
                has_sent_invite = InvitationOutbox.objects.filter(
                    user=locked, purpose=PasswordSetupToken.Purpose.SETUP, status=InvitationOutbox.Status.SENT
                ).exists()
                locked.is_active = False
                locked.onboarding_status = (
                    User.OnboardingStatus.INVITATION_SENT
                    if has_sent_invite
                    else User.OnboardingStatus.PENDING_REGISTRATION
                )
        else:
            locked.is_active = False
            locked.onboarding_status = User.OnboardingStatus.SUSPENDED
            blacklist_user_refresh_tokens(locked)
            InvitationOutbox.objects.filter(
                user=locked, status__in=[InvitationOutbox.Status.PENDING, InvitationOutbox.Status.FAILED]
            ).update(
                status=InvitationOutbox.Status.FAILED,
                next_retry_at=None,
                last_error="Account suspended by administrator.",
                updated_at=timezone.now(),
            )

        locked.save(update_fields=["is_active", "onboarding_status", "updated_at"])
        log_audit(
            action="ACCOUNT_STATUS_TOGGLED",
            target_type="User",
            target_id=locked.id,
            college_id=college_id,
            batch_id=batch_id,
            before_data=before,
            after_data={"is_active": locked.is_active, "onboarding_status": locked.onboarding_status},
            request=request,
        )
        return locked


def _delivery_label_for_outbox(entry: InvitationOutbox | None) -> str | None:
    if entry is None:
        return None
    if entry.status == InvitationOutbox.Status.PENDING:
        return "QUEUED"
    if entry.status == InvitationOutbox.Status.PROCESSING:
        return "PROCESSING"
    if entry.status == InvitationOutbox.Status.SENT:
        return "SENT_TO_SMTP"
    if entry.status == InvitationOutbox.Status.FAILED and entry.next_retry_at is not None:
        return "RETRY_SCHEDULED"
    return "FAILED"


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
            "invitation_delivery_stage": None,
            "invitation_next_retry_at": None,
            "invitation_attempt_count": 0,
            "invitation_last_error": None,
            "invitation_sent_at": None,
            "invitation_email_sent": None,
        }
    return {
        "invitation_delivery_status": transient.status,
        "invitation_delivery_stage": _delivery_label_for_outbox(transient),
        "invitation_next_retry_at": transient.next_retry_at,
        "invitation_attempt_count": transient.attempt_count,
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
