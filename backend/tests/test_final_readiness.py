from datetime import date, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.core import mail
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import PasswordSetupToken, User
from apps.audit.models import AuditLog
from apps.coding.models import CodingSubmission, CodingTargetPolicy
from apps.coding.services import get_student_day_detail, get_student_lifetime_coding_stats, get_student_month_calendar
from apps.imports.models import ImportJob, ImportRow
from apps.organisations.models import Batch
from apps.students.models import StudentProfile
from apps.students.serializers import StudentAdminSerializer
from tests.base import BasePlatformTestMixin


class FinalReadinessVerificationTests(BasePlatformTestMixin, APITestCase):
    def setUp(self):
        self.create_org_tree()
        self.fixed_now = datetime(2026, 12, 4, 15, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        self.student1.created_at = self.fixed_now - timedelta(days=60)
        self.student1.save(update_fields=["created_at"])

    # =========================================================================
    # PRIORITY 1: CODING TRACKER CORRECTNESS
    # =========================================================================
    def test_p1_slot_targets_policies_decay_boundary_and_metric_consistency(self):
        s_client = self.auth_client("student1@csl.local")
        t1_client = self.auth_client("tutor1@csl.local")

        # 1 & 2. Default 3+3 accepts LC 1..3 and HR 1..3, rejects slot 4
        with patch("django.utils.timezone.now", return_value=self.fixed_now):
            for plat, url in [
                ("LEETCODE", "https://leetcode.com/problems/two-sum/"),
                ("HACKERRANK", "https://www.hackerrank.com/challenges/simple-array-sum"),
            ]:
                for slot in (1, 2, 3):
                    r = s_client.post(
                        "/api/student/coding/submit/",
                        {"date": "2026-12-04", "platform": plat, "slot_number": slot, "submission_url": url},
                        format="json",
                    )
                    self.assertEqual(r.status_code, status.HTTP_201_CREATED)
                bad4 = s_client.post(
                    "/api/student/coding/submit/",
                    {"date": "2026-12-04", "platform": plat, "slot_number": 4, "submission_url": url},
                    format="json",
                )
                self.assertEqual(bad4.status_code, status.HTTP_400_BAD_REQUEST)

        # 3 & 4. Future target policy change (e.g. 4 LC + 2 HR effective 2026-12-07) works without DB constraint crash & preserves past
        CodingTargetPolicy.objects.create(
            effective_from=date(2026, 12, 7),
            required_leetcode=4,
            required_hackerrank=2,
            created_by=self.superuser,
        )
        # Past obligation (2026-12-03) stays 3+3=6
        past_day = get_student_day_detail(self.student1, date(2026, 12, 3), now_utc=self.fixed_now)
        self.assertEqual(past_day["totals"]["required"], 6)
        # Today (2026-12-04) already has DailyCodingProgress snapshot of 3+3=6
        today_day = get_student_day_detail(self.student1, date(2026, 12, 4), now_utc=self.fixed_now)
        self.assertEqual(today_day["totals"]["required"], 6)
        self.assertEqual(today_day["totals"]["pending"], 6)
        self.assertEqual(today_day["totals"]["verified"], 0)

        dec7_now = datetime(2026, 12, 7, 14, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        with patch("django.utils.timezone.now", return_value=dec7_now):
            r4 = s_client.post(
                "/api/student/coding/submit/",
                {
                    "date": "2026-12-07",
                    "platform": "LEETCODE",
                    "slot_number": 4,
                    "submission_url": "https://leetcode.com/problems/3sum/",
                },
                format="json",
            )
            self.assertEqual(r4.status_code, status.HTTP_201_CREATED)
            hr3 = s_client.post(
                "/api/student/coding/submit/",
                {
                    "date": "2026-12-07",
                    "platform": "HACKERRANK",
                    "slot_number": 3,
                    "submission_url": "https://www.hackerrank.com/challenges/compare-the-triplets",
                },
                format="json",
            )
            self.assertEqual(hr3.status_code, status.HTTP_400_BAD_REQUEST)

        # 7 & 8. Late resubmission & late verification AFTER deadline; pending never becomes MISSED
        dec5_now = datetime(2026, 12, 5, 11, 0, tzinfo=ZoneInfo("Asia/Kolkata"))  # Saturday (past 2026-12-04 deadline)
        slot1 = CodingSubmission.objects.get(student=self.student1, date=date(2026, 12, 4), platform="LEETCODE", slot_number=1)
        with patch("django.utils.timezone.now", return_value=dec5_now):
            self.assertEqual(t1_client.post(f"/api/tutor/coding/submissions/{slot1.id}/acquire-lock/").status_code, 200)
            self.assertEqual(
                t1_client.post(
                    f"/api/tutor/coding/submissions/{slot1.id}/review/",
                    {"decision": "CHANGES_REQUESTED", "feedback": "Fix URL"},
                    format="json",
                ).status_code,
                200,
            )
            # Student resubmits past 2026-12-04 deadline -> allowed
            resub = s_client.post(
                "/api/student/coding/submit/",
                {
                    "date": "2026-12-04",
                    "platform": "LEETCODE",
                    "slot_number": 1,
                    "submission_url": "https://leetcode.com/submissions/detail/12345/",
                },
                format="json",
            )
            self.assertEqual(resub.status_code, status.HTTP_200_OK)
            # Tutor verifies after deadline
            self.assertEqual(t1_client.post(f"/api/tutor/coding/submissions/{slot1.id}/acquire-lock/").status_code, 200)
            self.assertEqual(
                t1_client.post(
                    f"/api/tutor/coding/submissions/{slot1.id}/review/",
                    {"decision": "VERIFIED", "feedback": "Approved late"},
                    format="json",
                ).status_code,
                200,
            )

        # 5 & 6. Consistency between calendar & lifetime missed calculations (Dec 1..4)
        cal = get_student_month_calendar(self.student1, 2026, 12, now_utc=dec5_now)
        dec_days = {d["date"]: d for d in cal["days"]}
        # Dec 4 had all 6 submitted (1 verified, 5 pending), so missed MUST be 0 (pending never counted missed)
        self.assertEqual(dec_days["2026-12-04"]["missed"], 0)
        self.assertEqual(dec_days["2026-12-04"]["pending"], 5)
        self.assertEqual(dec_days["2026-12-04"]["verified"], 1)
        self.assertEqual(dec_days["2026-12-04"]["summary_status"], "IN_PROGRESS")

        # 9. Exact 45-day decay boundary from verified_at
        slot1.refresh_from_db()
        just_before_decay = slot1.verified_at + timedelta(days=45) - timedelta(seconds=1)
        exact_decay = slot1.verified_at + timedelta(days=45)

        before_stats = get_student_lifetime_coding_stats(self.student1, now_utc=just_before_decay)
        self.assertEqual(before_stats["active_verified"], 1)
        self.assertEqual(before_stats["decayed_verified"], 0)
        before_day = get_student_day_detail(self.student1, date(2026, 12, 4), now_utc=just_before_decay)
        self.assertEqual(before_day["totals"]["active_verified"], 1)

        exact_stats = get_student_lifetime_coding_stats(self.student1, now_utc=exact_decay)
        self.assertEqual(exact_stats["active_verified"], 0)
        self.assertEqual(exact_stats["decayed_verified"], 1)
        self.assertEqual(exact_stats["lifetime_verified"], 1)
        exact_day = get_student_day_detail(self.student1, date(2026, 12, 4), now_utc=exact_decay)
        self.assertEqual(exact_day["totals"]["decayed"], 1)

    # =========================================================================
    # PRIORITY 2 & 3: REVIEW LOCKS (CODING/COURSES/PROJECTS) & SHARED TUTOR RBAC
    # =========================================================================
    def test_p2_p3_review_locks_and_shared_tutor_permissions_across_all_domains(self):
        t1 = self.auth_client("tutor1@csl.local")
        t2 = self.auth_client("tutor2@csl.local")
        s1 = self.auth_client("student1@csl.local")
        s2 = self.auth_client("student2@csl.local")  # Batch 2 (unassigned to tutor1/tutor2)
        su = self.auth_client("super@csl.local")

        # Shared batch student visibility + unassigned batch isolation
        t1_students = [r["id"] for r in t1.get("/api/tutor/students/").data["results"]]
        t2_students = [r["id"] for r in t2.get("/api/tutor/students/").data["results"]]
        self.assertIn(str(self.student1.id), t1_students)
        self.assertIn(str(self.student1.id), t2_students)
        self.assertNotIn(str(self.student2.id), t1_students)
        self.assertEqual(t1.get(f"/api/tutor/students/{self.student2.id}/").status_code, status.HTTP_404_NOT_FOUND)

        # Create coding, course topic, and project submissions for student1
        with patch("django.utils.timezone.now", return_value=self.fixed_now):
            code_id = s1.post(
                "/api/student/coding/submit/",
                {"date": "2026-12-04", "platform": "LEETCODE", "slot_number": 1, "submission_url": "https://leetcode.com/problems/two-sum/"},
                format="json",
            ).data["id"]

        cid = t1.post("/api/tutor/courses/", {"title": "Algorithms", "description": "Graphs"}, format="json").data["id"]
        tid = t1.post(f"/api/tutor/courses/{cid}/topics/", {"title": "BFS"}, format="json").data["id"]
        ca_id = t1.post(f"/api/tutor/courses/{cid}/assign-batch/", {"batch_id": str(self.batch1.id)}, format="json").data["id"]
        topic_prog_id = s1.post(f"/api/student/courses/{ca_id}/topics/{tid}/complete/", {"student_notes": "Done"}, format="json").data["id"]

        pid = t1.post(
            "/api/tutor/projects/",
            {"title": "Graph Engine", "description": "Desc", "instructions": "Inst", "student_id": str(self.student1.id)},
            format="json",
        ).data["id"]
        pa_id = s1.get("/api/student/projects/").data["results"][0]["id"]
        proj_sub_id = s1.post(
            f"/api/student/projects/{pa_id}/submit/",
            {"github_url": "https://github.com/s1/graph", "description": "v1"},
            format="json",
        ).data["submissions"][0]["id"]

        # Both co-tutors see course, project (retaining creator), and pending queues
        self.assertEqual(len(t2.get("/api/tutor/courses/").data["results"]), 1)
        t2_proj = t2.get("/api/tutor/projects/").data["results"][0]
        self.assertEqual(t2_proj["id"], pid)
        self.assertEqual(t2_proj["created_by_name"], "Tutor One")

        # Helper to exercise full lock lifecycle on any domain
        for kind, base_url, decision in [
            ("coding", f"/api/tutor/coding/submissions/{code_id}", "VERIFIED"),
            ("course", f"/api/tutor/courses/approvals/{topic_prog_id}", "COMPLETED"),
            ("project", f"/api/tutor/projects/submissions/{proj_sub_id}", "APPROVED"),
        ]:
            # Review without lock fails (409)
            self.assertEqual(t2.post(f"{base_url}/review/", {"decision": decision, "feedback": "ok"}, format="json").status_code, 409)
            # Tutor 1 acquires lock -> Tutor 2 cannot acquire or review
            self.assertEqual(t1.post(f"{base_url}/acquire-lock/").status_code, 200)
            self.assertEqual(t2.post(f"{base_url}/acquire-lock/").status_code, 409)
            self.assertEqual(t2.post(f"{base_url}/review/", {"decision": decision, "feedback": "steal"}, format="json").status_code, 409)
            # Lock renewal by Tutor 1 succeeds
            self.assertEqual(t1.post(f"{base_url}/acquire-lock/").status_code, 200)
            # Explicit release frees lock for Tutor 2
            self.assertEqual(t1.post(f"{base_url}/release-lock/").status_code, 200)
            self.assertEqual(t2.post(f"{base_url}/acquire-lock/").status_code, 200)
            # Expired lock rejected for Tutor 2; Tutor 1 can reacquire after expiry
            after_exp = timezone.now() + timedelta(minutes=15)
            with patch("django.utils.timezone.now", return_value=after_exp):
                self.assertEqual(t2.post(f"{base_url}/review/", {"decision": decision, "feedback": "expired"}, format="json").status_code, 409)
                self.assertEqual(t1.post(f"{base_url}/acquire-lock/").status_code, 200)
                self.assertEqual(t1.post(f"{base_url}/release-lock/").status_code, 200)

        # Revoke Tutor 1's batch assignment while Tutor 1 holds active locks -> review rejected & locks cleared for Tutor 2
        self.assertEqual(t1.post(f"/api/tutor/coding/submissions/{code_id}/acquire-lock/").status_code, 200)
        self.assertEqual(t1.post(f"/api/tutor/courses/approvals/{topic_prog_id}/acquire-lock/").status_code, 200)
        self.assertEqual(t1.post(f"/api/tutor/projects/submissions/{proj_sub_id}/acquire-lock/").status_code, 200)

        rem = su.post(f"/api/organisations/batches/{self.batch1.id}/remove-tutor/", {"tutor_id": str(self.tutor1.id)}, format="json")
        self.assertEqual(rem.status_code, 200)

        # Removed tutor immediately denied on lock/review/student/project endpoints
        self.assertEqual(t1.post(f"/api/tutor/coding/submissions/{code_id}/review/", {"decision": "VERIFIED"}, format="json").status_code, 404)
        self.assertEqual(t1.post(f"/api/tutor/courses/approvals/{topic_prog_id}/review/", {"decision": "COMPLETED"}, format="json").status_code, 404)
        self.assertEqual(t1.post(f"/api/tutor/projects/submissions/{proj_sub_id}/review/", {"decision": "APPROVED"}, format="json").status_code, 404)
        self.assertEqual(len(t1.get("/api/tutor/projects/").data["results"]), 0)

        # Locks cleared on revocation so Tutor 2 can immediately acquire, approve, and block duplicate decisions!
        for base_url, decision in [
            (f"/api/tutor/coding/submissions/{code_id}", "VERIFIED"),
            (f"/api/tutor/courses/approvals/{topic_prog_id}", "COMPLETED"),
            (f"/api/tutor/projects/submissions/{proj_sub_id}", "APPROVED"),
        ]:
            self.assertEqual(t2.post(f"{base_url}/acquire-lock/").status_code, 200)
            self.assertEqual(t2.post(f"{base_url}/review/", {"decision": decision, "feedback": "Approved by T2"}, format="json").status_code, 200)
            # Duplicate decision rejected
            self.assertEqual(t2.post(f"{base_url}/review/", {"decision": decision, "feedback": "Dup"}, format="json").status_code, 409)

        # Student2 in batch2 cannot interfere with batch1 courses
        self.assertEqual(s2.get(f"/api/student/courses/{ca_id}/").status_code, 404)

    # =========================================================================
    # PRIORITY 4: STUDENT BATCH IMMUTABILITY
    # =========================================================================
    def test_p4_student_batch_immutability_across_api_serializer_and_orm(self):
        su = self.auth_client("super@csl.local")

        # 1. API PATCH & PUT rejected
        self.assertEqual(
            su.patch(f"/api/admin/students/{self.student1.id}/", {"batch": str(self.batch2.id)}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        # 2. Direct DRF serializer update rejected
        ser = StudentAdminSerializer(self.student1, data={"batch": str(self.batch2.id)}, partial=True)
        self.assertFalse(ser.is_valid())
        self.assertIn("batch", ser.errors)

        # 3. Direct ORM model.save() rejected!
        self.student1.batch = self.batch2
        with self.assertRaises(DjangoValidationError):
            self.student1.save()
        self.student1.refresh_from_db()
        self.assertEqual(self.student1.batch_id, self.batch1.id)

        # 4. Controlled administrative correction without confirmation or short reason rejected
        self.assertEqual(
            su.post(
                f"/api/admin/students/{self.student1.id}/correct-batch/",
                {"batch_id": str(self.batch2.id), "reason": "Wrong batch", "confirm_correction": False},
                format="json",
            ).status_code,
            400,
        )
        # Valid controlled correction succeeds & creates audit trail
        ok = su.post(
            f"/api/admin/students/{self.student1.id}/correct-batch/",
            {
                "batch_id": str(self.batch2.id),
                "reason": "Corrected initial onboarding clerical batch mismatch",
                "confirm_correction": True,
            },
            format="json",
        )
        self.assertEqual(ok.status_code, 200)
        self.student1.refresh_from_db()
        self.assertEqual(self.student1.batch_id, self.batch2.id)
        self.assertTrue(AuditLog.objects.filter(action="STUDENT_BATCH_CORRECTED", target_id=str(self.student1.id)).exists())

    # =========================================================================
    # PRIORITY 5: IMPORT SAFETY (INTERRUPTION, RECOVERY, NO DUPLICATES, NO LEAKS)
    # =========================================================================
    def test_p5_import_interruption_recovery_concurrency_and_zero_token_leaks(self):
        su = self.auth_client("super@csl.local")
        csv_bytes = (
            "Name,RegNo,Email\n"
            "Int One,INT2601,int1@csl.local\n"
            "Int Two,INT2602,int2@csl.local\n"
        ).encode("utf-8")
        parse = su.post("/api/admin/imports/parse/", {"file": SimpleUploadedFile("int.csv", csv_bytes)}, format="multipart")
        self.assertEqual(parse.status_code, 201)
        job_id = parse.data["job"]["id"]
        self.assertNotIn("setup_url", str(parse.data))

        val = su.post(
            f"/api/admin/imports/{job_id}/validate/",
            {
                "column_mapping": {"full_name": "Name", "registration_number": "RegNo", "email": "Email"},
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "new_batch_name": "Interrupted Cohort 2026",
            },
            format="json",
        )
        self.assertEqual(val.status_code, 200)

        # Simulate mid-run crash: new batch created + row 1 CREATED + job left stuck in PROCESSING
        batch = Batch.objects.create(department=self.dept1, name="Interrupted Cohort 2026")
        u1 = User.objects.create_user(email="int1@csl.local", full_name="Int One", role=User.Role.STUDENT, must_change_password=True)
        s1 = StudentProfile.objects.create(user=u1, batch=batch, registration_number="INT2601")
        job = ImportJob.objects.get(id=job_id)
        job.batch = batch
        job.status = ImportJob.Status.PROCESSING
        job.save()
        row1 = job.rows.order_by("row_number").first()
        row1.status = ImportRow.Status.CREATED
        row1.created_student = s1
        row1.save()

        # Simultaneous /confirm/ rejected with 409 while PROCESSING
        self.assertEqual(su.post(f"/api/admin/imports/{job_id}/confirm/").status_code, status.HTTP_409_CONFLICT)

        # Explicit /retry/ recovers interrupted PROCESSING job: reuses same batch, skips CREATED row 1, creates row 2, zero duplicates
        retry = su.post(f"/api/admin/imports/{job_id}/retry/")
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(retry.data["job"]["status"], "COMPLETED")
        self.assertEqual(retry.data["job"]["created_count"], 2)
        self.assertEqual(Batch.objects.filter(department=self.dept1, name="Interrupted Cohort 2026").count(), 1)
        self.assertEqual(StudentProfile.objects.filter(registration_number__in=["INT2601", "INT2602"]).count(), 2)
        self.assertNotIn("setup_invitations", retry.data)
        self.assertNotIn("setup_url", str(retry.data))

        # Repeated retry or confirm after COMPLETED rejected (409)
        self.assertEqual(su.post(f"/api/admin/imports/{job_id}/confirm/").status_code, 409)
        self.assertEqual(su.post(f"/api/admin/imports/{job_id}/retry/").status_code, 409)

    # =========================================================================
    # PRIORITY 6: AUTHENTICATION, ROTATION, REVOCATION & EMAIL FAILURE SAFETY
    # =========================================================================
    def test_p6_auth_lifecycle_token_invalidation_and_email_failure_handling(self):
        client = APIClient()
        login_res = client.post(
            "/api/auth/login/",
            {"email": "student1@csl.local", "password": "StrongPassword!123"},
            format="json",
        )
        self.assertEqual(login_res.status_code, 200)
        access_tok = AccessToken(login_res.data["access"])
        first_refresh = client.cookies["csl_refresh_token"].value

        # Simulate expired access token -> rejected with 401
        access_tok["exp"] = int((timezone.now() - timedelta(minutes=5)).timestamp())
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {str(access_tok)}")
        self.assertEqual(client.get("/api/auth/me/").status_code, status.HTTP_401_UNAUTHORIZED)

        # Refresh rotates token & blacklists previous refresh token
        client.credentials()
        ref_res = client.post("/api/auth/refresh/")
        self.assertEqual(ref_res.status_code, 200)
        second_refresh = client.cookies["csl_refresh_token"].value
        self.assertNotEqual(first_refresh, second_refresh)

        # Replay of rotated-out old refresh token fails with 401
        replay_client = APIClient()
        replay_client.cookies["csl_refresh_token"] = first_refresh
        self.assertEqual(replay_client.post("/api/auth/refresh/").status_code, status.HTTP_401_UNAUTHORIZED)

        # Password change revokes current refresh token
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {ref_res.data['access']}")
        chg = client.post(
            "/api/auth/change-password/",
            {
                "current_password": "StrongPassword!123",
                "new_password": "RotatedStrongPassword!456",
                "confirm_password": "RotatedStrongPassword!456",
            },
            format="json",
        )
        self.assertEqual(chg.status_code, 200)
        self.assertEqual(client.post("/api/auth/refresh/").status_code, status.HTTP_401_UNAUTHORIZED)

        # Self-service password reset when email fails MUST invalidate newly issued reset token without breaking password!
        with self.settings(INVITATION_ASYNC_DISPATCH=False):
            with patch("apps.accounts.utils.send_mail", side_effect=RuntimeError("SMTP down")):
                with self.captureOnCommitCallbacks(execute=True):
                    rst_fail = APIClient().post(
                        "/api/auth/password-reset/request/", {"email": "student1@csl.local"}, format="json"
                    )
                    self.assertEqual(rst_fail.status_code, 200)
        self.assertFalse(
            PasswordSetupToken.objects.filter(
                user=self.student1_user, purpose=PasswordSetupToken.Purpose.RESET, used_at__isnull=True
            ).exists()
        )

        # Self-service password reset succeeds when outbox delivers email; expired token rejected
        mail.outbox.clear()
        with self.settings(INVITATION_ASYNC_DISPATCH=False):
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(
                    APIClient()
                    .post("/api/auth/password-reset/request/", {"email": "student1@csl.local"}, format="json")
                    .status_code,
                    200,
                )
        self.assertEqual(len(mail.outbox), 1)
        tok_obj = PasswordSetupToken.objects.filter(
            user=self.student1_user, purpose=PasswordSetupToken.Purpose.RESET, used_at__isnull=True
        ).first()
        self.assertIsNotNone(tok_obj)

        # Simulate expired setup token
        _, raw_expired, _ = PasswordSetupToken.issue_for_user(self.tutor2, valid_hours=-1)
        exp_setup = APIClient().post(
            "/api/auth/setup-password/",
            {
                "uid": str(self.tutor2.id),
                "token": raw_expired,
                "new_password": "NewTutorPassword!123",
                "confirm_password": "NewTutorPassword!123",
            },
            format="json",
        )
        self.assertEqual(exp_setup.status_code, status.HTTP_400_BAD_REQUEST)

        # Deactivation via PATCH also blacklists refresh tokens
        su = self.auth_client("super@csl.local")
        s2_login = APIClient()
        s2_login.post("/api/auth/login/", {"email": "student2@csl.local", "password": "StrongPassword!123"}, format="json")
        self.assertEqual(
            su.patch(f"/api/admin/students/{self.student2.id}/", {"is_active": False}, format="json").status_code,
            200,
        )
        self.assertEqual(s2_login.post("/api/auth/refresh/").status_code, status.HTTP_401_UNAUTHORIZED)
