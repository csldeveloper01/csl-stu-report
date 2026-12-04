from django.conf import settings
from django.core.mail import send_mail

from apps.accounts.models import PasswordSetupToken, User
from apps.audit.services import log_audit


def issue_password_reset_invitation(user: User, request=None, college_id=None, batch_id=None) -> str:
    """Reset user password to unusable, set must_change_password, and send one-time setup link."""
    user.set_unusable_password()
    user.must_change_password = True
    user.save(update_fields=["password", "must_change_password", "updated_at"])

    _, _, setup_url = PasswordSetupToken.issue_for_user(
        user, purpose=PasswordSetupToken.Purpose.RESET, valid_hours=48
    )
    send_mail(
        subject="CSL Platform — Password Reset Invitation",
        message=(
            f"Hello {user.full_name},\n\n"
            f"An administrator triggered a password reset for your CSL Platform account.\n"
            f"Use this secure link to set your new password (valid for 48 hours):\n{setup_url}\n"
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=True,
    )
    log_audit(
        action="ADMIN_TRIGGERED_PASSWORD_RESET",
        target_type="User",
        target_id=user.id,
        college_id=college_id,
        batch_id=batch_id,
        request=request,
    )
    return setup_url
