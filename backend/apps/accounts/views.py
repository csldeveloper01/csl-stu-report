import logging

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.email_diagnostics import diagnose_email_configuration
from apps.accounts.models import InvitationOutbox, Notification, PasswordSetupToken, User
from apps.accounts.permissions import IsSuperuserRole
from apps.accounts.rls import clear_rls_context, rls_context, set_rls_context_for_user
from apps.accounts.serializers import (
    AdminSetPasswordSerializer,
    ChangePasswordSerializer,
    LoginSerializer,
    PasswordResetRequestSerializer,
    PasswordSetupConfirmSerializer,
    SuperAdminAccountSerializer,
    UserContextSerializer,
)
from apps.accounts.utils import (
    admin_set_user_password,
    blacklist_user_refresh_tokens,
    process_pending_invitation_outbox,
    toggle_user_account_status,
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
        with rls_context(role="AUTH_LOOKUP"):
            serializer = LoginSerializer(data=request.data, context={"request": request})
            serializer.is_valid(raise_exception=True)
            user = serializer.validated_data["user"]
            user.last_login = timezone.now()
            user.save(update_fields=["last_login"])

            refresh = RefreshToken.for_user(user)
            access = str(refresh.access_token)
            user_payload = UserContextSerializer(user).data

        set_rls_context_for_user(user)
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
                "user": user_payload,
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

        with rls_context(role="AUTH_LOOKUP"):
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

            user_payload = UserContextSerializer(user).data

        if settings.SIMPLE_JWT.get("ROTATE_REFRESH_TOKENS", True):
            if settings.SIMPLE_JWT.get("BLACKLIST_AFTER_ROTATION", True):
                try:
                    old_refresh.blacklist()
                except AttributeError:
                    pass
            new_refresh = RefreshToken.for_user(user)
            access = str(new_refresh.access_token)
            response = Response(
                {"access": access, "user": user_payload},
                status=status.HTTP_200_OK,
            )
            _set_refresh_cookie(response, str(new_refresh))
            return response

        return Response(
            {"access": str(old_refresh.access_token), "user": user_payload},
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
        clear_rls_context()
        _clear_refresh_cookie(response)
        return response


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.is_active or request.user.onboarding_status != User.OnboardingStatus.ACTIVE:
            return Response({"detail": "Account inactive."}, status=status.HTTP_403_FORBIDDEN)
        return Response(UserContextSerializer(request.user).data)

    def patch(self, request):
        if not request.user.is_active or request.user.onboarding_status != User.OnboardingStatus.ACTIVE:
            return Response({"detail": "Account inactive."}, status=status.HTTP_403_FORBIDDEN)
        serializer = UserContextSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not request.user.is_active or request.user.onboarding_status != User.OnboardingStatus.ACTIVE:
            return Response({"detail": "Account inactive."}, status=status.HTTP_403_FORBIDDEN)
        serializer = ChangePasswordSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)

        user = request.user
        with transaction.atomic():
            user.set_password(serializer.validated_data["new_password"])
            user.must_change_password = False
            user.save(update_fields=["password", "must_change_password", "updated_at"])
            blacklist_user_refresh_tokens(user)
            new_refresh = RefreshToken.for_user(user)
            log_audit(
                actor=user,
                action="USER_PASSWORD_CHANGED",
                target_type="User",
                target_id=user.id,
                request=request,
            )

        response = Response(
            {
                "detail": "Password changed successfully.",
                "access": str(new_refresh.access_token),
                "user": UserContextSerializer(user).data,
            },
            status=status.HTTP_200_OK,
        )
        _set_refresh_cookie(response, str(new_refresh))
        return response


class PasswordSetupConfirmView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "auth_reset"

    def post(self, request):
        return Response(
            {
                "error": {
                    "code": "email_workflow_disabled",
                    "message": "Email-based password setup and reset links are disabled. Contact your Super Admin for password assistance.",
                    "details": None,
                }
            },
            status=status.HTTP_400_BAD_REQUEST,
        )


class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "auth_reset"

    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            {
                "disabled": True,
                "detail": "Self-service email password reset is disabled. Contact your Super Admin for password assistance.",
            },
            status=status.HTTP_200_OK,
        )


