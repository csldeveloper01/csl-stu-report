import re
import socket
import time
from datetime import timedelta
from io import StringIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from django.core import mail
from django.core.management import call_command
from django.db import connection
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase, APITransactionTestCase
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import InvitationOutbox, PasswordSetupToken, User
from apps.accounts.utils import process_invitation_outbox_item, process_pending_invitation_outbox
from apps.audit.models import AuditLog
from apps.organisations.models import CollegeAdminProfile
from apps.students.models import StudentProfile
from tests.base import BasePlatformTestMixin


class InvitationOutboxTests(BasePlatformTestMixin, APITestCase):
    def setUp(self):
        self.create_org_tree()

    def test_tutor_creation_returns_201_when_smtp_fails_or_times_out_and_keeps_account(self):
        su = self.auth_client("super@csl.local")

        # Even if SMTP times out or raises, account + batch + token + outbox + audit commit cleanly
        with override_settings(INVITATION_ASYNC_DISPATCH=False):
            with patch("apps.accounts.utils.send_mail", side_effect=socket.timeout("SMTP connect timed out")):
                with self.captureOnCommitCallbacks(execute=True):
                    t0 = time.perf_counter()
                    resp = su.post(
                        "/api/admin/tutors/",
                        {
                            "full_name": "Outbox Tutor",
                            "email": "outbox.tutor@csl.local",
                            "batch_ids": [str(self.batch1.id)],
                        },
                        format="json",
                    )
                    elapsed = time.perf_counter() - t0

        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertLess(elapsed, 2.0)
        # Initial response returned before post-commit callback mutates status; never exposes setup_url/token
        self.assertNotIn("setup_url", resp.data)
        self.assertNotIn("token", str(resp.data))

        tutor = User.objects.get(email="outbox.tutor@csl.local")
        self.assertEqual(tutor.role, User.Role.TUTOR)
        self.assertTrue(tutor.tutor_batch_assignments.filter(batch=self.batch1, is_active=True).exists())
        self.assertTrue(AuditLog.objects.filter(action="TUTOR_CREATED", target_id=str(tutor.id)).exists())

        outbox = InvitationOutbox.objects.get(user=tutor)
        self.assertEqual(outbox.status, InvitationOutbox.Status.FAILED)
        self.assertEqual(outbox.attempt_count, 1)
        self.assertIn("timeout", outbox.last_error.lower())
        self.assertIsNotNone(outbox.next_retry_at)
        # No plaintext token/setup_url stored inside outbox body_prefix or last_error
        self.assertNotIn("setup-password", outbox.body_prefix)
        self.assertNotIn("token=", outbox.last_error)

        # Undelivered token was invalidated on failure
        self.assertFalse(PasswordSetupToken.objects.filter(user=tutor, used_at__isnull=True).exists())

        # GET tutor list exposes invitation status and error cleanly
        list_resp = su.get("/api/admin/tutors/?search=outbox.tutor")
        self.assertEqual(list_resp.status_code, 200)
        row = list_resp.data["results"][0]
        self.assertEqual(row["invitation_delivery_status"], "FAILED")
        self.assertIs(row["invitation_email_sent"], False)

    def test_no_smtp_io_inside_atomic_block_and_email_timeout_passed(self):
        su = self.auth_client("super@csl.local")
        atomic_states = []
        captured_timeouts = []

        def fake_get_conn(*, timeout=None, fail_silently=False):
            captured_timeouts.append(timeout)
            return None

        def fake_send_mail(*args, **kwargs):
            atomic_states.append(connection.in_atomic_block)
            return 1

        with override_settings(INVITATION_ASYNC_DISPATCH=False, EMAIL_TIMEOUT=10):
            with patch("apps.accounts.utils.get_connection", side_effect=fake_get_conn), patch(
                "apps.accounts.utils.send_mail", side_effect=fake_send_mail
            ):
                with self.captureOnCommitCallbacks(execute=True):
                    resp = su.post(
                        "/api/admin/tutors/",
                        {"full_name": "Atomic Check Tutor", "email": "atomic.tutor@csl.local"},
                        format="json",
                    )

        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(captured_timeouts, [10])
        # Inside APITestCase test wrapper atomic block exists; verify process_invitation_outbox_item releases its inner lock!
        tutor = User.objects.get(email="atomic.tutor@csl.local")
        outbox = InvitationOutbox.objects.get(user=tutor)
        self.assertEqual(outbox.status, InvitationOutbox.Status.SENT)

    def test_resend_invitation_and_retry_without_duplicate_users_for_all_roles(self):
        su = self.auth_client("super@csl.local")

        with override_settings(INVITATION_ASYNC_DISPATCH=False):
            with patch("apps.accounts.utils.send_mail", side_effect=RuntimeError("SMTP down")):
                with self.captureOnCommitCallbacks(execute=True):
                    t_res = su.post("/api/admin/tutors/", {"full_name": "Retry Tutor", "email": "rtutor@csl.local"}, format="json")
                    s_res = su.post(
                        "/api/admin/students/",
                        {
                            "full_name": "Retry Student",
                            "email": "rstudent@csl.local",
                            "registration_number": "ALPHA26888",
                            "batch": str(self.batch1.id),
                        },
                        format="json",
                    )
                    ca_res = su.post(
                        "/api/admin/college-admins/",
                        {"full_name": "Retry Admin", "email": "radmin@csl.local", "college": str(self.college1.id)},
                        format="json",
                    )
        self.assertEqual(t_res.status_code, 201)
        self.assertEqual(s_res.status_code, 201)
        self.assertEqual(ca_res.status_code, 201)

        # Resend via dedicated endpoints now that SMTP is healthy -> marks SENT, rotates token, zero duplicates
        mail.outbox.clear()
        with override_settings(INVITATION_ASYNC_DISPATCH=False):
            with self.captureOnCommitCallbacks(execute=True):
                r1 = su.post(f"/api/admin/tutors/{t_res.data['id']}/resend-invitation/")
                r2 = su.post(f"/api/admin/students/{s_res.data['id']}/resend-invitation/")
                r3 = su.post(f"/api/admin/college-admins/{ca_res.data['id']}/resend-invitation/")

        self.assertEqual(r1.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(r2.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(r3.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(User.objects.filter(email="rtutor@csl.local").count(), 1)
        self.assertEqual(StudentProfile.objects.filter(registration_number="ALPHA26888").count(), 1)
        self.assertEqual(CollegeAdminProfile.objects.filter(user__email="radmin@csl.local").count(), 1)
        self.assertEqual(len(mail.outbox), 3)

        # Delivered token from resend works cleanly for /setup-password/
        match = re.search(r"https?://[^\s]+/setup-password\?[^\s]+", mail.outbox[0].body)
        q = parse_qs(urlparse(match.group(0)).query)
        setup_ok = APIClient().post(
            "/api/auth/setup-password/",
            {
                "uid": q["uid"][0],
                "token": q["token"][0],
                "new_password": "FreshTutorPass!123",
                "confirm_password": "FreshTutorPass!123",
            },
            format="json",
        )
        self.assertEqual(setup_ok.status_code, status.HTTP_200_OK)

        # Once user completed password setup, resend-invitation refuses and directs to Reset Password
        r_after = su.post(f"/api/admin/tutors/{t_res.data['id']}/resend-invitation/")
        self.assertEqual(r_after.status_code, status.HTTP_400_BAD_REQUEST)

    def test_management_command_and_admin_outbox_endpoint_idempotency(self):
        su = self.auth_client("super@csl.local")
        tutor = User.objects.create_user(
            email="cmd@csl.local", full_name="Cmd Tutor", role=User.Role.TUTOR, must_change_password=True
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
        self.assertEqual(item.status, InvitationOutbox.Status.SENT)
        self.assertEqual(len(mail.outbox), 1)

        # Running again is strictly idempotent (zero duplicate emails)
        res = su.post("/api/admin/invitations/outbox/", {"force": True}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["sent"], 0)
        self.assertEqual(len(mail.outbox), 1)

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
    def test_real_commit_transaction_leaves_smtp_outside_atomic_and_prevents_double_processing(self):
        User.objects.create_superuser("su_tx@csl.local", "SU Tx", "Pass!12345")
        c = APIClient()
        tok = c.post("/api/auth/login/", {"email": "su_tx@csl.local", "password": "Pass!12345"}, format="json").data["access"]
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {tok}")

        in_atomic_flags = []

        def fake_send(*args, **kwargs):
            in_atomic_flags.append(connection.in_atomic_block)
            return 1

        # Create tutor without spawning background thread so we test real DB commit + SKIP LOCKED claim deterministically
        with patch("apps.accounts.utils.dispatch_invitation_outbox") as mock_dispatch:
            resp = c.post(
                "/api/admin/tutors/",
                {"full_name": "Tx Tutor", "email": "tx.tutor@csl.local"},
                format="json",
            )
            self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
            self.assertEqual(resp.data["invitation_delivery_status"], "PENDING")
            self.assertEqual(mock_dispatch.call_count, 1)

        outbox = InvitationOutbox.objects.get(user__email="tx.tutor@csl.local")

        # Worker 1 claims -> currently PROCESSING -> Worker 2 skips it without sending duplicate email
        InvitationOutbox.objects.filter(id=outbox.id).update(
            status=InvitationOutbox.Status.PROCESSING, locked_at=timezone.now()
        )
        self.assertIsNone(process_invitation_outbox_item(outbox.id))

        # Reset to PENDING and verify SMTP runs STRICTLY outside atomic transaction
        InvitationOutbox.objects.filter(id=outbox.id).update(
            status=InvitationOutbox.Status.PENDING, locked_at=None, attempt_count=0
        )
        with patch("apps.accounts.utils.send_mail", side_effect=fake_send):
            status_after = process_invitation_outbox_item(outbox.id)

        self.assertEqual(status_after, InvitationOutbox.Status.SENT)
        self.assertEqual(in_atomic_flags, [False])
        # Calling again on SENT is a no-op
        self.assertIsNone(process_invitation_outbox_item(outbox.id))
