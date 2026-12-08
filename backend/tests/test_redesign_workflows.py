import io
from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch
from zoneinfo import ZoneInfo

import openpyxl
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework import status
from rest_framework.test import APITestCase

from apps.accounts.models import Notification
from apps.assessments.models import Assessment, AssessmentResult, AssessmentResultHistory
from apps.attendance.models import AttendanceSession, StudentAttendance
from apps.coding.models import BatchProblem, CodingSubmission, StudentProblemAssignment
from apps.organisations.models import Batch
from apps.students.models import StudentProfile
from tests.base import BasePlatformTestMixin


class RedesignWorkflowsTest(BasePlatformTestMixin, APITestCase):
    def setUp(self):
        self.create_org_tree()
        self.super_client = self.auth_client("super@csl.local")
        self.tutor_client = self.auth_client("tutor1@csl.local")
        self.tutor2_client = self.auth_client("tutor2@csl.local")
        self.cadmin_client = self.auth_client("cadmin1@csl.local")
        self.student_client = self.auth_client("ALPHA26001")
        self.student2_client = self.auth_client("BETA26001")

    def test_batch_wizard_problem_pool_activation_and_completion(self):
        # 1. Invalid timeline rejected
        bad = self.super_client.post(
            "/api/organisations/batches/wizard/",
            {
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "name": "Wizard Cohort",
                "timezone": "Asia/Kolkata",
                "planned_start_date": "2026-06-10",
                "end_date": "2026-06-05",
                "tutor_ids": [str(self.tutor1.id)],
            },
            format="json",
        )
        self.assertEqual(bad.status_code, status.HTTP_400_BAD_REQUEST)

        # 2. Valid 2-working-day wizard creates INACTIVE batch & notifies tutor
        # 2026-06-08 (Mon) to 2026-06-09 (Tue) -> 2 working days -> 6 LC + 6 HR required
        res = self.super_client.post(
            "/api/organisations/batches/wizard/",
            {
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "name": "Wizard Cohort 2026",
                "timezone": "Asia/Kolkata",
                "planned_start_date": "2026-06-08",
                "end_date": "2026-06-09",
                "tutor_ids": [str(self.tutor1.id)],
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        batch_id = res.data["batch"]["id"]
        self.assertEqual(res.data["batch"]["lifecycle_status"], Batch.LifecycleStatus.INACTIVE)
        self.assertEqual(res.data["requirements"]["working_days"], 2)
        self.assertEqual(res.data["requirements"]["required_leetcode"], 6)
        self.assertEqual(res.data["requirements"]["required_hackerrank"], 6)
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.tutor1,
                notification_type="PROBLEM_IMPORT_REQUIRED",
                batch_id=batch_id,
            ).exists()
        )

        # Enroll a fresh student in this inactive batch (StudentProfile.batch is immutable after creation)
        from apps.accounts.models import User

        wiz_batch = Batch.objects.get(id=batch_id)
        wiz_stu_user = User.objects.create_user(
            email=None, full_name="Wizard Student", role=User.Role.STUDENT, password="StrongPassword!123"
        )
        wiz_student = StudentProfile.objects.create(
            user=wiz_stu_user, batch=wiz_batch, registration_number="WIZ26001"
        )
        wiz_stu_client = self.auth_client("WIZ26001")

        # 3. Student coding submission blocked while batch is INACTIVE
        blocked_sub = wiz_stu_client.post(
            "/api/student/coding/submit/",
            {
                "date": "2026-06-08",
                "platform": "LEETCODE",
                "slot_number": 1,
                "submission_url": "https://leetcode.com/problems/two-sum/",
            },
            format="json",
        )
        self.assertIn(
            blocked_sub.status_code,
            (status.HTTP_400_BAD_REQUEST, status.HTTP_403_FORBIDDEN, status.HTTP_409_CONFLICT),
        )

        # 4. Activation blocked before problem pool is complete
        act_blocked = self.super_client.post(
            f"/api/organisations/batches/{batch_id}/activate/",
            {"actual_start_date": "2026-06-08"},
            format="json",
        )
        self.assertIn(act_blocked.status_code, (status.HTTP_400_BAD_REQUEST, status.HTTP_409_CONFLICT))

        # 5. Tutor imports 6 LeetCode + 6 HackerRank + 1 invalid + 1 duplicate via CSV
        csv_lines = ["Platform,Problem Link"]
        for i in range(1, 7):
            csv_lines.append(f"LEETCODE,https://leetcode.com/problems/lc-prob-{i}/")
            csv_lines.append(f"HACKERRANK,https://www.hackerrank.com/challenges/hr-prob-{i}/problem")
        csv_lines.append("LEETCODE,https://leetcode.com/problems/lc-prob-1/")  # duplicate
        csv_lines.append("CODEFORCES,https://codeforces.com/problemset/problem/1/A")  # invalid
        csv_bytes = "\n".join(csv_lines).encode("utf-8")

        parse_res = self.tutor_client.post(
            f"/api/tutor/coding/batches/{batch_id}/pool/parse/",
            {"file": SimpleUploadedFile("pool.csv", csv_bytes, content_type="text/csv")},
            format="multipart",
        )
        self.assertEqual(parse_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(parse_res.data["summary"]["valid_rows"], 12)
        self.assertEqual(parse_res.data["summary"]["duplicate_rows"], 1)
        self.assertEqual(parse_res.data["summary"]["invalid_rows"], 1)

        confirm_res = self.tutor_client.post(
            f"/api/tutor/coding/batches/{batch_id}/pool/confirm/",
            {"job_id": parse_res.data["job_id"]},
            format="json",
        )
        self.assertEqual(confirm_res.status_code, status.HTTP_200_OK)
        self.assertEqual(BatchProblem.objects.filter(batch_id=batch_id).count(), 12)
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.superuser,
                notification_type="BATCH_READY_FOR_ACTIVATION",
                batch_id=batch_id,
            ).exists()
        )

        # 6. Activate batch -> generates 12 deterministic StudentProblemAssignment rows
        act_ok = self.super_client.post(
            f"/api/organisations/batches/{batch_id}/activate/",
            {"actual_start_date": "2026-06-08"},
            format="json",
        )
        self.assertEqual(act_ok.status_code, status.HTTP_200_OK)
        wiz_batch.refresh_from_db()
        self.assertEqual(wiz_batch.lifecycle_status, Batch.LifecycleStatus.ACTIVE)
        self.assertEqual(
            StudentProblemAssignment.objects.filter(batch=wiz_batch, student=wiz_student).count(),
            12,
        )

        # 7. Automatic completion via management command after end_date
        wiz_batch.end_date = date(2020, 1, 2)
        wiz_batch.actual_start_date = date(2020, 1, 1)
        wiz_batch.save(update_fields=["actual_start_date", "end_date"])
        call_command("complete_expired_batches")
        wiz_batch.refresh_from_db()
        self.assertEqual(wiz_batch.lifecycle_status, Batch.LifecycleStatus.COMPLETED)
        self.assertFalse(wiz_batch.is_active)

    def test_two_session_attendance_locking_export_and_percentage(self):
        # Configure batch1 timeline to include 2026-06-08 (Monday)
        self.batch1.actual_start_date = date(2026, 6, 1)
        self.batch1.end_date = date(2026, 6, 30)
        self.batch1.save(update_fields=["actual_start_date", "end_date"])

        # Add second student to batch1
        s2_user = self.create_student_user_in_batch1()

        ist = ZoneInfo("Asia/Kolkata")
        # At 08:00 IST on 2026-06-08 -> Morning NOT open yet
        with patch("django.utils.timezone.now", return_value=datetime(2026, 6, 8, 8, 0, tzinfo=ist)):
            av_early = self.tutor_client.get(
                f"/api/tutor/attendance/batches/{self.batch1.id}/availability/?date=2026-06-08"
            )
            self.assertEqual(av_early.status_code, status.HTTP_200_OK)
            self.assertFalse(av_early.data["morning"]["can_submit"])
            self.assertFalse(av_early.data["afternoon"]["can_submit"])

        # At 09:00 IST on 2026-06-08 -> Morning open, Afternoon closed
        with patch("django.utils.timezone.now", return_value=datetime(2026, 6, 8, 9, 0, tzinfo=ist)):
            av_morning = self.tutor_client.get(
                f"/api/tutor/attendance/batches/{self.batch1.id}/availability/?date=2026-06-08"
            )
            self.assertTrue(av_morning.data["morning"]["can_submit"])
            self.assertFalse(av_morning.data["afternoon"]["can_submit"])

            # Unconfirmed submission fails
            unconfirmed = self.tutor_client.post(
                f"/api/tutor/attendance/batches/{self.batch1.id}/submit/",
                {
                    "date": "2026-06-08",
                    "session_type": "MORNING",
                    "confirmed": False,
                    "records": [
                        {"student_id": str(self.student1.id), "is_present": True},
                        {"student_id": str(s2_user.id), "is_present": False},
                    ],
                },
                format="json",
            )
            self.assertEqual(unconfirmed.status_code, status.HTTP_400_BAD_REQUEST)

            # Confirmed submission succeeds and locks session
            ok_morning = self.tutor_client.post(
                f"/api/tutor/attendance/batches/{self.batch1.id}/submit/",
                {
                    "date": "2026-06-08",
                    "session_type": "MORNING",
                    "confirmed": True,
                    "records": [
                        {"student_id": str(self.student1.id), "is_present": True},
                        {"student_id": str(s2_user.id), "is_present": False},
                    ],
                },
                format="json",
            )
            self.assertEqual(ok_morning.status_code, status.HTTP_201_CREATED)

            # Second tutor cannot resubmit locked Morning session
            dup_morning = self.tutor2_client.post(
                f"/api/tutor/attendance/batches/{self.batch1.id}/submit/",
                {
                    "date": "2026-06-08",
                    "session_type": "MORNING",
                    "confirmed": True,
                    "records": [
                        {"student_id": str(self.student1.id), "is_present": True},
                        {"student_id": str(s2_user.id), "is_present": True},
                    ],
                },
                format="json",
            )
            self.assertIn(dup_morning.status_code, (status.HTTP_400_BAD_REQUEST, status.HTTP_409_CONFLICT))

        # Student1 attended 1 / 1 recorded session -> 100% (Afternoon unrecorded != absent!)
        stu_att = self.student_client.get("/api/student/attendance/")
        self.assertEqual(stu_att.status_code, status.HTTP_200_OK)
        self.assertEqual(stu_att.data["total_recorded_sessions"], 1)
        self.assertEqual(stu_att.data["attended_sessions"], 1)
        self.assertEqual(stu_att.data["attendance_percentage"], 100.0)

        # Excel export has exact 8 columns and Unrecorded for Afternoon
        exp = self.cadmin_client.get(
            f"/api/college-admin/attendance/export/?batch_id={self.batch1.id}&start_date=2026-06-08&end_date=2026-06-08"
        )
        self.assertEqual(exp.status_code, status.HTTP_200_OK)
        wb = openpyxl.load_workbook(io.BytesIO(exp.content))
        ws = wb.active
        headers = [ws.cell(row=1, column=c).value for c in range(1, 9)]
        self.assertEqual(
            headers,
            ["Reg No", "Name", "College", "Department", "Batch", "Morning", "Afternoon", "Attendance/2"],
        )
        rows = {ws.cell(row=r, column=1).value: [ws.cell(row=r, column=c).value for c in range(1, 9)] for r in range(2, ws.max_row + 1)}
        self.assertEqual(rows["ALPHA26001"][5], "Present")
        self.assertEqual(rows["ALPHA26001"][6], "Not Recorded")
        self.assertEqual(rows["ALPHA26001"][7], "1/2")

    def create_student_user_in_batch1(self):
        from apps.accounts.models import User

        u = User.objects.create_user(
            email="stu_extra@csl.local", full_name="Extra Student", role=User.Role.STUDENT, password="StrongPassword!123"
        )
        return StudentProfile.objects.create(user=u, batch=self.batch1, registration_number="ALPHA26002")

    def test_assessments_import_edit_history_and_rbac(self):
        # 1. Tutor creates assessment
        create_res = self.tutor_client.post(
            "/api/tutor/assessments/",
            {
                "batch": str(self.batch1.id),
                "title": "Python Mid-Term",
                "assessment_date": "2026-06-10",
                "maximum_marks": "100",
            },
            format="json",
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        assess_id = create_res.data["id"]

        # 2. Import marks CSV: 1 valid (ALPHA26001), 1 wrong batch (BETA26001), 1 exceeds max marks
        csv_bytes = (
            "Registration Number,Marks Obtained\n"
            "ALPHA26001,85\n"
            "BETA26001,90\n"
            "ALPHA26001,120\n"
        ).encode("utf-8")
        parse_res = self.tutor_client.post(
            f"/api/tutor/assessments/{assess_id}/import-parse/",
            {"file": SimpleUploadedFile("marks.csv", csv_bytes, content_type="text/csv")},
            format="multipart",
        )
        self.assertEqual(parse_res.status_code, status.HTTP_200_OK)
        self.assertEqual(parse_res.data["summary"]["valid_rows"], 1)
        self.assertEqual(parse_res.data["summary"]["invalid_rows"], 1)
        self.assertEqual(parse_res.data["summary"]["duplicate_rows"], 1)

        confirm_res = self.tutor_client.post(
            f"/api/tutor/assessments/{assess_id}/import-confirm/",
            {"rows": parse_res.data["rows"]},
            format="json",
        )
        self.assertEqual(confirm_res.status_code, status.HTTP_200_OK)
        self.assertEqual(AssessmentResult.objects.filter(assessment_id=assess_id).count(), 1)

        # 3. Tutor edits score -> creates immutable AssessmentResultHistory
        edit_res = self.tutor_client.post(
            f"/api/tutor/assessments/{assess_id}/results/",
            {"student_id": str(self.student1.id), "marks_obtained": "92", "reason": "Re-evaluation"},
            format="json",
        )
        self.assertEqual(edit_res.status_code, status.HTTP_200_OK)
        self.assertEqual(AssessmentResultHistory.objects.filter(result__assessment_id=assess_id).count(), 2)

        # 4. College Admin can read college1 assessments, Student1 sees only own result, Student2 sees 0
        ca_list = self.cadmin_client.get("/api/college-admin/assessments/")
        self.assertEqual(ca_list.status_code, status.HTTP_200_OK)
        self.assertEqual(len(ca_list.data), 1)

        s1_res = self.student_client.get("/api/student/assessments/")
        self.assertEqual(s1_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(s1_res.data), 1)
        self.assertEqual(s1_res.data[0]["marks_obtained"], 92.0)

        s2_res = self.student2_client.get("/api/student/assessments/")
        self.assertEqual(s2_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(s2_res.data), 0)

    def test_duration_days_timeline_tutor_creation_and_tutor_dashboard_action_needed(self):
        # 1. Create a new tutor via /api/admin/tutors/ and verify DB persistence & login
        new_tutor_res = self.super_client.post(
            "/api/admin/tutors/",
            {
                "full_name": "Wizard Created Tutor",
                "email": "wizard.tutor@csl.local",
                "password": "StrongPassword!123",
                "confirm_password": "StrongPassword!123",
                "is_active": True,
            },
            format="json",
        )
        self.assertEqual(new_tutor_res.status_code, status.HTTP_201_CREATED)
        new_tutor_id = new_tutor_res.data["id"]
        new_tutor_client = self.auth_client("wizard.tutor@csl.local")

        # 2. Create batch with planned_start_date=2026-01-10 and duration_days=45 -> end_date=2026-02-23
        wiz_res = self.super_client.post(
            "/api/organisations/batches/wizard/",
            {
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "name": "Duration 45 Batch",
                "timezone": "Asia/Kolkata",
                "planned_start_date": "2026-01-10",
                "duration_days": 45,
                "tutor_ids": [new_tutor_id],
            },
            format="json",
        )
        self.assertEqual(wiz_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(wiz_res.data["batch"]["duration_days"], 45)
        self.assertEqual(wiz_res.data["batch"]["end_date"], "2026-02-23")
        self.assertEqual(wiz_res.data["batch"]["lifecycle_status"], Batch.LifecycleStatus.INACTIVE)

        # 3. INACTIVE batch MUST appear on the new tutor's dashboard along with Action Needed (PROBLEM_POOL)
        td_res = new_tutor_client.get("/api/tutor/dashboard/")
        self.assertEqual(td_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(td_res.data["assigned_batches"]), 1)
        self.assertEqual(td_res.data["assigned_batches"][0]["name"], "Duration 45 Batch")
        self.assertEqual(td_res.data["assigned_batches"][0]["lifecycle_status"], "INACTIVE")
        categories = {item["category"] for item in td_res.data["action_needed"]}
        self.assertIn("PROBLEM_POOL", categories)