class SuperAdminManagementViewSet(viewsets.ModelViewSet):
    """Superuser CRUD and direct credential management for Super Admin accounts."""

    permission_classes = [IsSuperuserRole]
    serializer_class = SuperAdminAccountSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["is_active"]
    search_fields = ["full_name", "email"]
    ordering_fields = ["full_name", "created_at"]

    def get_queryset(self):
        return User.objects.filter(role=User.Role.SUPERUSER).order_by("-created_at")

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        user = serializer.save()
        log_audit(
            action="SUPER_ADMIN_CREATED",
            target_type="User",
            target_id=user.id,
            after_data={"email": user.email, "full_name": user.full_name},
            request=self.request,
        )

    def perform_update(self, serializer):
        if serializer.instance.id == self.request.user.id and serializer.validated_data.get("is_active") is False:
            from rest_framework.exceptions import ValidationError

            raise ValidationError({"detail": "You cannot deactivate your own Super Admin account."})
        before = {
            "email": serializer.instance.email,
            "full_name": serializer.instance.full_name,
            "is_active": serializer.instance.is_active,
            "onboarding_status": serializer.instance.onboarding_status,
        }
        user = serializer.save()
        if not user.is_active and user.onboarding_status == User.OnboardingStatus.ACTIVE:
            user.onboarding_status = User.OnboardingStatus.SUSPENDED
            user.save(update_fields=["onboarding_status", "updated_at"])
        if not user.is_active:
            blacklist_user_refresh_tokens(user)
        log_audit(
            action="SUPER_ADMIN_UPDATED",
            target_type="User",
            target_id=user.id,
            before_data=before,
            after_data={
                "email": user.email,
                "full_name": user.full_name,
                "is_active": user.is_active,
                "onboarding_status": user.onboarding_status,
            },
            request=self.request,
        )

    def destroy(self, request, *args, **kwargs):
        return Response(
            {"error": {"code": "delete_forbidden", "message": "Super Admin accounts cannot be deleted. Suspend instead.", "details": None}},
            status=status.HTTP_400_BAD_REQUEST,
        )

    @action(detail=True, methods=["post"], url_path="toggle-active")
    def toggle_active(self, request, pk=None):
        target = self.get_object()
        if target.id == request.user.id:
            return Response(
                {"error": {"code": "self_suspend_forbidden", "message": "You cannot suspend your own Super Admin account.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        updated = toggle_user_account_status(target, request=request)
        return Response(SuperAdminAccountSerializer(updated).data)

    @action(detail=True, methods=["post"], url_path="reset-password")
    def reset_password(self, request, pk=None):
        target = self.get_object()
        serializer = AdminSetPasswordSerializer(data=request.data, context={"target_user": target})
        serializer.is_valid(raise_exception=True)
        updated = admin_set_user_password(
            target, new_password=serializer.validated_data["new_password"], request=request
        )
        return Response(
            {"detail": "Super Admin password updated successfully.", "super_admin": SuperAdminAccountSerializer(updated).data},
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


class NotificationListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = Notification.objects.filter(recipient=request.user).select_related("batch")[:30]
        unread_count = Notification.objects.filter(recipient=request.user, is_read=False).count()
        return Response(
            {
                "unread_count": unread_count,
                "results": [
                    {
                        "id": str(n.id),
                        "notification_type": n.notification_type,
                        "title": n.title,
                        "message": n.message,
                        "batch_id": str(n.batch_id) if n.batch_id else None,
                        "batch_name": n.batch.name if n.batch else None,
                        "batch_code": n.batch.code if n.batch else None,
                        "metadata": n.metadata,
                        "is_read": n.is_read,
                        "created_at": n.created_at,
                    }
                    for n in qs
                ],
            }
        )


class NotificationReadView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        notif = Notification.objects.filter(id=pk, recipient=request.user).first()
        if not notif:
            return Response({"detail": "Notification not found."}, status=status.HTTP_404_NOT_FOUND)
        if not notif.is_read:
            notif.is_read = True
            notif.read_at = timezone.now()
            notif.save(update_fields=["is_read", "read_at"])
        return Response({"id": str(notif.id), "is_read": True})


class NotificationReadAllView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        now = timezone.now()
        Notification.objects.filter(recipient=request.user, is_read=False).update(is_read=True, read_at=now)
        return Response({"detail": "All notifications marked as read."})
