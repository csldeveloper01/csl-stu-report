from django.utils.translation import gettext_lazy as _
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed, InvalidToken
from rest_framework_simplejwt.settings import api_settings

from apps.accounts.models import User
from apps.accounts.rls import rls_context, set_rls_context_for_user


class ActiveUserJWTAuthentication(JWTAuthentication):
    """Enforce active/non-suspended status and bind PostgreSQL RLS session context per request."""

    def get_user(self, validated_token):
        try:
            user_id = validated_token[api_settings.USER_ID_CLAIM]
        except KeyError as exc:
            raise InvalidToken(_("Token contained no recognizable user identification")) from exc

        with rls_context(role="AUTH_LOOKUP"):
            try:
                user = self.user_model.objects.select_related(
                    "student_profile__batch__college",
                    "student_profile__department",
                    "college_admin_profile",
                ).get(**{api_settings.USER_ID_FIELD: user_id})
            except self.user_model.DoesNotExist as exc:
                raise AuthenticationFailed(_("User not found"), code="user_not_found") from exc

            if not user.is_active or user.onboarding_status != User.OnboardingStatus.ACTIVE:
                raise AuthenticationFailed(
                    _("Account is inactive or suspended."),
                    code="user_inactive",
                )

        set_rls_context_for_user(user)
        return user
