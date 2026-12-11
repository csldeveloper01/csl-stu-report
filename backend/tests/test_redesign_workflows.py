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
from apps.organisations.models import Batch, BatchDepartment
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

        # Excel export has exact 9 columns (including Laptop Status) and Unrecorded for Afternoon
        exp = self.cadmin_client.get(
            f"/api/college-admin/attendance/export/?batch_id={self.batch1.id}&start_date=2026-06-08&end_date=2026-06-08"
        )
        self.assertEqual(exp.status_code, status.HTTP_200_OK)
        wb = openpyxl.load_workbook(io.BytesIO(exp.content))
        ws = wb.active
        headers = [ws.cell(row=1, column=c).value for c in range(1, 10)]
        self.assertEqual(
            headers,
            ["Reg No", "Name", "College", "Department", "Batch", "Morning", "Afternoon", "Attendance/2", "Laptop Status"],
        )
        rows = {ws.cell(row=r, column=1).value: [ws.cell(row=r, column=c).value for c in range(1, 10)] for r in range(2, ws.max_row + 1)}
        self.assertEqual(rows["ALPHA26001"][5], "Present")
        self.assertEqual(rows["ALPHA26001"][6], "Not Recorded")
        self.assertEqual(rows["ALPHA26001"][7], "1/2")
        self.assertEqual(rows["ALPHA26001"][8], "Not Recorded")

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

    def test_student_import_into_inactive_draft_active_and_ineligible_batches(self):
        # 1. Create an INACTIVE batch via wizard (2 working days: 2026-06-08..2026-06-09)
        wiz = self.super_client.post(
            "/api/organisations/batches/wizard/",
            {
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "name": "Import Prep Batch",
                "timezone": "Asia/Kolkata",
                "planned_start_date": "2026-06-08",
                "duration_days": 2,
                "tutor_ids": [str(self.tutor1.id)],
            },
            format="json",
        )
        self.assertEqual(wiz.status_code, status.HTTP_201_CREATED)
        inactive_batch = Batch.objects.get(id=wiz.data["batch"]["id"])

        # 2. Import students into INACTIVE batch (parse -> validate -> confirm)
        csv_data = (
            "Full Name,Registration Number\n"
            "Prep Student One,PREP26001\n"
            "Prep Student Two,PREP26002\n"
            "Prep Student Two,PREP26002\n"
        ).encode("utf-8")
        parse_res = self.super_client.post(
            "/api/admin/imports/parse/",
            {"file": SimpleUploadedFile("prep.csv", csv_data, content_type="text/csv")},
            format="multipart",
        )
        self.assertEqual(parse_res.status_code, status.HTTP_201_CREATED)
        job_id = parse_res.data["job"]["id"]

        val_res = self.super_client.post(
            f"/api/admin/imports/{job_id}/validate/",
            {
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "batch_id": str(inactive_batch.id),
                "column_mapping": {"full_name": "Full Name", "registration_number": "Registration Number"},
            },
            format="json",
        )
        self.assertEqual(val_res.status_code, status.HTTP_200_OK)
        self.assertEqual(val_res.data["job"]["valid_rows"], 2)

        conf_res = self.super_client.post(f"/api/admin/imports/{job_id}/confirm/", format="json")
        self.assertEqual(conf_res.status_code, status.HTTP_200_OK)
        self.assertEqual(conf_res.data["job"]["created_count"], 2)
        self.assertEqual(conf_res.data["job"]["skipped_count"], 1)  # duplicate prevented

        # Batch must remain INACTIVE and have 0 problem assignments before activation
        inactive_batch.refresh_from_db()
        self.assertEqual(inactive_batch.lifecycle_status, Batch.LifecycleStatus.INACTIVE)
        self.assertFalse(inactive_batch.is_active)
        self.assertEqual(StudentProfile.objects.filter(batch=inactive_batch).count(), 2)
        self.assertEqual(StudentProblemAssignment.objects.filter(batch=inactive_batch).count(), 0)

        # 3. Tutor imports problem pool & Superuser activates batch -> generates assignments for imported students
        pool_lines = ["Platform,Problem Link"]
        for i in range(1, 7):
            pool_lines.append(f"LEETCODE,https://leetcode.com/problems/prep-lc-{i}/")
            pool_lines.append(f"HACKERRANK,https://www.hackerrank.com/challenges/prep-hr-{i}/problem")
        p_parse = self.tutor_client.post(
            f"/api/tutor/coding/batches/{inactive_batch.id}/pool/parse/",
            {"file": SimpleUploadedFile("pool.csv", "\n".join(pool_lines).encode("utf-8"), content_type="text/csv")},
            format="multipart",
        )
        self.tutor_client.post(
            f"/api/tutor/coding/batches/{inactive_batch.id}/pool/confirm/",
            {"job_id": p_parse.data["job_id"]},
            format="json",
        )
        act_res = self.super_client.post(
            f"/api/organisations/batches/{inactive_batch.id}/activate/",
            {"actual_start_date": "2026-06-08"},
            format="json",
        )
        self.assertEqual(act_res.status_code, status.HTTP_200_OK)
        self.assertEqual(StudentProblemAssignment.objects.filter(batch=inactive_batch).count(), 24)  # 2 students * 12

        # 4. Import an additional student into the now-ACTIVE batch -> auto-generates 12 assignments without duplicating existing
        csv_active = "Full Name,Registration Number\nLate Active Student,PREP26003\n".encode("utf-8")
        p2 = self.super_client.post(
            "/api/admin/imports/parse/",
            {"file": SimpleUploadedFile("late.csv", csv_active, content_type="text/csv")},
            format="multipart",
        )
        j2 = p2.data["job"]["id"]
        v2 = self.super_client.post(
            f"/api/admin/imports/{j2}/validate/",
            {
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "batch_id": str(inactive_batch.id),
                "column_mapping": {"full_name": "Full Name", "registration_number": "Registration Number"},
            },
            format="json",
        )
        self.assertEqual(v2.status_code, status.HTTP_200_OK)
        c2 = self.super_client.post(f"/api/admin/imports/{j2}/confirm/", format="json")
        self.assertEqual(c2.status_code, status.HTTP_200_OK)
        self.assertEqual(StudentProblemAssignment.objects.filter(batch=inactive_batch).count(), 36)  # 3 students * 12

        # 5. DRAFT batch is eligible; COMPLETED, CANCELLED, wrong department, and wrong college are rejected
        draft_batch = Batch.objects.create(
            college=self.college1, name="Draft Cohort", lifecycle_status=Batch.LifecycleStatus.DRAFT, is_active=False
        )
        BatchDepartment.objects.create(batch=draft_batch, department=self.dept1)
        completed_batch = Batch.objects.create(
            college=self.college1, name="Done Cohort", lifecycle_status=Batch.LifecycleStatus.COMPLETED, is_active=False
        )
        BatchDepartment.objects.create(batch=completed_batch, department=self.dept1)
        cancelled_batch = Batch.objects.create(
            college=self.college1, name="Cancelled Cohort", lifecycle_status=Batch.LifecycleStatus.CANCELLED, is_active=False
        )
        BatchDepartment.objects.create(batch=cancelled_batch, department=self.dept1)

        p3 = self.super_client.post(
            "/api/admin/imports/parse/",
            {"file": SimpleUploadedFile("draft.csv", b"Full Name,Registration Number\nDraft Stu,DRF26001\n", content_type="text/csv")},
            format="multipart",
        )
        j3 = p3.data["job"]["id"]

        for ineligible in (completed_batch, cancelled_batch):
            bad_status = self.super_client.post(
                f"/api/admin/imports/{j3}/validate/",
                {
                    "college_id": str(self.college1.id),
                    "department_id": str(self.dept1.id),
                    "batch_id": str(ineligible.id),
                    "column_mapping": {"full_name": "Full Name", "registration_number": "Registration Number"},
                },
                format="json",
            )
            self.assertEqual(bad_status.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertEqual(bad_status.data["error"]["code"], "ineligible_batch_status")

        wrong_dept = self.super_client.post(
            f"/api/admin/imports/{j3}/validate/",
            {
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "batch_id": str(self.batch2.id),  # belongs to dept2 / college2
                "column_mapping": {"full_name": "Full Name", "registration_number": "Registration Number"},
            },
            format="json",
        )
        self.assertEqual(wrong_dept.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(wrong_dept.data["error"]["code"], "batch_department_mismatch")

        ok_draft = self.super_client.post(
            f"/api/admin/imports/{j3}/validate/",
            {
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "batch_id": str(draft_batch.id),
                "column_mapping": {"full_name": "Full Name", "registration_number": "Registration Number"},
            },
            format="json",
        )
        self.assertEqual(ok_draft.status_code, status.HTTP_200_OK)
        ok_draft_conf = self.super_client.post(f"/api/admin/imports/{j3}/confirm/", format="json")
        self.assertEqual(ok_draft_conf.status_code, status.HTTP_200_OK)
        draft_batch.refresh_from_db()
        self.assertEqual(draft_batch.lifecycle_status, Batch.LifecycleStatus.DRAFT)
        self.assertEqual(StudentProfile.objects.filter(batch=draft_batch).count(), 1)

    def test_batch_duration_first_edit_locking_safe_delete_and_superadmin_pool_import(self):
        from apps.audit.models import AuditLog

        # 1. Create batch with duration_days=45 and NO planned_start_date
        wiz = self.super_client.post(
            "/api/organisations/batches/wizard/",
            {
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "name": "Python Cohort 2027",
                "timezone": "Asia/Kolkata",
                "duration_days": 45,
            },
            format="json",
        )
        self.assertEqual(wiz.status_code, status.HTTP_201_CREATED)
        batch_id = wiz.data["batch"]["id"]
        self.assertEqual(wiz.data["batch"]["lifecycle_status"], Batch.LifecycleStatus.INACTIVE)
        self.assertEqual(wiz.data["batch"]["duration_days"], 45)
        self.assertIsNone(wiz.data["batch"]["planned_start_date"])
        self.assertIsNone(wiz.data["batch"]["end_date"])

        # 2. Configure planned_start_date via PATCH -> end_date auto-calculates (2026-01-10 + 45d = 2026-02-23)
        patch1 = self.super_client.patch(
            f"/api/organisations/batches/{batch_id}/",
            {"planned_start_date": "2026-01-10"},
            format="json",
        )
        self.assertEqual(patch1.status_code, status.HTTP_200_OK)
        self.assertEqual(patch1.data["planned_start_date"], "2026-01-10")
        self.assertEqual(patch1.data["end_date"], "2026-02-23")

        # 3. Edit duration & opening date before activation -> recalculates end_date (2026-06-08 + 2d = 2026-06-09)
        patch2 = self.super_client.patch(
            f"/api/organisations/batches/{batch_id}/",
            {"planned_start_date": "2026-06-08", "duration_days": 2, "name": "Python Cohort 2027 Updated"},
            format="json",
        )
        self.assertEqual(patch2.status_code, status.HTTP_200_OK)
        self.assertEqual(patch2.data["end_date"], "2026-06-09")
        self.assertEqual(patch2.data["name"], "Python Cohort 2027 Updated")

        # 4. Super Admin downloads templates, views pool, and imports problems; unassigned tutor2 is rejected
        csv_tpl = self.super_client.get("/api/tutor/coding/problem-pool/sample-csv/")
        self.assertEqual(csv_tpl.status_code, status.HTTP_200_OK)
        xlsx_tpl = self.super_client.get("/api/tutor/coding/problem-pool/sample-xlsx/")
        self.assertEqual(xlsx_tpl.status_code, status.HTTP_200_OK)

        unassigned_get = self.tutor2_client.get(f"/api/tutor/coding/batches/{batch_id}/pool/")
        self.assertEqual(unassigned_get.status_code, status.HTTP_403_FORBIDDEN)

        pool_lines = ["Platform,Problem Link"]
        for i in range(1, 7):
            pool_lines.append(f"LEETCODE,https://leetcode.com/problems/sa-lc-{i}/")
            pool_lines.append(f"HACKERRANK,https://www.hackerrank.com/challenges/sa-hr-{i}/problem")
        sa_parse = self.super_client.post(
            f"/api/tutor/coding/batches/{batch_id}/pool/parse/",
            {"file": SimpleUploadedFile("sa_pool.csv", "\n".join(pool_lines).encode("utf-8"), content_type="text/csv")},
            format="multipart",
        )
        self.assertEqual(sa_parse.status_code, status.HTTP_201_CREATED)
        sa_confirm = self.super_client.post(
            f"/api/tutor/coding/batches/{batch_id}/pool/confirm/",
            {"job_id": sa_parse.data["job_id"]},
            format="json",
        )
        self.assertEqual(sa_confirm.status_code, status.HTTP_200_OK)
        self.assertTrue(sa_confirm.data["requirements"]["is_ready"])

        # 5. Activate batch -> PATCH edit and problem-pool parse are now locked (409)
        act_res = self.super_client.post(
            f"/api/organisations/batches/{batch_id}/activate/",
            {"actual_start_date": "2026-06-08"},
            format="json",
        )
        self.assertEqual(act_res.status_code, status.HTTP_200_OK)
        locked_patch = self.super_client.patch(
            f"/api/organisations/batches/{batch_id}/",
            {"name": "Illegal Rename"},
            format="json",
        )
        self.assertEqual(locked_patch.status_code, status.HTTP_409_CONFLICT)
        # Bug 3: ACTIVE batches still allow problem pool import/modification; only COMPLETED/CANCELLED are locked
        active_pool = self.super_client.post(
            f"/api/tutor/coding/batches/{batch_id}/pool/parse/",
            {"file": SimpleUploadedFile("late.csv", b"Platform,Problem Link\n", content_type="text/csv")},
            format="multipart",
        )
        self.assertEqual(active_pool.status_code, status.HTTP_201_CREATED)

        # COMPLETED & CANCELLED batches reject PATCH and pool parse
        comp_b = Batch.objects.create(college=self.college1, name="Done B", lifecycle_status=Batch.LifecycleStatus.COMPLETED, is_active=False)
        BatchDepartment.objects.create(batch=comp_b, department=self.dept1)
        canc_b = Batch.objects.create(college=self.college1, name="Canc B", lifecycle_status=Batch.LifecycleStatus.CANCELLED, is_active=False)
        BatchDepartment.objects.create(batch=canc_b, department=self.dept1)
        for b in (comp_b, canc_b):
            r = self.super_client.patch(f"/api/organisations/batches/{b.id}/", {"name": "Nope"}, format="json")
            self.assertEqual(r.status_code, status.HTTP_409_CONFLICT)
            rp = self.super_client.post(
                f"/api/tutor/coding/batches/{b.id}/pool/parse/",
                {"file": SimpleUploadedFile("locked.csv", b"Platform,Problem Link\n", content_type="text/csv")},
                format="multipart",
            )
            self.assertEqual(rp.status_code, status.HTTP_409_CONFLICT)

        # 6. Confirmed dependency-aware deletion & bulk deletion
        empty1 = Batch.objects.create(college=self.college1, name="Empty 1", lifecycle_status=Batch.LifecycleStatus.INACTIVE, is_active=False)
        BatchDepartment.objects.create(batch=empty1, department=self.dept1)
        empty2 = Batch.objects.create(college=self.college1, name="Empty 2", lifecycle_status=Batch.LifecycleStatus.INACTIVE, is_active=False)
        BatchDepartment.objects.create(batch=empty2, department=self.dept1)

        # Missing confirmation is rejected
        unconfirmed = self.super_client.delete(f"/api/organisations/batches/{empty1.id}/")
        self.assertEqual(unconfirmed.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(Batch.objects.filter(id=empty1.id).exists())

        del_single = self.super_client.delete(
            f"/api/organisations/batches/{empty1.id}/",
            {"confirm": True, "confirmation_text": "Empty 1"},
            format="json",
        )
        self.assertEqual(del_single.status_code, status.HTTP_200_OK)
        self.assertFalse(Batch.objects.filter(id=empty1.id).exists())
        self.assertTrue(AuditLog.objects.filter(action="BATCHES_PERMANENTLY_DELETED").exists())

        # Bulk delete removes both empty and active/populated batches atomically
        bulk_res = self.super_client.post(
            "/api/organisations/batches/bulk-delete/",
            {"ids": [str(empty2.id), str(batch_id)], "confirm": True, "confirmation_text": "DELETE"},
            format="json",
        )
        self.assertEqual(bulk_res.status_code, status.HTTP_200_OK)
        self.assertEqual(bulk_res.data["summary"]["batches"], 2)
        self.assertFalse(Batch.objects.filter(id=empty2.id).exists())
        self.assertFalse(Batch.objects.filter(id=batch_id).exists())

    def test_complete_dependency_aware_deletion_and_global_reset(self):
        from apps.accounts.models import User
        from apps.assessments.models import Assessment, AssessmentResult
        from apps.attendance.models import AttendanceSession, StudentAttendance
        from apps.audit.models import AuditLog
        from apps.coding.models import CodingSubmission
        from apps.courses.models import BatchCourseAssignment, Course
        from apps.organisations.models import College, Department

        # Create rich academic dependencies on student1 / batch1 / dept1 / college1
        course = Course.objects.create(title="Cleanup Course", created_by=self.tutor1)
        BatchCourseAssignment.objects.create(batch=self.batch1, course=course, assigned_by=self.tutor1)
        sess = AttendanceSession.objects.create(
            batch=self.batch1,
            date="2026-06-10",
            session_type=AttendanceSession.SessionType.MORNING,
            submitted_by=self.tutor1,
        )
        StudentAttendance.objects.create(session=sess, student=self.student1, is_present=True)
        assess = Assessment.objects.create(batch=self.batch1, title="Test Assessment", assessment_date="2026-06-10", maximum_marks=100, created_by=self.tutor1)
        AssessmentResult.objects.create(assessment=assess, student=self.student1, marks_obtained=85, recorded_by=self.tutor1)
        CodingSubmission.objects.create(
            student=self.student1,
            batch=self.batch1,
            platform=CodingSubmission.Platform.LEETCODE,
            date="2026-06-10",
            slot_number=1,
            problem_title="Two Sum",
            submission_url="https://leetcode.com/problems/two-sum/",
            status=CodingSubmission.Status.PENDING_REVIEW,
        )

        # 1. Non-Superuser cannot access deletion or reset endpoints
        for client in (self.tutor_client, self.student_client, self.cadmin_client):
            self.assertEqual(
                client.post("/api/organisations/colleges/delete-preview/", {"ids": [str(self.college1.id)]}, format="json").status_code,
                status.HTTP_403_FORBIDDEN,
            )
            self.assertEqual(
                client.post("/api/admin/students/bulk-delete/", {"ids": [str(self.student1.id)], "confirm": True}, format="json").status_code,
                status.HTTP_403_FORBIDDEN,
            )
            self.assertEqual(client.get("/api/admin/danger-zone/reset-preview/").status_code, status.HTTP_403_FORBIDDEN)

        # 2. Preview & delete single student with dependent records
        prev = self.super_client.post("/api/admin/students/delete-preview/", {"ids": [str(self.student1.id)]}, format="json")
        self.assertEqual(prev.status_code, status.HTTP_200_OK)
        self.assertEqual(prev.data["dependencies"]["coding_submissions"], 1)
        self.assertEqual(prev.data["dependencies"]["attendance_records"], 1)
        self.assertEqual(prev.data["dependencies"]["assessment_results"], 1)

        del_stu = self.super_client.post(
            "/api/admin/students/bulk-delete/",
            {"ids": [str(self.student1.id)], "confirm": True},
            format="json",
        )
        self.assertEqual(del_stu.status_code, status.HTTP_200_OK)
        self.assertFalse(StudentProfile.objects.filter(id=self.student1.id).exists())
        self.assertFalse(CodingSubmission.objects.filter(student_id=self.student1.id).exists())
        self.assertFalse(StudentAttendance.objects.filter(student_id=self.student1.id).exists())
        self.assertFalse(AssessmentResult.objects.filter(student_id=self.student1.id).exists())
        self.assertTrue(AuditLog.objects.filter(action="STUDENTS_PERMANENTLY_DELETED").exists())

        # 3. Delete tutor while preserving surviving Course/Assessment via actor reassignment
        del_tut = self.super_client.post(
            "/api/admin/tutors/bulk-delete/",
            {"ids": [str(self.tutor1.id)], "confirm": True},
            format="json",
        )
        self.assertEqual(del_tut.status_code, status.HTTP_200_OK)
        self.assertFalse(User.objects.filter(id=self.tutor1.id).exists())
        self.assertTrue(AuditLog.objects.filter(action="TUTORS_PERMANENTLY_DELETED").exists())

        # 4. Global Academic Reset preserves Colleges/Departments/Superuser/AuditLog while wiping batches/assessments/sessions
        bad_reset = self.super_client.post(
            "/api/admin/danger-zone/reset-execute/",
            {"confirm": True, "confirmation_phrase": "WRONG"},
            format="json",
        )
        self.assertEqual(bad_reset.status_code, status.HTTP_400_BAD_REQUEST)

        reset_prev = self.super_client.get("/api/admin/danger-zone/reset-preview/")
        self.assertEqual(reset_prev.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(reset_prev.data["dependencies"]["batches"], 1)

        reset_ok = self.super_client.post(
            "/api/admin/danger-zone/reset-execute/",
            {"confirm": True, "confirmation_phrase": "RESET ALL ACADEMIC DATA"},
            format="json",
        )
        self.assertEqual(reset_ok.status_code, status.HTTP_200_OK)
        self.assertEqual(Batch.objects.count(), 0)
        self.assertEqual(StudentProfile.objects.count(), 0)
        self.assertEqual(AttendanceSession.objects.count(), 0)
        self.assertEqual(Assessment.objects.count(), 0)
        self.assertTrue(College.objects.filter(id=self.college1.id).exists())
        self.assertTrue(Department.objects.filter(id=self.dept1.id).exists())
        self.assertTrue(AuditLog.objects.filter(action="GLOBAL_ACADEMIC_DATA_RESET").exists())

        # 5. College deletion removes College + Departments cleanly
        col_del = self.super_client.post(
            "/api/organisations/colleges/bulk-delete/",
            {"ids": [str(self.college1.id)], "confirm": True, "confirmation_text": self.college1.name},
            format="json",
        )
        self.assertEqual(col_del.status_code, status.HTTP_200_OK)
        self.assertFalse(College.objects.filter(id=self.college1.id).exists())
        self.assertFalse(Department.objects.filter(college_id=self.college1.id).exists())
        self.assertTrue(AuditLog.objects.filter(action="COLLEGES_PERMANENTLY_DELETED").exists())

    def test_multi_department_batch_lifecycle_import_tutor_and_isolation(self):
        from apps.organisations.models import Department

        dept_it = Department.objects.create(college=self.college1, name="Information Science", code="ISE")
        dept_ece = Department.objects.create(college=self.college1, name="Electronics", code="ECE")

        # 1. Reject cross-college department mix
        cross_res = self.super_client.post(
            "/api/organisations/batches/wizard/",
            {
                "college_id": str(self.college1.id),
                "department_ids": [str(self.dept1.id), str(self.dept2.id)],
                "name": "Invalid Cross College",
                "duration_days": 30,
            },
            format="json",
        )
        self.assertEqual(cross_res.status_code, status.HTTP_400_BAD_REQUEST)

        # 2. Create multi-department batch with [dept1, dept_it] and tutor1
        wiz_res = self.super_client.post(
            "/api/organisations/batches/wizard/",
            {
                "college_id": str(self.college1.id),
                "department_ids": [str(self.dept1.id), str(dept_it.id)],
                "name": "Multi-Dept Cohort 2027",
                "duration_days": 30,
                "tutor_ids": [str(self.tutor1.id)],
            },
            format="json",
        )
        self.assertEqual(wiz_res.status_code, status.HTTP_201_CREATED)
        batch_id = wiz_res.data["batch"]["id"]
        self.assertEqual(len(wiz_res.data["batch"]["departments"]), 2)

        # Activate batch so manual student creation works
        batch_obj = Batch.objects.get(id=batch_id)
        batch_obj.lifecycle_status = Batch.LifecycleStatus.ACTIVE
        batch_obj.is_active = True
        batch_obj.save()

        # 3. Create students from dept1 and dept_it in the same batch; reject dept_ece (not linked)
        s_cse = self.super_client.post(
            "/api/admin/students/",
            {"full_name": "Riya Sen", "registration_number": "MD27CSE1", "batch": batch_id, "department": str(self.dept1.id)},
            format="json",
        )
        self.assertEqual(s_cse.status_code, status.HTTP_201_CREATED)
        self.assertEqual(s_cse.data["department_id"], str(self.dept1.id))

        s_it = self.super_client.post(
            "/api/admin/students/",
            {"full_name": "Karan Mehta", "registration_number": "MD27ISE1", "batch": batch_id, "department": str(dept_it.id)},
            format="json",
        )
        self.assertEqual(s_it.status_code, status.HTTP_201_CREATED)
        self.assertEqual(s_it.data["department_id"], str(dept_it.id))

        s_bad = self.super_client.post(
            "/api/admin/students/",
            {"full_name": "Bad Dept", "registration_number": "MD27ECE1", "batch": batch_id, "department": str(dept_ece.id)},
            format="json",
        )
        self.assertEqual(s_bad.status_code, status.HTTP_400_BAD_REQUEST)

        # 4. Add dept_ece, block removing dept_it (has student), allow removing dept_ece (0 students)
        add_ece = self.super_client.post(
            f"/api/organisations/batches/{batch_id}/add-department/",
            {"department_id": str(dept_ece.id)},
            format="json",
        )
        self.assertEqual(add_ece.status_code, status.HTTP_200_OK)
        self.assertEqual(len(add_ece.data["departments"]), 3)

        rem_it_blocked = self.super_client.post(
            f"/api/organisations/batches/{batch_id}/remove-department/",
            {"department_id": str(dept_it.id)},
            format="json",
        )
        self.assertEqual(rem_it_blocked.status_code, status.HTTP_409_CONFLICT)

        rem_ece_ok = self.super_client.post(
            f"/api/organisations/batches/{batch_id}/remove-department/",
            {"department_id": str(dept_ece.id)},
            format="json",
        )
        self.assertEqual(rem_ece_ok.status_code, status.HTTP_200_OK)
        self.assertEqual(len(rem_ece_ok.data["departments"]), 2)

        # 5. Tutor sees batch once, sees students from both departments, and can filter by department
        tut_batches = self.tutor_client.get("/api/tutor/batches/")
        self.assertEqual(tut_batches.status_code, status.HTTP_200_OK)
        matching_batches = [b for b in tut_batches.data if b["id"] == batch_id]
        self.assertEqual(len(matching_batches), 1)
        self.assertEqual(len(matching_batches[0]["departments"]), 2)

        tut_students_it = self.tutor_client.get(f"/api/tutor/students/?batch={batch_id}&department={dept_it.id}")
        self.assertEqual(tut_students_it.status_code, status.HTTP_200_OK)
        self.assertEqual(tut_students_it.data["count"], 1)
        self.assertEqual(tut_students_it.data["results"][0]["registration_number"], "MD27ISE1")

        # 6. College Admin sees batch with both departments and remains college-isolated
        ca_batches = self.cadmin_client.get("/api/college-admin/batches/")
        self.assertEqual(ca_batches.status_code, status.HTTP_200_OK)
        ca_match = [b for b in ca_batches.data["results"] if b["id"] == batch_id]
        self.assertEqual(len(ca_match), 1)
        self.assertEqual(len(ca_match[0]["departments"]), 2)
        self.assertFalse(any(b["id"] == str(self.batch2.id) for b in ca_batches.data["results"]))
