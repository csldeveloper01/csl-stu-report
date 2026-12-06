from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core import mail
from django.core.management import call_command
from django.db import connection
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase, APITransactionTestCase
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import InvitationOutbox, PasswordSetupToken, User
from apps.accounts.utils import (
    enqueue_password_setup_invitation,
    process_invitation_outbox_item,
    process_pending_invitation_outbox,
)
from tests.base import BasePlatformTestMixin


class PreservedOutboxUtilityTests(BasePlatformTestMixin, APITestCase):
    """Verify preserved outbox & diagnostics utilities remain healthy while dormant."""

    def setUp(self):
        self.create_org_tree()

    def test_management_command_and_admin_outbox_endpoint_idempotency(self):
        su = self.auth_client("super@csl.local")
        tutor = User.objects.create_user(
            email="cmd@csl.local",
            full_name="Cmd Tutor",
            role=User.Role.TUTOR,
            is_active=False,
            must_change_password=True,
            onboarding_status=User.OnboardingStatus.PENDING_REGISTRATION,
        )
        item = InvitationOutbox.objects.create(
            user=tutor,
            purpose=PasswordSetupToken.Purpose.SETUP,
            subject="CSL Invite",
            body_prefix="Hello Cmd Tutor",
            status=InvitationOutbox.Status.FAILED,
            next_retry_at=timezone.now() + timedelta(minutes=10),
        )
        mail.outbox.clear()
        out = StringIO()
        call_command("process_invitation_outbox", force=True, stdout=out)
        self.assertIn("sent=1", out.getvalue())
        item.refresh_from_db()
        tutor.refresh_from_db()
        self.assertEqual(item.status, InvitationOutbox.Status.SENT)
        self.assertEqual(tutor.onboarding_status, User.OnboardingStatus.INVITATION_SENT)
        self.assertFalse(tutor.is_active)
        self.assertEqual(len(mail.outbox), 1)

        # Running again is strictly idempotent (zero duplicate emails)
        res = su.post("/api/admin/invitations/outbox/", {"force": True}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["sent"], 0)
        self.assertEqual(len(mail.outbox), 1)

    def test_production_console_backend_guard_https_provider_and_diagnostics(self):
        su = self.auth_client("super@csl.local")
        tutor = User.objects.create_user(
            email="guard.tutor@csl.local",
            full_name="Guard Tutor",
            role=User.Role.TUTOR,
            is_active=False,
            must_change_password=True,
            onboarding_status=User.OnboardingStatus.PENDING_REGISTRATION,
        )
        outbox = InvitationOutbox.objects.create(
            user=tutor,
            purpose=PasswordSetupToken.Purpose.SETUP,
            subject="CSL Guard",
            body_prefix="Hello Guard",
            status=InvitationOutbox.Status.PENDING,
        )

        # Console backend MUST fail explicitly when DEBUG=False and RUNNING_TESTS=False
        with override_settings(
            DEBUG=False,
            RUNNING_TESTS=False,
            EMAIL_PROVIDER="django",
            EMAIL_BACKEND="django.core.mail.backends.console.EmailBackend",
        ):
            status_after = process_invitation_outbox_item(outbox.id)
        self.assertEqual(status_after, InvitationOutbox.Status.FAILED)
        outbox.refresh_from_db()
        self.assertIn("console.EmailBackend", outbox.last_error)

        # Resend HTTPS provider sends successfully without SMTP
        with override_settings(
            DEBUG=False,
            RUNNING_TESTS=False,
            EMAIL_PROVIDER="resend",
            EMAIL_API_KEY="re_test_dummy_12345",
            DEFAULT_FROM_EMAIL="noreply@csl.local",
        ):
            class _FakeResp:
                status = 200

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                def read(self):
                    return b'{"id":"msg_1"}'

            with patch("urllib.request.urlopen", return_value=_FakeResp()) as mock_urlopen:
                InvitationOutbox.objects.filter(id=outbox.id).update(
                    status=InvitationOutbox.Status.PENDING, locked_at=None, next_retry_at=None
                )
                status_https = process_invitation_outbox_item(outbox.id)
        self.assertEqual(status_https, InvitationOutbox.Status.SENT)
        self.assertEqual(mock_urlopen.call_count, 1)

        # Diagnostics command & API endpoint report safe config without secrets
        cmd_out = StringIO()
        call_command("diagnose_email", stdout=cmd_out)
        self.assertIn("email_backend", cmd_out.getvalue())
        self.assertNotIn("re_test_dummy_12345", cmd_out.getvalue())

        diag_res = su.get("/api/admin/invitations/diagnostics/")
        self.assertEqual(diag_res.status_code, 200)
        self.assertIn("email_provider", diag_res.data)
        self.assertIn("email_backend", diag_res.data)
        self.assertIsInstance(diag_res.data["credentials_configured"]["password"], bool)
        self.assertNotIn("re_test_dummy_12345", str(diag_res.data))

    def test_health_root_and_dedicated_jwt_signing_key(self):
        self.assertEqual(APIClient().get("/").status_code, status.HTTP_200_OK)
        self.assertEqual(APIClient().get("/api/health/").status_code, status.HTTP_200_OK)
        with override_settings(
            SIMPLE_JWT={
                "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
                "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
                "SIGNING_KEY": "a-dedicated-strong-jwt-signing-key-with-at-least-64-characters-2026!",
                "ROTATE_REFRESH_TOKENS": True,
                "BLACKLIST_AFTER_ROTATION": True,
                "AUTH_HEADER_TYPES": ("Bearer",),
                "USER_ID_FIELD": "id",
                "USER_ID_CLAIM": "user_id",
            }
        ):
            tok = AccessToken.for_user(self.superuser)
            c = APIClient()
            c.credentials(HTTP_AUTHORIZATION=f"Bearer {str(tok)}")
            self.assertEqual(c.get("/api/auth/me/").status_code, status.HTTP_200_OK)


