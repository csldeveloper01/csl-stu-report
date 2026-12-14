import io
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import openpyxl
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from apps.accounts.models import Notification, User
from apps.attendance.models import AttendanceSession, StudentAttendance
from apps.coding.models import CodingSubmission
from apps.organisations.models import Batch, TutorBatchAssignment
from apps.students.models import StudentProfile
from tests.base import BasePlatformTestMixin


class BugfixesAndFeaturesTests(BasePlatformTestMixin, APITestCase):
    def setUp(self):
        self.create_org_tree()
        self.super_client = self.auth_client("super@csl.local")
        self.cadmin_client = self.auth_client("cadmin1@csl.local")
        self.tutor_client = self.auth_client("tutor1@csl.local")
        self.student_client = self.auth_client("ALPHA26001")

    def test_college_admin_coding_analytics_and_superuser_overview_no_500(self):
        CodingSubmission.objects.create(
            student=self.student1,
            batch=self.batch1,
            date=timezone.localdate(),
            platform=CodingSubmission.Platform.LEETCODE,
            slot_number=1,
            problem_title="Two Sum",
            submission_url="https://leetcode.com/problems/two-sum/",
            status=CodingSubmission.Status.VERIFIED,
            verified_at=timezone.now(),
        )
        res_ca = self.cadmin_client.get("/api/college-admin/analytics/coding/")
        self.assertEqual(res_ca.status_code, status.HTTP_200_OK)
        self.assertIn("department_comparison", res_ca.data)
        self.assertIn("batch_comparison", res_ca.data)
        self.assertEqual(len(res_ca.data["batch_comparison"]), 1)
        self.assertEqual(res_ca.data["batch_comparison"][0]["department__name"], "Computer Science")

        res_su = self.super_client.get("/api/admin/overview/")
        self.assertEqual(res_su.status_code, status.HTTP_200_OK)
        self.assertIn("metrics", res_su.data)
        self.assertEqual(res_su.data["metrics"]["batches_total"], 2)

    def test_new_batch_defaults_inactive_and_tutor_can_import_pool_without_auto_activation(self):
        res_create = self.super_client.post(
            "/api/organisations/batches/",
            {
                "college": str(self.college1.id),
                "department_ids": [str(self.dept1.id)],
                "name": "CSE Inactive Cohort",
                "code": "CSE-INACT-01",
                "planned_start_date": "2026-07-01",
                "end_date": "2026-07-10",
            },
            format="json",
        )
        self.assertEqual(res_create.status_code, status.HTTP_201_CREATED)
        inactive_batch = Batch.objects.get(id=res_create.data["id"])
        self.assertEqual(inactive_batch.lifecycle_status, Batch.LifecycleStatus.INACTIVE)
        self.assertFalse(inactive_batch.is_active)

        TutorBatchAssignment.objects.create(
            tutor=self.tutor1, batch=inactive_batch, is_active=True, assigned_by=self.superuser
        )

        csv_bytes = (
            b"Platform,Problem Link\n"
            b"LEETCODE,https://leetcode.com/problems/valid-parentheses/\n"
        )
        upload = SimpleUploadedFile("pool.csv", csv_bytes, content_type="text/csv")
        parse_res = self.tutor_client.post(
            f"/api/tutor/coding/batches/{inactive_batch.id}/pool/parse/",
            {"file": upload},
            format="multipart",
        )
        self.assertEqual(parse_res.status_code, status.HTTP_201_CREATED)
        job_id = parse_res.data["job_id"]

        conf_res = self.tutor_client.post(
            f"/api/tutor/coding/batches/{inactive_batch.id}/pool/confirm/",
            {"job_id": job_id},
            format="json",
        )
        self.assertEqual(conf_res.status_code, status.HTTP_200_OK)
        self.assertEqual(conf_res.data["created_count"], 1)

        inactive_batch.refresh_from_db()
        self.assertEqual(inactive_batch.lifecycle_status, Batch.LifecycleStatus.INACTIVE)
        self.assertFalse(inactive_batch.is_active)

        # Completed batch remains locked for pool import
        inactive_batch.lifecycle_status = Batch.LifecycleStatus.COMPLETED
        inactive_batch.save()
        upload2 = SimpleUploadedFile("pool2.csv", csv_bytes, content_type="text/csv")
        locked_res = self.tutor_client.post(
            f"/api/tutor/coding/batches/{inactive_batch.id}/pool/parse/",
            {"file": upload2},
            format="multipart",
        )
        self.assertEqual(locked_res.status_code, status.HTTP_409_CONFLICT)

    def test_project_assignment_notifies_assigned_students_without_duplicates(self):
        extra_user = User.objects.create_user(
            email="stu_proj@csl.local",
            full_name="Project Extra Student",
            role=User.Role.STUDENT,
            password="StrongPassword!123",
        )
        extra_student = StudentProfile.objects.create(
            user=extra_user, batch=self.batch1, department=self.dept1, registration_number="ALPHA26009"
        )

        due = (timezone.now() + timedelta(days=7)).isoformat()
        proj_res = self.tutor_client.post(
            "/api/tutor/projects/",
            {
                "title": "Inventory API",
                "description": "Build REST API",
                "instructions": "Submit GitHub repo URL",
                "due_date": due,
            },
            format="json",
        )
        self.assertEqual(proj_res.status_code, status.HTTP_201_CREATED)
        proj_id = proj_res.data["id"]

        # Editing project must not create notifications
        self.tutor_client.patch(f"/api/tutor/projects/{proj_id}/", {"description": "Updated desc"}, format="json")
        self.assertEqual(Notification.objects.filter(notification_type=Notification.Type.PROJECT_ASSIGNED).count(), 0)

        # Individual assignment notifies only student1
        assign_ind = self.tutor_client.post(
            f"/api/tutor/projects/{proj_id}/assign-student/",
            {"student_id": str(self.student1.id)},
            format="json",
        )
        self.assertEqual(assign_ind.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            Notification.objects.filter(recipient=self.student1_user, notification_type=Notification.Type.PROJECT_ASSIGNED).count(),
            1,
        )
        self.assertEqual(
            Notification.objects.filter(recipient=extra_user, notification_type=Notification.Type.PROJECT_ASSIGNED).count(),
            0,
        )

        # Batch assignment notifies extra_student without duplicating student1
        assign_batch = self.tutor_client.post(
            f"/api/tutor/projects/{proj_id}/assign-batch/",
            {"batch_id": str(self.batch1.id)},
            format="json",
        )
        self.assertEqual(assign_batch.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            Notification.objects.filter(recipient=self.student1_user, notification_type=Notification.Type.PROJECT_ASSIGNED).count(),
            1,
        )
        self.assertEqual(
            Notification.objects.filter(recipient=extra_user, notification_type=Notification.Type.PROJECT_ASSIGNED).count(),
            1,
        )
        notif = Notification.objects.get(recipient=extra_user, notification_type=Notification.Type.PROJECT_ASSIGNED)
        self.assertEqual(notif.metadata.get("route"), "/student/projects")

    def test_attendance_laptop_tracking_and_export(self):
        extra_user = User.objects.create_user(
            email="stu_att_lap@csl.local",
            full_name="Laptop Test Student",
            role=User.Role.STUDENT,
            password="StrongPassword!123",
        )
        extra_student = StudentProfile.objects.create(
            user=extra_user, batch=self.batch1, department=self.dept1, registration_number="ALPHA26010"
        )

        self.batch1.planned_start_date = datetime(2026, 6, 1).date()
        self.batch1.actual_start_date = datetime(2026, 6, 1).date()
        self.batch1.end_date = datetime(2026, 6, 30).date()
        self.batch1.save()

        # Monday 2026-06-08 09:30 IST (Morning session open)
        morning_ist = datetime(2026, 6, 8, 9, 30, tzinfo=ZoneInfo("Asia/Kolkata"))
        with patch("django.utils.timezone.now", return_value=morning_ist):
            sub_res = self.tutor_client.post(
                f"/api/tutor/attendance/batches/{self.batch1.id}/submit/",
                {
                    "date": "2026-06-08",
                    "session_type": "MORNING",
                    "confirmed": True,
                    "records": [
                        {"student_id": str(self.student1.id), "is_present": True, "brought_laptop": False},
                        {"student_id": str(extra_student.id), "is_present": False, "brought_laptop": False},
                    ],
                },
                format="json",
            )
            self.assertEqual(sub_res.status_code, status.HTTP_201_CREATED)
            self.assertEqual(sub_res.data["without_laptop_count"], 1)

            session = AttendanceSession.objects.get(batch=self.batch1, date="2026-06-08", session_type="MORNING")
            self.assertEqual(session.without_laptop_count, 1)
            abs_rec = StudentAttendance.objects.get(session=session, student=extra_student)
            self.assertIsNone(abs_rec.brought_laptop)

            # Student1 attendance percentage remains 100.0%
            stu_att = self.student_client.get("/api/student/attendance/")
            self.assertEqual(stu_att.status_code, status.HTTP_200_OK)
            self.assertEqual(stu_att.data["attendance_percentage"], 100.0)
            self.assertEqual(stu_att.data["without_laptop_sessions"], 1)

        # Excel export includes Laptop Status and summary row
        exp = self.cadmin_client.get(
            f"/api/college-admin/attendance/export/?batch_id={self.batch1.id}&start_date=2026-06-08&end_date=2026-06-08"
        )
        self.assertEqual(exp.status_code, status.HTTP_200_OK)
        wb = openpyxl.load_workbook(io.BytesIO(exp.content))
        ws = wb.active
        rows = {
            ws.cell(row=r, column=1).value: [ws.cell(row=r, column=c).value for c in range(1, 10)]
            for r in range(2, ws.max_row + 1)
        }
        self.assertEqual(rows["ALPHA26001"][8], "Did Not Bring Laptop")
        self.assertEqual(rows["ALPHA26010"][8], "Not Applicable")
        self.assertIn("Did Not Bring Laptop: 1", rows["Summary"][8])

    def test_one_time_registration_number_update_enforcement(self):
        # Non-superuser cannot update registration number
        for client in (self.cadmin_client, self.tutor_client, self.student_client):
            res = client.post(
                f"/api/admin/students/{self.student1.id}/update-registration-number/",
                {"registration_number": "ALPHA26999"},
                format="json",
            )
            self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

        # Normal PATCH cannot change registration number
        patch_res = self.super_client.patch(
            f"/api/admin/students/{self.student1.id}/",
            {"registration_number": "ALPHA26999"},
            format="json",
        )
        self.assertEqual(patch_res.status_code, status.HTTP_400_BAD_REQUEST)

        # Duplicate reg no fails without consuming one-time allowance
        dup_res = self.super_client.post(
            f"/api/admin/students/{self.student1.id}/update-registration-number/",
            {"registration_number": "BETA26001"},
            format="json",
        )
        self.assertEqual(dup_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.student1.refresh_from_db()
        self.assertFalse(self.student1.registration_number_updated)

        # First valid update succeeds with normalization & audit trail
        ok_res = self.super_client.post(
            f"/api/admin/students/{self.student1.id}/update-registration-number/",
            {"registration_number": "  alpha26888  ", "reason": "Onboarding typo"},
            format="json",
        )
        self.assertEqual(ok_res.status_code, status.HTTP_200_OK)
        self.assertEqual(ok_res.data["registration_number"], "ALPHA26888")
        self.assertEqual(ok_res.data["original_registration_number"], "ALPHA26001")
        self.assertTrue(ok_res.data["registration_number_updated"])

        # Admin override succeeds for subsequent correction
        second_res = self.super_client.post(
            f"/api/admin/students/{self.student1.id}/update-registration-number/",
            {"registration_number": "ALPHA26777", "reason": "Admin correction"},
            format="json",
        )
        self.assertEqual(second_res.status_code, status.HTTP_200_OK)

    def test_timeline_based_and_manual_closing_batch_modes(self):
        # 1. Timeline-Based batch calculates end_date = start + duration - 1 and stays INACTIVE
        tb_res = self.super_client.post(
            "/api/organisations/batches/wizard/",
            {
                "college_id": str(self.college1.id),
                "department_ids": [str(self.dept1.id)],
                "name": "Timeline Cohort",
                "timeline_mode": "TIMELINE_BASED",
                "planned_start_date": "2026-01-10",
                "duration_days": 45,
            },
            format="json",
        )
        self.assertEqual(tb_res.status_code, status.HTTP_201_CREATED)
        tb_batch = tb_res.data["batch"]
        self.assertEqual(tb_batch["timeline_mode"], "TIMELINE_BASED")
        self.assertEqual(tb_batch["lifecycle_status"], "INACTIVE")
        self.assertFalse(tb_batch["is_active"])
        self.assertEqual(tb_batch["end_date"], "2026-02-23")

        # 2. Manual Closing batch has no duration or end_date and stays INACTIVE
        mc_res = self.super_client.post(
            "/api/organisations/batches/wizard/",
            {
                "college_id": str(self.college1.id),
                "department_ids": [str(self.dept1.id)],
                "name": "Manual Cohort",
                "timeline_mode": "MANUAL_CLOSING",
            },
            format="json",
        )
        self.assertEqual(mc_res.status_code, status.HTTP_201_CREATED)
        mc_batch_data = mc_res.data["batch"]
        self.assertEqual(mc_batch_data["timeline_mode"], "MANUAL_CLOSING")
        self.assertEqual(mc_batch_data["lifecycle_status"], "INACTIVE")
        self.assertIsNone(mc_batch_data["duration_days"])
        self.assertIsNone(mc_batch_data["end_date"])

        # Import 1 problem into manual-closing batch while INACTIVE (does not activate it)
        mc_batch = Batch.objects.get(id=mc_batch_data["id"])
        TutorBatchAssignment.objects.create(
            tutor=self.tutor1, batch=mc_batch, is_active=True, assigned_by=self.superuser
        )
        csv_bytes = b"Platform,Problem Link\nLEETCODE,https://leetcode.com/problems/two-sum/\n"
        parse_res = self.tutor_client.post(
            f"/api/tutor/coding/batches/{mc_batch.id}/pool/parse/",
            {"file": SimpleUploadedFile("mc.csv", csv_bytes, content_type="text/csv")},
            format="multipart",
        )
        self.assertEqual(parse_res.status_code, status.HTTP_201_CREATED)
        conf_res = self.tutor_client.post(
            f"/api/tutor/coding/batches/{mc_batch.id}/pool/confirm/",
            {"job_id": parse_res.data["job_id"]},
            format="json",
        )
        self.assertEqual(conf_res.status_code, status.HTTP_200_OK)
        mc_batch.refresh_from_db()
        self.assertEqual(mc_batch.lifecycle_status, Batch.LifecycleStatus.INACTIVE)

        # Activate manual-closing batch -> ACTIVE, still no end_date
        act_res = self.super_client.post(
            f"/api/organisations/batches/{mc_batch.id}/activate/",
            {"actual_start_date": "2026-01-10"},
            format="json",
        )
        self.assertEqual(act_res.status_code, status.HTTP_200_OK)
        self.assertEqual(act_res.data["batch"]["lifecycle_status"], "ACTIVE")
        self.assertIsNone(act_res.data["batch"]["end_date"])

        # complete-expired must NOT close a manual-closing batch
        exp_res = self.super_client.post("/api/organisations/batches/complete-expired/", {}, format="json")
        self.assertEqual(exp_res.status_code, status.HTTP_200_OK)
        mc_batch.refresh_from_db()
        self.assertEqual(mc_batch.lifecycle_status, Batch.LifecycleStatus.ACTIVE)

        # Explicit close requires confirmed=true and transitions to COMPLETED
        bad_close = self.super_client.post(f"/api/organisations/batches/{mc_batch.id}/close/", {}, format="json")
        self.assertEqual(bad_close.status_code, status.HTTP_400_BAD_REQUEST)
        ok_close = self.super_client.post(
            f"/api/organisations/batches/{mc_batch.id}/close/",
            {"confirmed": True},
            format="json",
        )
        self.assertEqual(ok_close.status_code, status.HTTP_200_OK)
        self.assertEqual(ok_close.data["lifecycle_status"], "COMPLETED")
        self.assertFalse(ok_close.data["is_active"])
        self.assertIsNotNone(ok_close.data["completed_at"])
