import time
from datetime import date, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from apps.accounts.models import User
from apps.coding.models import CodingSubmission, CodingTargetPolicy
from apps.coding.services import get_student_day_detail, get_student_lifetime_coding_stats
from apps.imports.models import ImportJob, ImportRow
from apps.organisations.models import TutorBatchAssignment
from apps.projects.models import ProjectAssignment
from tests.base import BasePlatformTestMixin


class AuditRegressionTests(BasePlatformTestMixin, APITestCase):
    def setUp(self):
        self.create_org_tree()
        self.fixed_now = datetime(2026, 12, 4, 15, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        self.student1.created_at = self.fixed_now - timedelta(days=20)
        self.student1.save(update_fields=["created_at"])

    # --- Section A: Coding Progress & Historical Target Preservation ---
    def test_historical_coding_targets_preserved_when_policy_changes(self):
        # Change targets effective 2026-12-04 to 2 LC + 2 HR (total 4)
        CodingTargetPolicy.objects.create(
            effective_from=date(2026, 12, 4),
            required_leetcode=2,
            required_hackerrank=2,
            created_by=self.superuser,
        )
        # Day BEFORE policy change (2026-12-03, Thursday) must still require 3 + 3 = 6!
        prev_day = get_student_day_detail(self.student1, date(2026, 12, 3), now_utc=self.fixed_now)
        self.assertEqual(prev_day["leetcode"]["required"], 3)
        self.assertEqual(prev_day["hackerrank"]["required"], 3)
        self.assertEqual(prev_day["totals"]["required"], 6)

        # Day ON policy change (2026-12-04, Friday) requires 2 + 2 = 4
        curr_day = get_student_day_detail(self.student1, date(2026, 12, 4), now_utc=self.fixed_now)
        self.assertEqual(curr_day["totals"]["required"], 4)

        # Lifetime missed slots for past days still use 6/day, not 4/day
        stats = get_student_lifetime_coding_stats(self.student1, now_utc=self.fixed_now)
        self.assertGreater(stats["missed_slots"], 0)
        self.assertEqual(stats["missed_slots"] % 6, 0)

    # --- Section B: Coding Review Locking (all 6 required scenarios) ---
    def test_coding_review_lock_ownership_expiry_and_bypass_prevention(self):
        s_client = self.auth_client("student1@csl.local")
        t1_client = self.auth_client("tutor1@csl.local")
        t2_client = self.auth_client("tutor2@csl.local")

        with patch("django.utils.timezone.now", return_value=self.fixed_now):
            sub_resp = s_client.post(
                "/api/student/coding/submit/",
                {
                    "date": "2026-12-04",
                    "platform": "LEETCODE",
                    "slot_number": 1,
                    "submission_url": "https://leetcode.com/problems/two-sum/",
                },
                format="json",
            )
            sub_id = sub_resp.data["id"]

            # 1. Cannot review without acquiring lock first
            no_lock = t2_client.post(
                f"/api/tutor/coding/submissions/{sub_id}/review/",
                {"decision": "VERIFIED", "feedback": "Bypass attempt"},
                format="json",
            )
            self.assertEqual(no_lock.status_code, status.HTTP_409_CONFLICT)

            # 2. Tutor A acquires lock
            self.assertEqual(t1_client.post(f"/api/tutor/coding/submissions/{sub_id}/acquire-lock/").status_code, 200)

            # 3. Tutor B cannot acquire active lock
            self.assertEqual(t2_client.post(f"/api/tutor/coding/submissions/{sub_id}/acquire-lock/").status_code, 409)

            # 4. Expired lock is rejected on review until reacquired
            after_expiry = self.fixed_now + timedelta(minutes=15)
            with patch("django.utils.timezone.now", return_value=after_expiry):
                exp_rev = t1_client.post(
                    f"/api/tutor/coding/submissions/{sub_id}/review/",
                    {"decision": "VERIFIED", "feedback": "Stale lock"},
                    format="json",
                )
                self.assertEqual(exp_rev.status_code, status.HTTP_409_CONFLICT)

                # 5. Tutor A reacquires lock and reviews successfully
                self.assertEqual(t1_client.post(f"/api/tutor/coding/submissions/{sub_id}/acquire-lock/").status_code, 200)
                ok_rev = t1_client.post(
                    f"/api/tutor/coding/submissions/{sub_id}/review/",
                    {"decision": "VERIFIED", "feedback": "Verified cleanly"},
                    format="json",
                )
                self.assertEqual(ok_rev.status_code, status.HTTP_200_OK)

                # 6. Duplicate decision rejected
                dup_rev = t2_client.post(
                    f"/api/tutor/coding/submissions/{sub_id}/review/",
                    {"decision": "CHANGES_REQUESTED", "feedback": "Overwrite attempt"},
                    format="json",
                )
                self.assertEqual(dup_rev.status_code, status.HTTP_409_CONFLICT)

    # --- Section C & D: Shared Tutor Project Access & Transitions ---
    def test_shared_tutor_project_access_revocation_and_lock_transitions(self):
        t1_client = self.auth_client("tutor1@csl.local")
        t2_client = self.auth_client("tutor2@csl.local")
        s1_client = self.auth_client("student1@csl.local")

        # Tutor 1 creates project and assigns to student1
        p = t1_client.post(
            "/api/tutor/projects/",
            {
                "title": "Shared Batch Project",
                "description": "Shared description",
                "instructions": "Build CLI",
                "student_id": str(self.student1.id),
            },
            format="json",
        )
        self.assertEqual(p.status_code, status.HTTP_201_CREATED)
        proj_id = p.data["id"]

        # Co-tutor (Tutor 2) can see and update the project definition
        t2_list = t2_client.get("/api/tutor/projects/")
        self.assertEqual(t2_list.status_code, status.HTTP_200_OK)
        self.assertEqual(len(t2_list.data["results"]), 1)
        self.assertEqual(t2_list.data["results"][0]["id"], proj_id)

        # Student submits attempt 1
        assign_id = s1_client.get("/api/student/projects/").data["results"][0]["id"]
        sub1 = s1_client.post(
            f"/api/student/projects/{assign_id}/submit/",
            {"github_url": "https://github.com/student/cli", "description": "Attempt 1"},
            format="json",
        )
        self.assertEqual(sub1.status_code, 201)
        sub1_id = sub1.data["submissions"][0]["id"]

        # Student cannot submit again while SUBMITTED/UNDER_REVIEW
        blocked_sub = s1_client.post(
            f"/api/student/projects/{assign_id}/submit/",
            {"github_url": "https://github.com/student/cli-2", "description": "Attempt 2 too early"},
            format="json",
        )
        self.assertEqual(blocked_sub.status_code, status.HTTP_400_BAD_REQUEST)

        # Tutor 2 cannot review without acquiring lock
        self.assertEqual(
            t2_client.post(
                f"/api/tutor/projects/submissions/{sub1_id}/review/",
                {"decision": "APPROVED", "feedback": "No lock"},
                format="json",
            ).status_code,
            status.HTTP_409_CONFLICT,
        )

        # Tutor 2 acquires lock and approves
        self.assertEqual(t2_client.post(f"/api/tutor/projects/submissions/{sub1_id}/acquire-lock/").status_code, 200)
        self.assertEqual(
            t2_client.post(
                f"/api/tutor/projects/submissions/{sub1_id}/review/",
                {"decision": "APPROVED", "feedback": "Great"},
                format="json",
            ).status_code,
            200,
        )

        # Remove Tutor 1 from Batch 1 -> Tutor 1 loses access to batch project/assignments while creator attribution stays!
        TutorBatchAssignment.objects.filter(tutor=self.tutor1, batch=self.batch1).update(is_active=False)
        self.assertEqual(len(t1_client.get("/api/tutor/projects/").data["results"]), 0)
        self.assertEqual(len(t1_client.get("/api/tutor/projects/assignments/").data["results"]), 0)
        # Tutor 2 still sees project with original creator preserved
        t2_after = t2_client.get("/api/tutor/projects/").data["results"][0]
        self.assertEqual(t2_after["created_by_name"], "Tutor One")

    # --- Section E: Password Token Security, Email Failure Handling & Token Invalidation ---
    def test_no_token_leak_email_failure_and_refresh_invalidation(self):
        su_client = self.auth_client("super@csl.local")

        # 1. Student creation with manual password never exposes password or setup_url and is active immediately
        s_resp = su_client.post(
            "/api/admin/students/",
            {
                "full_name": "No Leak Student",
                "email": "noleak@csl.local",
                "registration_number": "ALPHA26999",
                "batch": str(self.batch1.id),
                "password": "StudentDirect!123",
                "confirm_password": "StudentDirect!123",
            },
            format="json",
        )
        self.assertEqual(s_resp.status_code, 201)
        self.assertNotIn("setup_url", s_resp.data)
        self.assertNotIn("password", s_resp.data)
        self.assertTrue(s_resp.data["is_active"])
        self.assertEqual(s_resp.data["onboarding_status"], "ACTIVE")

        # 2. Super Admin password reset updates password hash directly, invalidates refresh tokens, and needs no email
        s1_login_client = APIClient()
        s1_login_client.post(
            "/api/auth/login/",
            {"login_type": "STUDENT", "registration_number": self.student1.registration_number, "password": "StrongPassword!123"},
            format="json",
        )
        with patch("apps.accounts.utils.send_mail", side_effect=RuntimeError("SMTP down")):
            direct_reset = su_client.post(
                f"/api/admin/students/{self.student1.id}/reset-password/",
                {"new_password": "ResetStudent!999", "confirm_password": "ResetStudent!999"},
                format="json",
            )
            self.assertEqual(direct_reset.status_code, status.HTTP_200_OK)
            self.assertNotIn("password", direct_reset.data["student"])
        self.assertEqual(s1_login_client.post("/api/auth/refresh/").status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(
            APIClient()
            .post(
                "/api/auth/login/",
                {"login_type": "STUDENT", "registration_number": self.student1.registration_number, "password": "ResetStudent!999"},
                format="json",
            )
            .status_code,
            status.HTTP_200_OK,
        )

        # 3. Deactivating a user blacklists their refresh cookie
        s1_client = APIClient()
        s1_client.post(
            "/api/auth/login/",
            {"login_type": "STUDENT", "registration_number": self.student2.registration_number, "password": "StrongPassword!123"},
            format="json",
        )
        self.assertEqual(su_client.post(f"/api/admin/students/{self.student2.id}/toggle-active/").status_code, 200)
        self.assertEqual(s1_client.post("/api/auth/refresh/").status_code, status.HTTP_401_UNAUTHORIZED)

    # --- Section F: Import Reliability (UTF-16, Win-1252, Concurrency, Interrupted Retry) ---
    def test_import_encodings_concurrency_and_interrupted_retry(self):
        su_client = self.auth_client("super@csl.local")

        # UTF-16 & Windows-1252 CSV parsing
        utf16_bytes = "Name,RegNo,Email,Mobile\nJosé García,ALPHA26501,jose@csl.local,9876540501\n".encode("utf-16")
        p1 = su_client.post("/api/admin/imports/parse/", {"file": SimpleUploadedFile("utf16.csv", utf16_bytes)}, format="multipart")
        self.assertEqual(p1.status_code, 201)
        self.assertEqual(p1.data["job"]["detected_encoding"], "utf-16")

        win1252_bytes = "Name;RegNo;Email;Mobile\nRenée Müller;ALPHA26502;renee@csl.local;9876540502\n".encode("cp1252")
        p2 = su_client.post("/api/admin/imports/parse/", {"file": SimpleUploadedFile("win1252.csv", win1252_bytes)}, format="multipart")
        self.assertEqual(p2.status_code, 201)
        job_id = p2.data["job"]["id"]
        self.assertEqual(p2.data["job"]["detected_delimiter"], ";")

        su_client.post(
            f"/api/admin/imports/{job_id}/validate/",
            {
                "column_mapping": {
                    "full_name": "Name",
                    "registration_number": "RegNo",
                    "email": "Email",
                    "mobile_number": "Mobile",
                },
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "batch_id": str(self.batch1.id),
            },
            format="json",
        )

        # Simulate interrupted job or PROCESSING state rejecting concurrent confirmation
        ImportJob.objects.filter(id=job_id).update(status=ImportJob.Status.PROCESSING)
        concurrent = su_client.post(f"/api/admin/imports/{job_id}/confirm/")
        self.assertEqual(concurrent.status_code, status.HTTP_409_CONFLICT)

        # Reset to VALIDATED, confirm once, then repeated confirm rejected with 409
        ImportJob.objects.filter(id=job_id).update(status=ImportJob.Status.VALIDATED)
        ok_conf = su_client.post(f"/api/admin/imports/{job_id}/confirm/")
        self.assertEqual(ok_conf.status_code, 200)
        self.assertEqual(ok_conf.data["job"]["created_count"], 1)
        self.assertEqual(su_client.post(f"/api/admin/imports/{job_id}/confirm/").status_code, status.HTTP_409_CONFLICT)

        # Simulate partial failure retry: mark job PARTIAL with a FAILED row and confirm retry preserves CREATED and processes FAILED
        job = ImportJob.objects.get(id=job_id)
        ImportRow.objects.create(
            job=job,
            row_number=3,
            raw_data={"Mobile": "9876540503"},
            full_name="Retry Student",
            registration_number="ALPHA26503",
            email="retry@csl.local",
            status=ImportRow.Status.FAILED,
            error_message="Transient error",
        )
        job.status = ImportJob.Status.PARTIAL
        job.failed_count = 1
        job.save()

        retry_resp = su_client.post(f"/api/admin/imports/{job_id}/retry/")
        self.assertEqual(retry_resp.status_code, 200)
        self.assertEqual(retry_resp.data["job"]["created_count"], 2)
        self.assertEqual(retry_resp.data["job"]["status"], "COMPLETED")

    # --- Section G: Exhaustive Course Locking Across All Endpoints ---
    def test_course_locking_all_mutation_routes_blocked_after_assignment(self):
        t1_client = self.auth_client("tutor1@csl.local")
        c = t1_client.post("/api/tutor/courses/", {"title": "OS", "description": "Kernels"}, format="json").data
        cid = c["id"]
        t = t1_client.post(f"/api/tutor/courses/{cid}/topics/", {"title": "Processes"}, format="json").data
        tid = t["id"]
        sub = t1_client.post(f"/api/tutor/courses/{cid}/topics/{tid}/subtopics/", {"title": "Threads"}, format="json").data
        sid = sub["id"]

        # Assign to batch -> locks everything
        self.assertEqual(
            t1_client.post(f"/api/tutor/courses/{cid}/assign-batch/", {"batch_id": str(self.batch1.id)}, format="json").status_code,
            201,
        )

        # Every single mutation endpoint must reject!
        self.assertEqual(t1_client.patch(f"/api/tutor/courses/{cid}/", {"title": "New"}, format="json").status_code, 400)
        self.assertEqual(t1_client.delete(f"/api/tutor/courses/{cid}/").status_code, 400)
        self.assertEqual(t1_client.post(f"/api/tutor/courses/{cid}/topics/", {"title": "T2"}, format="json").status_code, 400)
        self.assertEqual(t1_client.patch(f"/api/tutor/courses/{cid}/topics/{tid}/", {"title": "Edit"}, format="json").status_code, 400)
        self.assertEqual(t1_client.delete(f"/api/tutor/courses/{cid}/topics/{tid}/").status_code, 400)
        self.assertEqual(t1_client.post(f"/api/tutor/courses/{cid}/reorder-topics/", {"topic_ids": [tid]}, format="json").status_code, 400)
        self.assertEqual(t1_client.post(f"/api/tutor/courses/{cid}/topics/{tid}/subtopics/", {"title": "S2"}, format="json").status_code, 400)
        self.assertEqual(t1_client.patch(f"/api/tutor/courses/{cid}/topics/{tid}/subtopics/{sid}/", {"title": "Edit"}, format="json").status_code, 400)
        self.assertEqual(t1_client.delete(f"/api/tutor/courses/{cid}/topics/{tid}/subtopics/{sid}/").status_code, 400)
        self.assertEqual(t1_client.post(f"/api/tutor/courses/{cid}/topics/{tid}/reorder-subtopics/", {"subtopic_ids": [sid]}, format="json").status_code, 400)

    # --- Section 3: Query Count & Light-Load Performance ---
    def test_dashboards_bounded_queries_and_response_time(self):
        s_client = self.auth_client("student1@csl.local")
        t_client = self.auth_client("tutor1@csl.local")
        ca_client = self.auth_client("cadmin1@csl.local")

        t0 = time.perf_counter()
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as qctx:
            # Constant O(1) query budget for student dashboard (coding + pool + attendance + assessments + courses + projects)
            r1 = s_client.get("/api/student/dashboard/")
        self.assertLessEqual(len(qctx), 40)
        self.assertEqual(r1.status_code, 200)

        r2 = t_client.get("/api/tutor/dashboard/")
        self.assertEqual(r2.status_code, 200)
        r3 = ca_client.get("/api/college-admin/overview/")
        self.assertEqual(r3.status_code, 200)
        self.assertLess(time.perf_counter() - t0, 2.0)
