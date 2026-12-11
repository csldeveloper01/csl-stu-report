import re
import time
from datetime import datetime
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from apps.accounts.models import User
from apps.accounts.utils import process_pending_invitation_outbox
from apps.audit.models import AuditLog
from apps.students.models import StudentProfile


def _extract_setup_query_from_outbox(recipient_email: str) -> dict:
    for msg in reversed(mail.outbox):
        if recipient_email in msg.to:
            match = re.search(r"https?://[^\s]+/setup-password\?[^\s]+", msg.body)
            if match:
                return parse_qs(urlparse(match.group(0)).query)
    raise AssertionError(f"No setup email found for {recipient_email}")


class EndToEndAndPerformanceTests(APITestCase):
    def test_full_18_step_platform_workflow_and_audit_trail(self):
        User.objects.create_superuser(
            email="root@csl.local", full_name="Root Superuser", password="RootPassword!123"
        )
        su_client = APIClient()
        login_su = su_client.post("/api/auth/login/", {"email": "root@csl.local", "password": "RootPassword!123"}, format="json")
        self.assertEqual(login_su.status_code, 200)
        su_client.credentials(HTTP_AUTHORIZATION=f"Bearer {login_su.data['access']}")

        # 1. Superuser creates college
        col = su_client.post("/api/organisations/colleges/", {"name": "CSL Institute", "code": "CSLI"}, format="json")
        self.assertEqual(col.status_code, 201)
        college_id = col.data["id"]

        # 2. Superuser creates department
        dept = su_client.post(
            "/api/organisations/departments/",
            {"college": college_id, "name": "Computer Science", "code": "CS"},
            format="json",
        )
        self.assertEqual(dept.status_code, 201)
        dept_id = dept.data["id"]

        # 3. Superuser creates batch & marks it active for the legacy E2E workflow
        batch = su_client.post(
            "/api/organisations/batches/",
            {
                "department": dept_id,
                "name": "CS Batch 1",
                "planned_start_date": "2026-12-01",
                "end_date": "2026-12-31",
            },
            format="json",
        )
        self.assertEqual(batch.status_code, 201)
        batch_id = batch.data["id"]
        from apps.organisations.models import Batch
        Batch.objects.filter(id=batch_id).update(
            lifecycle_status=Batch.LifecycleStatus.ACTIVE,
            is_active=True,
            actual_start_date="2026-12-01",
        )

        # 4. Superuser imports students (auto-generated password RegNoLast4-MobileLast4, active immediately, no email)
        csv_data = (
            b"Name,RegNo,Email,Mobile\n"
            b"Priya Nair,CSLI2601,priya@csl.local,9876543210\n"
            b"Arjun Rao,CSLI2602,arjun@csl.local,9876540012\n"
        )
        upload = SimpleUploadedFile("batch1.csv", csv_data, content_type="text/csv")
        parsed = su_client.post("/api/admin/imports/parse/", {"file": upload}, format="multipart")
        job_id = parsed.data["job"]["id"]
        su_client.post(
            f"/api/admin/imports/{job_id}/validate/",
            {
                "column_mapping": {
                    "full_name": "Name",
                    "registration_number": "RegNo",
                    "email": "Email",
                    "mobile_number": "Mobile",
                },
                "college_id": college_id,
                "department_id": dept_id,
                "batch_id": batch_id,
            },
            format="json",
        )
        conf = su_client.post(f"/api/admin/imports/{job_id}/confirm/")
        self.assertEqual(conf.status_code, 200)
        self.assertEqual(conf.data["job"]["created_count"], 2)
        self.assertNotIn("setup_invitations", conf.data)
        self.assertEqual(len(mail.outbox), 0)

        # 5 & 6. Superuser creates 2 tutors with direct initial passwords and assigns both to the batch
        t1 = su_client.post(
            "/api/admin/tutors/",
            {
                "email": "t1@csl.local",
                "full_name": "Tutor A",
                "password": "TutorAPass!123",
                "confirm_password": "TutorAPass!123",
            },
            format="json",
        )
        t2 = su_client.post(
            "/api/admin/tutors/",
            {
                "email": "t2@csl.local",
                "full_name": "Tutor B",
                "password": "TutorBPass!123",
                "confirm_password": "TutorBPass!123",
            },
            format="json",
        )
        self.assertEqual(t1.status_code, 201)
        self.assertEqual(t2.status_code, 201)
        self.assertNotIn("setup_url", t1.data)
        self.assertNotIn("password", t1.data)
        assign_tutors = su_client.post(
            f"/api/organisations/batches/{batch_id}/assign-tutors/",
            {"tutor_ids": [t1.data["id"], t2.data["id"]]},
            format="json",
        )
        self.assertEqual(assign_tutors.status_code, 200)

        # Superuser creates College Admin with direct initial password
        ca = su_client.post(
            "/api/admin/college-admins/",
            {
                "email": "ca@csl.local",
                "full_name": "Dean Monitor",
                "college": college_id,
                "password": "AdminPassword!123",
                "confirm_password": "AdminPassword!123",
            },
            format="json",
        )
        self.assertEqual(ca.status_code, 201)
        self.assertNotIn("setup_url", ca.data)
        self.assertNotIn("password", ca.data)

        # Login tutor 1, tutor 2, student (using generated formula 2601-Pri -> mandatory change), college admin immediately
        def login_as(identifier, pw, login_type="STAFF"):
            c = APIClient()
            payload = (
                {"login_type": "STUDENT", "registration_number": identifier, "password": pw}
                if login_type == "STUDENT"
                else {"login_type": "STAFF", "email": identifier, "password": pw}
            )
            r = c.post("/api/auth/login/", payload, format="json")
            self.assertEqual(r.status_code, 200)
            c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
            return c, r.data["user"]

        t1_client, _ = login_as("t1@csl.local", "TutorAPass!123")
        t2_client, _ = login_as("t2@csl.local", "TutorBPass!123")
        s_client, s_user = login_as("CSLI2601", "2601-Pri", login_type="STUDENT")
        self.assertTrue(s_user["must_change_password"])
        self.assertEqual(s_client.get("/api/student/dashboard/").status_code, 403)
        chg_res = s_client.post(
            "/api/auth/change-password/",
            {
                "current_password": "2601-Pri",
                "new_password": "PriyaStrong!123",
                "confirm_password": "PriyaStrong!123",
            },
            format="json",
        )
        self.assertEqual(chg_res.status_code, 200)
        s_client.credentials(HTTP_AUTHORIZATION=f"Bearer {chg_res.data['access']}")
        ca_client, _ = login_as("ca@csl.local", "AdminPassword!123")

        # 7, 8, 9. Tutor creates course, adds topic, assigns to batch -> course becomes locked
        course = t1_client.post(
            "/api/tutor/courses/",
            {"title": "Backend Engineering", "description": "Python & SQL"},
            format="json",
        )
        course_id = course.data["id"]
        topic = t1_client.post(
            f"/api/tutor/courses/{course_id}/topics/",
            {"title": "Relational Modeling", "description": "3NF & Indexes", "learning_content": "PostgreSQL basics"},
            format="json",
        )
        topic_id = topic.data["id"]
        c_assign = t1_client.post(
            f"/api/tutor/courses/{course_id}/assign-batch/",
            {"batch_id": batch_id},
            format="json",
        )
        self.assertEqual(c_assign.status_code, 201)
        assignment_id = c_assign.data["id"]
        self.assertEqual(
            t1_client.patch(f"/api/tutor/courses/{course_id}/", {"title": "Locked Edit"}, format="json").status_code,
            400,
        )

        # 10, 11, 12. Student submits coding links, Tutor 2 locks & verifies
        fixed_now = datetime(2026, 12, 4, 15, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        with patch("django.utils.timezone.now", return_value=fixed_now):
            sub_c = s_client.post(
                "/api/student/coding/submit/",
                {
                    "date": "2026-12-04",
                    "platform": "LEETCODE",
                    "slot_number": 1,
                    "submission_url": "https://leetcode.com/problems/valid-anagram/",
                },
                format="json",
            )
            self.assertEqual(sub_c.status_code, 201)
            self.assertEqual(t2_client.post(f"/api/tutor/coding/submissions/{sub_c.data['id']}/acquire-lock/").status_code, 200)
            ver_c = t2_client.post(
                f"/api/tutor/coding/submissions/{sub_c.data['id']}/review/",
                {"decision": "VERIFIED", "feedback": "Clean O(n) solution"},
                format="json",
            )
            self.assertEqual(ver_c.status_code, 200)

        # 13, 14. Tutor creates project for Priya, Priya submits, Tutor locks & approves
        priya_profile = StudentProfile.objects.get(registration_number="CSLI2601")
        proj = t1_client.post(
            "/api/tutor/projects/",
            {
                "title": "Inventory API",
                "description": "CRUD service",
                "instructions": "Deploy and document",
                "student_id": str(priya_profile.id),
            },
            format="json",
        )
        self.assertEqual(proj.status_code, 201)
        proj_assign_id = s_client.get("/api/student/projects/").data["results"][0]["id"]
        proj_sub = s_client.post(
            f"/api/student/projects/{proj_assign_id}/submit/",
            {"github_url": "https://github.com/priya/inventory-api", "description": "Complete implementation"},
            format="json",
        )
        self.assertEqual(proj_sub.status_code, 201)
        proj_sub_id = proj_sub.data["submissions"][0]["id"]
        self.assertEqual(t1_client.post(f"/api/tutor/projects/submissions/{proj_sub_id}/acquire-lock/").status_code, 200)
        self.assertEqual(
            t1_client.post(
                f"/api/tutor/projects/submissions/{proj_sub_id}/review/",
                {"decision": "APPROVED", "feedback": "Solid implementation"},
                format="json",
            ).status_code,
            200,
        )

        # 15, 16. Priya marks course topic complete, Tutor 1 locks & approves
        t_req = s_client.post(
            f"/api/student/courses/{assignment_id}/topics/{topic_id}/complete/",
            {"student_notes": "Completed exercises"},
            format="json",
        )
        self.assertEqual(t_req.status_code, 200)
        self.assertEqual(t1_client.post(f"/api/tutor/courses/approvals/{t_req.data['id']}/acquire-lock/").status_code, 200)
        self.assertEqual(
            t1_client.post(
                f"/api/tutor/courses/approvals/{t_req.data['id']}/review/",
                {"decision": "COMPLETED", "feedback": "Approved"},
                format="json",
            ).status_code,
            200,
        )

        # 17. College Admin views real college-level progress
        ca_ov = ca_client.get("/api/college-admin/overview/")
        self.assertEqual(ca_ov.status_code, 200)
        self.assertEqual(ca_ov.data["metrics"]["total_students"], 2)
        self.assertEqual(ca_ov.data["coding_progress"]["verified"], 1)
        self.assertEqual(ca_ov.data["project_progress"]["approved"], 1)
        self.assertEqual(ca_ov.data["course_progress"]["approved_topics"], 1)

        # 18. Unauthorised operations blocked + Audit trail recorded
        self.assertEqual(s_client.get("/api/college-admin/overview/").status_code, 403)
        self.assertEqual(ca_client.post("/api/tutor/courses/", {"title": "No", "description": "No"}, format="json").status_code, 403)
        self.assertGreaterEqual(AuditLog.objects.count(), 10)

    def test_realistic_load_import_and_dashboard_performance(self):
        """Measure bulk 100-student CSV import and multi-student coding/dashboard queries."""
        User.objects.create_superuser(
            email="perf@csl.local", full_name="Perf Admin", password="RootPassword!123"
        )
        su_client = APIClient()
        tok = su_client.post("/api/auth/login/", {"email": "perf@csl.local", "password": "RootPassword!123"}, format="json").data["access"]
        su_client.credentials(HTTP_AUTHORIZATION=f"Bearer {tok}")

        col_id = su_client.post("/api/organisations/colleges/", {"name": "Perf College", "code": "PERF"}, format="json").data["id"]
        dept_id = su_client.post("/api/organisations/departments/", {"college": col_id, "name": "CSE", "code": "CSE"}, format="json").data["id"]
        batch_id = su_client.post("/api/organisations/batches/", {"department": dept_id, "name": "Perf Batch"}, format="json").data["id"]

        lines = ["Name,RegNo,Email,Mobile"]
        for i in range(1, 101):
            lines.append(f"Student {i},PERF{i:04d},perfstudent{i}@csl.local,987650{i:04d}")
        csv_bytes = "\n".join(lines).encode("utf-8")

        t0 = time.perf_counter()
        p = su_client.post("/api/admin/imports/parse/", {"file": SimpleUploadedFile("100.csv", csv_bytes)}, format="multipart")
        job_id = p.data["job"]["id"]
        su_client.post(
            f"/api/admin/imports/{job_id}/validate/",
            {
                "column_mapping": {
                    "full_name": "Name",
                    "registration_number": "RegNo",
                    "email": "Email",
                    "mobile_number": "Mobile",
                },
                "college_id": col_id,
                "department_id": dept_id,
                "batch_id": batch_id,
            },
            format="json",
        )
        c = su_client.post(f"/api/admin/imports/{job_id}/confirm/")
        import_elapsed = time.perf_counter() - t0
        self.assertEqual(c.status_code, 200)
        self.assertEqual(c.data["job"]["created_count"], 100)
        self.assertLess(import_elapsed, 15.0)