class ConcurrentOutboxTransactionTests(APITransactionTestCase):
    def test_real_commit_transaction_leaves_smtp_outside_atomic_prevents_double_send_and_recovers_stale(self):
        tutor = User.objects.create_user(
            email="tx.tutor@csl.local",
            full_name="Tx Tutor",
            role=User.Role.TUTOR,
            is_active=False,
            must_change_password=True,
            onboarding_status=User.OnboardingStatus.PENDING_REGISTRATION,
        )
        with patch("apps.accounts.utils.dispatch_invitation_outbox"):
            outbox = enqueue_password_setup_invitation(
                tutor,
                subject="CSL Invite",
                body_prefix="Hello Tx Tutor",
                dispatch=False,
            )

        in_atomic_flags = []
        concurrent_reentry_results = []

        def fake_send_while_second_worker_races(*args, **kwargs):
            in_atomic_flags.append(connection.in_atomic_block)
            concurrent_reentry_results.append(process_invitation_outbox_item(outbox.id))
            concurrent_reentry_results.append(process_pending_invitation_outbox(limit=20))
            return 1

        with patch("apps.accounts.utils.send_mail", side_effect=fake_send_while_second_worker_races) as mock_send:
            status_after = process_invitation_outbox_item(outbox.id)

        self.assertEqual(status_after, InvitationOutbox.Status.SENT)
        self.assertEqual(in_atomic_flags, [False])
        self.assertEqual(mock_send.call_count, 1)
        self.assertIsNone(concurrent_reentry_results[0])
        self.assertEqual(concurrent_reentry_results[1]["sent"], 0)
        self.assertIsNone(process_invitation_outbox_item(outbox.id))

        # Simulate Render restart stranding an item in PROCESSING older than stale cutoff -> auto-recovered
        InvitationOutbox.objects.filter(id=outbox.id).update(
            status=InvitationOutbox.Status.PROCESSING,
            locked_at=timezone.now() - timedelta(minutes=10),
        )
        User.objects.filter(id=outbox.user_id).update(onboarding_status=User.OnboardingStatus.PENDING_REGISTRATION)
        with patch("apps.accounts.utils.send_mail", return_value=1) as mock_recover_send:
            rec_summary = process_pending_invitation_outbox(limit=20)
        self.assertEqual(rec_summary["sent"], 1)
        self.assertEqual(mock_recover_send.call_count, 1)
        outbox.refresh_from_db()
        self.assertEqual(outbox.status, InvitationOutbox.Status.SENT)
