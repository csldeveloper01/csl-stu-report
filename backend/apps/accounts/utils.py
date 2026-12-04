import logging

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from apps.accounts.models import PasswordSetupToken, User
from apps.audit.services import log_audit

logger = logging.getLogger(__name__)


def blacklist_user_refresh_tokens(user: User) -> None:
    """Revoke all outstanding refresh tokens for a user on password change, reset, or deactivation."""
    for tok in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=tok)


def send_invitation_email(*, user: User, subject: str, body: str) -> bool:
    """Send setup/reset email explicitly without silently masking SMTP errors."""
    try:
        sent_count = send_mail(
            subject=subject,
            message=body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=False,
        )
        return sent_count > 0
    except Exception:
        logger.exception("Failed to send account invitation email to user_id=%s", user.id)
        return False


def issue_password_setup_invitation(
    user: User,
    *,
    subject: str,
    body_prefix: str,
    purpose: str = PasswordSetupToken.Purpose.SETUP,
    valid_hours: int = 48,
) -> bool:
    """Issue a hashed one-time setup token and send it strictly via email (never returned in API)."""
    token_obj, _, setup_url = PasswordSetupToken.issue_for_user(user, purpose=purpose, valid_hours=valid_hours)
    body = f"{body_prefix}\n\nSet your password using this secure one-time link (valid for {valid_hours} hours):\n{setup_url}\n"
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
