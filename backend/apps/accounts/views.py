import logging

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.email_diagnostics import diagnose_email_configuration
from apps.accounts.models import InvitationOutbox, PasswordSetupToken, User
from apps.accounts.permissions import IsSuperuserRole
from apps.accounts.serializers import (
    ChangePasswordSerializer,
    LoginSerializer,
    PasswordResetRequestSerializer,
    PasswordSetupConfirmSerializer,
    UserContextSerializer,
)
from apps.accounts.utils import (
    blacklist_user_refresh_tokens,
    enqueue_password_setup_invitation,
    process_pending_invitation_outbox,
)
from apps.audit.services import log_audit

logger = logging.getLogger(__name__)


def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
    response.set_cookie(
        key=settings.JWT_COOKIE_NAME,
        value=refresh_token,
        max_age=int(settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"].total_seconds()),
        httponly=True,
        secure=settings.JWT_COOKIE_SECURE,
        samesite=settings.JWT_COOKIE_SAMESITE,
        path=settings.JWT_COOKIE_PATH,
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.JWT_COOKIE_NAME,
        path=settings.JWT_COOKIE_PATH,
        samesite=settings.JWT_COOKIE_SAMESITE,
    )


class LoginView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "auth_login"

    def post(self, request):
        serializer = LoginSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        user.last_login = timezone.now()
        user.save(update_fields=["last_login"])

        refresh = RefreshToken.for_user(user)
        access = str(refresh.access_token)

        log_audit(
            actor=user,
            action="USER_LOGIN",
            target_type="User",
            target_id=user.id,
            request=request,
        )

        response = Response(
            {
                "access": access,
                "user": UserContextSerializer(user).data,
            },
            status=status.HTTP_200_OK,
        )
        _set_refresh_cookie(response, str(refresh))
        return response


class RefreshTokenView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "auth_refresh"

    def post(self, request):
        raw_refresh = request.COOKIES.get(settings.JWT_COOKIE_NAME)
        if not raw_refresh:
            return Response(
                {"error": {"code": "no_refresh_token", "message": "Session refresh token is missing.", "details": None}},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        try:
            old_refresh = RefreshToken(raw_refresh)
            user_id = old_refresh.get("user_id")
            user = User.objects.get(
                id=user_id, is_active=True, onboarding_status=User.OnboardingStatus.ACTIVE
            )
        except (TokenError, User.DoesNotExist):
            resp = Response(
                {"error": {"code": "invalid_refresh_token", "message": "Session expired. Please log in again.", "details": None}},
                status=status.HTTP_401_UNAUTHORIZED,
            )
            _clear_refresh_cookie(resp)
            return resp

        if settings.SIMPLE_JWT.get("ROTATE_REFRESH_TOKENS", True):
            if settings.SIMPLE_JWT.get("BLACKLIST_AFTER_ROTATION", True):
                try:
                    old_refresh.blacklist()
                except AttributeError:
                    pass
            new_refresh = RefreshToken.for_user(user)
            access = str(new_refresh.access_token)
            response = Response(
                {"access": access, "user": UserContextSerializer(user).data},
                status=status.HTTP_200_OK,
            )
            _set_refresh_cookie(response, str(new_refresh))
            return response

        return Response(
            {"access": str(old_refresh.access_token), "user": UserContextSerializer(user).data},
            status=status.HTTP_200_OK,
        )


class LogoutView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        raw_refresh = request.COOKIES.get(settings.JWT_COOKIE_NAME)
        if raw_refresh:
            try:
                token = RefreshToken(raw_refresh)
                token.blacklist()
            except TokenError:
                pass
        if request.user and request.user.is_authenticated:
            log_audit(
                actor=request.user,
                action="USER_LOGOUT",
                target_type="User",
                target_id=request.user.id,
                request=request,
            )
        response = Response({"detail": "Logged out successfully."}, status=status.HTTP_200_OK)
        _clear_refresh_cookie(response)
        return response


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.is_active:
            return Response({"detail": "Account inactive."}, status=status.HTTP_403_FORBIDDEN)
        return Response(UserContextSerializer(request.user).data)

    def patch(self, request):
        if not request.user.is_active:
            return Response({"detail": "Account inactive."}, status=status.HTTP_403_FORBIDDEN)
        serializer = UserContextSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not request.user.is_active:
            return Response({"detail": "Account inactive."}, status=status.HTTP_403_FORBIDDEN)
        serializer = ChangePasswordSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)

        user = request.user
        with transaction.atomic():
            user.set_password(serializer.validated_data["new_password"])
            user.must_change_password = False
            user.save(update_fields=["password", "must_change_password", "updated_at"])
            blacklist_user_refresh_tokens(user)
            log_audit(
                actor=user,
                action="USER_PASSWORD_CHANGED",
                target_type="User",
                target_id=user.id,
                request=request,
            )

        return Response({"detail": "Password changed successfully."}, status=status.HTTP_200_OK)


class PasswordSetupConfirmView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "auth_reset"

    def post(self, request):
        serializer = PasswordSetupConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        token_obj = serializer.validated_data["token_obj"]

        with transaction.atomic():
            now = timezone.now()
            locked_user = User.objects.select_for_update().get(id=user.id)
            locked_token = (
                PasswordSetupToken.objects.select_for_update()
                .filter(id=token_obj.id, used_at__isnull=True, expires_at__gt=now)
                .first()
            )
            if locked_token is None or locked_user.onboarding_status == User.OnboardingStatus.SUSPENDED:
                return Response(
                    {"error": {"code": "invalid_token", "message": "Invalid or expired password setup link.", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            locked_user.set_password(serializer.validated_data["new_password"])
            locked_user.must_change_password = False
            locked_user.is_active = True
            locked_user.onboarding_status = User.OnboardingStatus.ACTIVE
            locked_user.save(
                update_fields=["password", "must_change_password", "is_active", "onboarding_status", "updated_at"]
            )
            locked_token.used_at = now
            locked_token.save(update_fields=["used_at"])
            blacklist_user_refresh_tokens(locked_user)
            log_audit(
                actor=locked_user,
                action="USER_PASSWORD_SETUP_COMPLETED",
                target_type="User",
                target_id=locked_user.id,
                after_data={"purpose": locked_token.purpose, "onboarding_status": locked_user.onboarding_status},
                request=request,
            )

        return Response(
            {"detail": "Password has been set and your account is now active. You may now sign in."},
            status=status.HTTP_200_OK,
        )


class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "auth_reset"

    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"].strip().lower()
        with transaction.atomic():
            user = User.objects.filter(
                email=email, is_active=True, onboarding_status=User.OnboardingStatus.ACTIVE
            ).first()
            if user:
                outbox = enqueue_password_setup_invitation(
                    user,
                    subject="CSL Platform — Password Reset Request",
                    body_prefix=f"Hello {user.full_name},\n\nA password reset was requested for your CSL Platform account.",
                    purpose=PasswordSetupToken.Purpose.RESET,
                    valid_hours=2,
                    dispatch=True,
                )
                log_audit(
                    actor=user,
                    action="USER_PASSWORD_RESET_REQUESTED",
                    target_type="User",
                    target_id=user.id,
                    after_data={"outbox_id": str(outbox.id), "status": outbox.status},
                    request=request,
                )
        return Response(
            {"detail": "If an active account matches that email, password reset instructions have been queued for delivery."},
            status=status.HTTP_200_OK,
        )


class AdminEmailDiagnosticsView(APIView):
    """Superuser diagnostics endpoint for runtime email transport inspection without exposing secrets."""

    permission_classes = [IsSuperuserRole]

    def get(self, request):
        live_probe = request.query_params.get("probe", "").lower() in ("1", "true", "yes")
        return Response(diagnose_email_configuration(live_probe=live_probe), status=status.HTTP_200_OK)


class AdminInvitationOutboxProcessView(APIView):
    """Superuser endpoint to inspect or retry pending/failed invitation outbox entries."""

    permission_classes = [IsSuperuserRole]

    def get(self, request):
        recent = list(
            InvitationOutbox.objects.select_related("user")
            .order_by("-created_at")[:25]
            .values(
                "id",
                "user__email",
                "user__role",
                "user__onboarding_status",
                "purpose",
                "status",
                "attempt_count",
                "next_retry_at",
                "sent_at",
                "last_error",
                "created_at",
            )
        )
        return Response(
            {
                "pending": InvitationOutbox.objects.filter(status=InvitationOutbox.Status.PENDING).count(),
                "processing": InvitationOutbox.objects.filter(status=InvitationOutbox.Status.PROCESSING).count(),
                "sent": InvitationOutbox.objects.filter(status=InvitationOutbox.Status.SENT).count(),
                "failed": InvitationOutbox.objects.filter(status=InvitationOutbox.Status.FAILED).count(),
                "recent": recent,
            }
        )

    def post(self, request):
        force = bool(request.data.get("force", True))
        try:
            limit = min(max(int(request.data.get("limit", 50)), 1), 200)
        except (TypeError, ValueError):
            limit = 50
        summary = process_pending_invitation_outbox(limit=limit, force=force)
        return Response(summary, status=status.HTTP_200_OK)
