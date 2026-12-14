from datetime import date, time, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.attendance.models import AttendanceScheduleConfig
from apps.attendance.services import get_session_availability
from apps.coding.models import BatchProblem
from apps.coding.pool_services import calculate_batch_problem_requirements
from apps.organisations.models import Batch, College, Department
from apps.students.models import StudentProfile

User = get_user_model()


class FocusedBugfixesTests(TestCase):
    def setUp(self):
        self.client = APIClient(HTTP_X_FORWARDED_PROTO="https")
        self.superuser = User.objects.create_user(
            email="su@csl.test",
            password="StrongPassword123!",
            full_name="Super User",
            role=User.Role.SUPERUSER,
            onboarding_status=User.OnboardingStatus.ACTIVE,
            is_active=True,
        )
        self.college = College.objects.create(name="Test College", code="TC01", is_active=True)
        self.dept = Department.objects.create(college=self.college, name="CSE", code="CSE", is_active=True)

    def test_batch_preparation_duration_without_end_date_computes_working_days(self):
        batch = Batch.objects.create(
            college=self.college,
            name="Prep Batch",
            code="PB01",
            timeline_mode=Batch.TimelineMode.TIMELINE_BASED,
            planned_start_date=date(2026, 12, 14),  # Monday
            duration_days=5,
            end_date=None,
            lifecycle_status=Batch.LifecycleStatus.INACTIVE,
            is_active=False,
        )
        batch.departments.add(self.dept)
        reqs = calculate_batch_problem_requirements(batch)
        self.assertEqual(reqs["working_days"], 5)
        self.assertGreater(reqs["required_leetcode"], 0)

    def test_same_day_batch_activation(self):
        today = date(2026, 12, 12)
        batch = Batch.objects.create(
            college=self.college,
            name="Same Day Batch",
            code="SD01",
            timeline_mode=Batch.TimelineMode.TIMELINE_BASED,
            planned_start_date=today,
            duration_days=3,
            end_date=today + timedelta(days=2),
            lifecycle_status=Batch.LifecycleStatus.INACTIVE,
            is_active=False,
        )
        batch.departments.add(self.dept)
        reqs = calculate_batch_problem_requirements(batch)
        for i in range(reqs["required_leetcode"]):
            BatchProblem.objects.create(
                batch=batch,
                platform="LEETCODE",
                problem_url=f"https://leetcode.com/problems/p{i}/",
                imported_by=self.superuser,
                is_validated=True,
            )
        for i in range(reqs["required_hackerrank"]):
            BatchProblem.objects.create(
                batch=batch,
                platform="HACKERRANK",
                problem_url=f"https://www.hackerrank.com/challenges/p{i}/problem",
                imported_by=self.superuser,
                is_validated=True,
            )
        self.client.force_authenticate(user=self.superuser)
        res = self.client.post(f"/api/organisations/batches/{batch.id}/activate/", {}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        batch.refresh_from_db()
        self.assertEqual(batch.lifecycle_status, Batch.LifecycleStatus.ACTIVE)
        self.assertTrue(batch.is_active)
        self.assertEqual(batch.actual_start_date, today)
        self.assertIsNotNone(batch.activated_at)
        self.assertEqual(batch.activated_by_id, self.superuser.id)

    def test_student_login_context_includes_batch_lifecycle(self):
        inactive_batch = Batch.objects.create(
            college=self.college,
            name="Upcoming Batch",
            code="UP01",
            planned_start_date=date(2026, 12, 20),
            duration_days=10,
            lifecycle_status=Batch.LifecycleStatus.INACTIVE,
            is_active=False,
        )
        inactive_batch.departments.add(self.dept)
        stu_user = User.objects.create_user(
            email="stu1@csl.test",
            password="StrongPassword123!",
            full_name="Student One",
            role=User.Role.STUDENT,
            onboarding_status=User.OnboardingStatus.ACTIVE,
            is_active=True,
        )
        StudentProfile.objects.create(
            user=stu_user,
            batch=inactive_batch,
            department=self.dept,
            registration_number="REG001",
        )
        res = self.client.post(
            "/api/auth/login/",
            {"login_type": "STUDENT", "registration_number": "REG001", "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.data)
        ctx = res.data["user"]["organisational_context"]
        self.assertEqual(ctx["batch_lifecycle_status"], "INACTIVE")
        self.assertFalse(ctx["batch_is_active"])
        self.assertEqual(ctx["batch_planned_start_date"], "2026-12-20")

        # Protected academic endpoint remains blocked for inactive batch
        self.client.force_authenticate(user=stu_user)
        dash_res = self.client.get("/api/student/dashboard/")
        self.assertEqual(dash_res.status_code, 403)

    def test_attendance_schedule_defaults_and_update(self):
        cfg = AttendanceScheduleConfig.get_solo()
        self.assertEqual(cfg.afternoon_open_time, time(13, 0))

        self.client.force_authenticate(user=self.superuser)
        # Invalid range rejected
        bad = self.client.put(
            "/api/attendance/schedule/",
            {
                "morning_open_time": "12:00",
                "morning_close_time": "09:00",
                "afternoon_open_time": "13:00",
                "afternoon_close_time": "18:00",
            },
            format="json",
        )
        self.assertEqual(bad.status_code, 400)

        # Valid update
        ok = self.client.put(
            "/api/attendance/schedule/",
            {
                "morning_open_time": "09:00",
                "morning_close_time": "12:30",
                "afternoon_open_time": "13:00",
                "afternoon_close_time": "17:30",
            },
            format="json",
        )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.data["morning_open_time"], "09:00")
        self.assertEqual(ok.data["afternoon_open_time"], "13:00")

        # Non-superuser cannot update
        tutor = User.objects.create_user(
            email="tutor@csl.test",
            password="StrongPassword123!",
            full_name="Tutor",
            role=User.Role.TUTOR,
            onboarding_status=User.OnboardingStatus.ACTIVE,
            is_active=True,
        )
        self.client.force_authenticate(user=tutor)
        forbidden = self.client.put(
            "/api/attendance/schedule/",
            {
                "morning_open_time": "08:00",
                "morning_close_time": "12:00",
                "afternoon_open_time": "13:00",
                "afternoon_close_time": "18:00",
            },
            format="json",
        )
        self.assertEqual(forbidden.status_code, 403)

    def test_preparation_with_start_date_and_parse_confirm_persistence(self):
        batch = Batch.objects.create(
            college=self.college,
            name="No Start Date Batch",
            code="NSD01",
            timeline_mode=Batch.TimelineMode.TIMELINE_BASED,
            planned_start_date=None,
            duration_days=5,
            end_date=None,
            lifecycle_status=Batch.LifecycleStatus.INACTIVE,
            is_active=False,
        )
        batch.departments.add(self.dept)
        self.client.force_authenticate(user=self.superuser)

        # Parse CSV (preview only, does not persist BatchProblem)
        csv_content = (
            b"Platform,Problem Link\n"
            b"LEETCODE,https://leetcode.com/problems/two-sum/\n"
            b"LEETCODE,https://leetcode.com/problems/two-sum/\n"
            b"HACKERRANK,https://www.hackerrank.com/challenges/solve-me-first/problem\n"
            b"LEETCODE,not-a-valid-url\n"
        )
        upload = SimpleUploadedFile("pool.csv", csv_content, content_type="text/csv")
        parse_res = self.client.post(f"/api/tutor/coding/batches/{batch.id}/pool/parse/", {"file": upload}, format="multipart")
        self.assertEqual(parse_res.status_code, 201, parse_res.data)
        self.assertEqual(BatchProblem.objects.filter(batch=batch).count(), 0)

        # Confirm persists only valid unique problems
        job_id = parse_res.data["job_id"]
        confirm_res = self.client.post(
            f"/api/tutor/coding/batches/{batch.id}/pool/confirm/",
            {"job_id": job_id},
            format="json",
        )
        self.assertEqual(confirm_res.status_code, 200, confirm_res.data)
        self.assertEqual(confirm_res.data["created_count"], 2)
        self.assertEqual(BatchProblem.objects.filter(batch=batch).count(), 2)

        # Preparation with start_date computes working days & requirements accurately
        prep_res = self.client.get(
            f"/api/organisations/batches/{batch.id}/preparation/",
            {"start_date": "2026-12-14"},
        )
        self.assertEqual(prep_res.status_code, 200, prep_res.data)
        reqs = prep_res.data["requirements"]
        self.assertEqual(reqs["working_days"], 5)
        self.assertGreater(reqs["required_leetcode"], 0)
        self.assertEqual(reqs["imported_leetcode"], 1)
        self.assertEqual(reqs["imported_hackerrank"], 1)

    def test_registration_number_correction_metadata_and_idempotency(self):
        batch = Batch.objects.create(
            college=self.college,
            name="Reg Batch",
            code="RB01",
            lifecycle_status=Batch.LifecycleStatus.ACTIVE,
            is_active=True,
        )
        batch.departments.add(self.dept)
        stu_user = User.objects.create_user(
            email="regstu@csl.test",
            password="StrongPassword123!",
            full_name="Reg Student",
            role=User.Role.STUDENT,
            onboarding_status=User.OnboardingStatus.ACTIVE,
            is_active=True,
        )
        student = StudentProfile.objects.create(
            user=stu_user,
            batch=batch,
            department=self.dept,
            registration_number="OLDREG01",
        )
        self.client.force_authenticate(user=self.superuser)
        ok_res = self.client.post(
            f"/api/admin/students/{student.id}/update-registration-number/",
            {"registration_number": "NEWREG01", "reason": "Typo fix"},
            format="json",
        )
        self.assertEqual(ok_res.status_code, 200, ok_res.data)
        self.assertEqual(ok_res.data["registration_number"], "NEWREG01")
        self.assertEqual(ok_res.data["original_registration_number"], "OLDREG01")
        self.assertEqual(str(ok_res.data["registration_number_changed_by"]), str(self.superuser.id))
        self.assertTrue(ok_res.data["registration_number_updated"])

        # Admin override succeeds on subsequent correction without resetting student one-time flag
        second_res = self.client.post(
            f"/api/admin/students/{student.id}/update-registration-number/",
            {"registration_number": "NEWREG02", "reason": "Admin override"},
            format="json",
        )
        self.assertEqual(second_res.status_code, 200)

    def test_one_day_batch_end_to_end_preparation_and_activation(self):
        from datetime import datetime
        from apps.coding.models import StudentProblemAssignment

        batch = Batch.objects.create(
            college=self.college,
            name="One Day Batch",
            code="OD01",
            timeline_mode=Batch.TimelineMode.TIMELINE_BASED,
            planned_start_date=None,
            duration_days=1,
            end_date=None,
            lifecycle_status=Batch.LifecycleStatus.INACTIVE,
            is_active=False,
        )
        batch.departments.add(self.dept)
        stu_user = User.objects.create_user(
            email="odstu@csl.test",
            password="StrongPassword123!",
            full_name="One Day Student",
            role=User.Role.STUDENT,
            onboarding_status=User.OnboardingStatus.ACTIVE,
            is_active=True,
        )
        StudentProfile.objects.create(
            user=stu_user,
            batch=batch,
            department=self.dept,
            registration_number="ODREG01",
        )

        self.client.force_authenticate(user=self.superuser)

        # Missing date returns meaningful shortage message
        no_date_res = self.client.get(f"/api/organisations/batches/{batch.id}/preparation/")
        self.assertEqual(no_date_res.status_code, 200)
        self.assertEqual(no_date_res.data["requirements"]["working_days"], 0)
        self.assertFalse(no_date_res.data["requirements"]["is_ready"])
        self.assertTrue(
            any("Opening date not configured yet" in s for s in no_date_res.data["requirements"]["shortages"])
        )

        # Eligible Monday opening date -> 1 working day, 3 LC, 3 HR required
        open_date = "2026-12-14"
        prep_res = self.client.get(
            f"/api/organisations/batches/{batch.id}/preparation/",
            {"start_date": open_date},
        )
        self.assertEqual(prep_res.status_code, 200)
        reqs = prep_res.data["requirements"]
        self.assertEqual(reqs["working_days"], 1)
        self.assertEqual(reqs["required_leetcode"], 3)
        self.assertEqual(reqs["required_hackerrank"], 3)
        self.assertEqual(reqs["effective_start_date"], open_date)
        self.assertEqual(reqs["effective_end_date"], open_date)
        self.assertTrue(reqs["is_ready"])
        self.assertFalse(reqs["is_pool_complete"])

        # Import 3 LC + 3 HR via parse & confirm
        csv_content = (
            b"Platform,Problem Link\n"
            b"LEETCODE,https://leetcode.com/problems/two-sum/\n"
            b"LEETCODE,https://leetcode.com/problems/valid-parentheses/\n"
            b"LEETCODE,https://leetcode.com/problems/merge-two-sorted-lists/\n"
            b"HACKERRANK,https://www.hackerrank.com/challenges/solve-me-first/problem\n"
            b"HACKERRANK,https://www.hackerrank.com/challenges/simple-array-sum/problem\n"
            b"HACKERRANK,https://www.hackerrank.com/challenges/compare-the-triplets/problem\n"
        )
        upload = SimpleUploadedFile("one_day.csv", csv_content, content_type="text/csv")
        parse_res = self.client.post(f"/api/tutor/coding/batches/{batch.id}/pool/parse/", {"file": upload}, format="multipart")
        self.assertEqual(parse_res.status_code, 201, parse_res.data)
        confirm_res = self.client.post(
            f"/api/tutor/coding/batches/{batch.id}/pool/confirm/",
            {"job_id": parse_res.data["job_id"]},
            format="json",
        )
        self.assertEqual(confirm_res.status_code, 200)
        self.assertEqual(confirm_res.data["created_count"], 6)

        # Preparation now shows 3 / 3 and is_ready = True
        ready_res = self.client.get(
            f"/api/organisations/batches/{batch.id}/preparation/",
            {"start_date": open_date},
        )
        self.assertEqual(ready_res.status_code, 200)
        self.assertEqual(ready_res.data["requirements"]["imported_leetcode"], 3)
        self.assertEqual(ready_res.data["requirements"]["imported_hackerrank"], 3)
        self.assertTrue(ready_res.data["requirements"]["is_ready"])

        # Activate with selected opening date
        act_res = self.client.post(
            f"/api/organisations/batches/{batch.id}/activate/",
            {"actual_start_date": open_date},
            format="json",
        )
        self.assertEqual(act_res.status_code, 200, act_res.data)
        batch.refresh_from_db()
        self.assertEqual(batch.lifecycle_status, Batch.LifecycleStatus.ACTIVE)
        self.assertTrue(batch.is_active)
        self.assertEqual(batch.actual_start_date, date(2026, 12, 14))
        self.assertEqual(batch.end_date, date(2026, 12, 14))
        self.assertEqual(StudentProblemAssignment.objects.filter(batch=batch).count(), 6)

    def test_attendance_schedule_boundaries_and_enforcement(self):
        from datetime import datetime

        cfg = AttendanceScheduleConfig.get_solo()
        cfg.morning_open_time = time(9, 0)
        cfg.morning_close_time = time(12, 0)
        cfg.afternoon_open_time = time(13, 0)
        cfg.afternoon_close_time = time(17, 0)
        cfg.save()

        batch = Batch.objects.create(
            college=self.college,
            name="Att Batch",
            code="AB01",
            timezone="Asia/Kolkata",
            actual_start_date=date(2026, 12, 14),
            duration_days=5,
            end_date=date(2026, 12, 18),
            lifecycle_status=Batch.LifecycleStatus.ACTIVE,
            is_active=True,
        )
        batch.departments.add(self.dept)
        tz = ZoneInfo("Asia/Kolkata")

        # 08:59 -> Morning not open
        avail_before = get_session_availability(batch, date(2026, 12, 14), now_utc=datetime(2026, 12, 14, 8, 59, tzinfo=tz))
        self.assertFalse(avail_before["morning"]["can_submit"])

        # 09:00 (inclusive) -> Morning open
        avail_open = get_session_availability(batch, date(2026, 12, 14), now_utc=datetime(2026, 12, 14, 9, 0, tzinfo=tz))
        self.assertTrue(avail_open["morning"]["can_submit"])

        # 12:00 (exclusive) -> Morning closed, Afternoon not open yet
        avail_close = get_session_availability(batch, date(2026, 12, 14), now_utc=datetime(2026, 12, 14, 12, 0, tzinfo=tz))
        self.assertFalse(avail_close["morning"]["can_submit"])
        self.assertFalse(avail_close["afternoon"]["can_submit"])

        # 13:00 (inclusive) -> Afternoon open
        avail_aft = get_session_availability(batch, date(2026, 12, 14), now_utc=datetime(2026, 12, 14, 13, 0, tzinfo=tz))
        self.assertTrue(avail_aft["afternoon"]["can_submit"])
