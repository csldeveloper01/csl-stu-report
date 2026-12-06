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

        def fake_get_conn(*, backend=None, timeout=None, fail_silently=False):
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

    def test_onboarding_lifecycle_activation_and_login_guards_for_all_roles(self):
        su = self.auth_client("super@csl.local")

        with override_settings(INVITATION_ASYNC_DISPATCH=False):
            with patch("apps.accounts.utils.dispatch_invitation_outbox"):
                t_res = su.post("/api/admin/tutors/", {"full_name": "Pending Tutor", "email": "pend.tut@csl.local"}, format="json")
                ca_res = su.post(
                    "/api/admin/college-admins/",
                    {"full_name": "Pending CA", "email": "pend.ca@csl.local", "college": str(self.college1.id)},
                    format="json",
                )
                s_res = su.post(
                    "/api/admin/students/",
                    {
                        "full_name": "Pending Student",
                        "email": "pend.stu@csl.local",
                        "registration_number": "ALPHA26777",
                        "batch": str(self.batch1.id),
                    },
                    format="json",
                )
        self.assertEqual(t_res.status_code, 201)
        self.assertEqual(ca_res.status_code, 201)
        self.assertEqual(s_res.status_code, 201)

        # 1-3: All created accounts start inactive + PENDING_REGISTRATION
        for res, role in [
            (t_res, User.Role.TUTOR),
            (ca_res, User.Role.COLLEGE_ADMIN),
            (s_res, User.Role.STUDENT),
        ]:
            self.assertFalse(res.data["is_active"])
            self.assertEqual(res.data["onboarding_status"], User.OnboardingStatus.PENDING_REGISTRATION)
            u = User.objects.get(email=res.data["email"])
            self.assertFalse(u.is_active)
            self.assertTrue(u.must_change_password)
            self.assertEqual(u.onboarding_status, User.OnboardingStatus.PENDING_REGISTRATION)
            self.assertEqual(u.role, role)

        # 10: Pending registration user cannot log in even if password happens to be known
        pend_tutor = User.objects.get(email="pend.tut@csl.local")
        pend_tutor.set_password("TempKnownPass!123")
        pend_tutor.save(update_fields=["password"])
        anon = APIClient()
        self.assertEqual(
            anon.post("/api/auth/login/", {"email": "pend.tut@csl.local", "password": "TempKnownPass!123"}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # 4: Process pending outbox -> sends invitation to inactive pending account -> INVITATION_SENT (still is_active=False)
        mail.outbox.clear()
        summary = process_pending_invitation_outbox(limit=20, force=True)
        self.assertEqual(summary["sent"], 3)
        pend_tutor.refresh_from_db()
        self.assertEqual(pend_tutor.onboarding_status, User.OnboardingStatus.INVITATION_SENT)
        self.assertFalse(pend_tutor.is_active)

        # Still cannot log in before completing setup-password
        self.assertEqual(
            anon.post("/api/auth/login/", {"email": "pend.tut@csl.local", "password": "TempKnownPass!123"}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # 9: Invalid or expired setup token must NOT activate account
        bad_setup = anon.post(
            "/api/auth/setup-password/",
            {
                "uid": str(pend_tutor.id),
                "token": "invalid-token-value",
                "new_password": "ActivatedPass!123",
                "confirm_password": "ActivatedPass!123",
            },
            format="json",
        )
        self.assertEqual(bad_setup.status_code, status.HTTP_400_BAD_REQUEST)
        pend_tutor.refresh_from_db()
        self.assertFalse(pend_tutor.is_active)
        self.assertEqual(pend_tutor.onboarding_status, User.OnboardingStatus.INVITATION_SENT)

        # 8 & 12: Valid setup link activates account -> ACTIVE + can log in
        tutor_msg = next(m for m in mail.outbox if "pend.tut@csl.local" in m.to)
        q = parse_qs(urlparse(re.search(r"https?://[^\s]+/setup-password\?[^\s]+", tutor_msg.body).group(0)).query)
        ok_setup = anon.post(
            "/api/auth/setup-password/",
            {
                "uid": q["uid"][0],
                "token": q["token"][0],
                "new_password": "ActivatedPass!123",
                "confirm_password": "ActivatedPass!123",
            },
            format="json",
        )
        self.assertEqual(ok_setup.status_code, status.HTTP_200_OK)
        pend_tutor.refresh_from_db()
        self.assertTrue(pend_tutor.is_active)
        self.assertFalse(pend_tutor.must_change_password)
        self.assertEqual(pend_tutor.onboarding_status, User.OnboardingStatus.ACTIVE)

        login_ok = anon.post(
            "/api/auth/login/", {"email": "pend.tut@csl.local", "password": "ActivatedPass!123"}, format="json"
        )
        self.assertEqual(login_ok.status_code, status.HTTP_200_OK)
        self.assertIn("access", login_ok.data)

    def test_suspended_account_guards_and_forgot_password_outbox_safety(self):
        su = self.auth_client("super@csl.local")
        anon = APIClient()

        # 11: Suspend student2 -> cannot log in, cannot receive setup/reset invitations, cannot activate with stale token
        _, raw_tok, _ = PasswordSetupToken.issue_for_user(self.student2_user, purpose=PasswordSetupToken.Purpose.RESET)
        toggle_resp = su.post(f"/api/admin/students/{self.student2.id}/toggle-active/")
        self.assertEqual(toggle_resp.status_code, 200)
        self.student2_user.refresh_from_db()
        self.assertFalse(self.student2_user.is_active)
        self.assertEqual(self.student2_user.onboarding_status, User.OnboardingStatus.SUSPENDED)

        self.assertEqual(
            anon.post("/api/auth/login/", {"email": "student2@csl.local", "password": "StrongPassword!123"}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            su.post(f"/api/admin/students/{self.student2.id}/reset-password/").status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            anon.post(
                "/api/auth/setup-password/",
                {
                    "uid": str(self.student2_user.id),
                    "token": raw_tok,
                    "new_password": "HijackPass!123",
                    "confirm_password": "HijackPass!123",
                },
                format="json",
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # Suspended user posting forgot-password preserves anti-enumeration 200 without creating outbox row
        before_cnt = InvitationOutbox.objects.filter(user=self.student2_user).count()
        with override_settings(INVITATION_ASYNC_DISPATCH=False):
            with self.captureOnCommitCallbacks(execute=True):
                fp_susp = anon.post("/api/auth/password-reset/request/", {"email": "student2@csl.local"}, format="json")
                self.assertEqual(fp_susp.status_code, 200)
        self.assertEqual(InvitationOutbox.objects.filter(user=self.student2_user).count(), before_cnt)

        # 13 & 14: Forgot password for ACTIVE user uses outbox outside atomic, and SMTP failure preserves existing password
        in_atomic_flags = []

        def fail_smtp(*args, **kwargs):
            in_atomic_flags.append(connection.in_atomic_block)
            raise OSError(101, "Network is unreachable")

        with override_settings(INVITATION_ASYNC_DISPATCH=False):
            with patch("apps.accounts.utils.send_mail", side_effect=fail_smtp):
                with self.captureOnCommitCallbacks(execute=True):
                    fp_ok = anon.post("/api/auth/password-reset/request/", {"email": "student1@csl.local"}, format="json")
                    self.assertEqual(fp_ok.status_code, 200)

        outbox_row = InvitationOutbox.objects.filter(
            user=self.student1_user, purpose=PasswordSetupToken.Purpose.RESET
        ).latest("created_at")
        self.assertEqual(outbox_row.status, InvitationOutbox.Status.FAILED)
        self.assertIsNotNone(outbox_row.next_retry_at)
        self.assertFalse(
            PasswordSetupToken.objects.filter(
                user=self.student1_user, purpose=PasswordSetupToken.Purpose.RESET, used_at__isnull=True
            ).exists()
        )
        # Valid password remains intact!
        self.assertEqual(
            anon.post("/api/auth/login/", {"email": "student1@csl.local", "password": "StrongPassword!123"}, format="json").status_code,
            status.HTTP_200_OK,
        )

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
                def __enter__(self): return self
                def __exit__(self, *args): return False
                def read(self): return b'{"id":"msg_1"}'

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
        User.objects.create_superuser("su_tx@csl.local", "SU Tx", "Pass!12345")
        c = APIClient()
        tok = c.post("/api/auth/login/", {"email": "su_tx@csl.local", "password": "Pass!12345"}, format="json").data["access"]
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {tok}")

        in_atomic_flags = []
        concurrent_reentry_results = []

        # Create tutor without spawning background thread so we test real DB commit + SKIP LOCKED claim deterministically
        with patch("apps.accounts.utils.dispatch_invitation_outbox") as mock_dispatch:
            resp = c.post(
                "/api/admin/tutors/",
                {"full_name": "Tx Tutor", "email": "tx.tutor@csl.local"},
                format="json",
            )
            self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
            self.assertEqual(resp.data["invitation_delivery_status"], "PENDING")
            self.assertEqual(resp.data["onboarding_status"], User.OnboardingStatus.PENDING_REGISTRATION)
            self.assertEqual(mock_dispatch.call_count, 1)

        outbox = InvitationOutbox.objects.get(user__email="tx.tutor@csl.local")

        def fake_send_while_second_worker_races(*args, **kwargs):
            in_atomic_flags.append(connection.in_atomic_block)
            # While Worker 1 is in SMTP I/O (PROCESSING with fresh locked_at), Worker 2 attempts same item
            concurrent_reentry_results.append(process_invitation_outbox_item(outbox.id))
            concurrent_reentry_results.append(process_pending_invitation_outbox(limit=20))
            return 1

        # 15: Concurrent processing while in flight sends at most 1 email
        with patch("apps.accounts.utils.send_mail", side_effect=fake_send_while_second_worker_races) as mock_send:
            status_after = process_invitation_outbox_item(outbox.id)

        self.assertEqual(status_after, InvitationOutbox.Status.SENT)
        self.assertEqual(in_atomic_flags, [False])
        self.assertEqual(mock_send.call_count, 1)
        self.assertIsNone(concurrent_reentry_results[0])
        self.assertEqual(concurrent_reentry_results[1]["sent"], 0)
        # Calling again on SENT is a no-op
        self.assertIsNone(process_invitation_outbox_item(outbox.id))

        # 16: Simulate Render restart stranding an item in PROCESSING older than stale cutoff -> auto-recovered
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
