from django.urls import path

from apps.accounts.views import (
    ChangePasswordView,
    LoginView,
    LogoutView,
    MeView,
    NotificationListView,
    NotificationReadAllView,
    NotificationReadView,
    PasswordResetRequestView,
    PasswordSetupConfirmView,
    RefreshTokenView,
)

urlpatterns = [
    path("login/", LoginView.as_view(), name="auth-login"),
    path("refresh/", RefreshTokenView.as_view(), name="auth-refresh"),
    path("logout/", LogoutView.as_view(), name="auth-logout"),
    path("me/", MeView.as_view(), name="auth-me"),
    path("notifications/", NotificationListView.as_view(), name="auth-notifications"),
    path("notifications/read-all/", NotificationReadAllView.as_view(), name="auth-notifications-read-all"),
    path("notifications/<uuid:pk>/read/", NotificationReadView.as_view(), name="auth-notification-read"),
    path("change-password/", ChangePasswordView.as_view(), name="auth-change-password"),
    path("setup-password/", PasswordSetupConfirmView.as_view(), name="auth-setup-password"),
    path("password-reset/request/", PasswordResetRequestView.as_view(), name="auth-password-reset-request"),
    path("password-reset/confirm/", PasswordSetupConfirmView.as_view(), name="auth-password-reset-confirm"),
]
