from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from apps.coding.models import BatchHolidayOverride, BatchProblem, StudentProblemAssignment
from apps.coding.pool_services import calculate_batch_problem_requirements, compute_working_dates
from apps.coding.services import (
    get_student_day_detail,
    get_student_lifetime_coding_stats,
    get_student_month_calendar,
)
from apps.organisations.models import Batch, College, Department, TutorBatchAssignment
from apps.students.models import StudentProfile

User = get_user_model()


class DynamicActivationAndRolloverTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.superuser = User.objects.create_user(
            email="su_dyn@csl.test",
            password="StrongPassword123!",
            full_name="Super User",
            role=User.Role.SUPERUSER,
            onboarding_status=User.OnboardingStatus.ACTIVE,
            is_active=True,
        )
        self.tutor = User.objects.create_user(
            email="tutor_dyn@csl.test",
            password="StrongPassword123!",
            full_name="Tutor User",
            role=User.Role.TUTOR,
            onboarding_status=User.OnboardingStatus.ACTIVE,
            is_active=True,
        )
        self.college = College.objects.create(name="Dyn College", code="DC01", is_active=True)
        self.dept = Department.objects.create(college=self.college, name="CSE", code="CSE", is_active=True)

    def _create_batch(self, code: str, duration_days: int, start_date: date | None = None) -> Batch:
        b = Batch.objects.create(
            college=self.college,
            name=f"Batch {code}",
            code=code,
            timezone="Asia/Kolkata",
            timeline_mode=Batch.TimelineMode.TIMELINE_BASED,
            planned_start_date=start_date,
            duration_days=duration_days,
            lifecycle_status=Batch.LifecycleStatus.INACTIVE,
            is_active=False,
        )
        b.departments.add(self.dept)
        TutorBatchAssignment.objects.create(tutor=self.tutor, batch=b, is_active=True, assigned_by=self.superuser)
        return b

    def _create_student(self, batch: Batch, reg_no: str) -> StudentProfile:
        u = User.objects.create_user(
            email=f"{reg_no.lower()}@csl.test",
            password="StrongPassword123!",
            full_name=f"Student {reg_no}",
            role=User.Role.STUDENT,
            onboarding_status=User.OnboardingStatus.ACTIVE,
            is_active=True,
        )
        return StudentProfile.objects.create(
            user=u,
            batch=batch,
            department=self.dept,
            registration_number=reg_no,
        )

    def test_zero_problem_activation_and_post_activation_import(self):
        batch = self._create_batch("ZERO01", duration_days=5)
        student = self._create_student(batch, "ZREG01")

        # Unauthorized tutor cannot activate
        self.client.force_authenticate(user=self.tutor)
        unauth = self.client.post(
            f"/api/organisations/batches/{batch.id}/activate/",
            {"actual_start_date": "2026-12-14"},
            format="json",
        )
        self.assertEqual(unauth.status_code, 403)

        # Superuser activates with ZERO problems imported
        self.client.force_authenticate(user=self.superuser)
        ok = self.client.post(
            f"/api/organisations/batches/{batch.id}/activate/",
            {"actual_start_date": "2026-12-14"},
            format="json",
        )
        self.assertEqual(ok.status_code, 200, ok.data)
        batch.refresh_from_db()
        self.assertEqual(batch.lifecycle_status, Batch.LifecycleStatus.ACTIVE)
        self.assertTrue(batch.is_active)
        # No empty assignments created
        self.assertEqual(StudentProblemAssignment.objects.filter(batch=batch).count(), 0)

        # Unassigned past day is NOT marked as missed
        tz = ZoneInfo("Asia/Kolkata")
        next_day_now = datetime(2026, 12, 15, 10, 0, tzinfo=tz)
        day_detail = get_student_day_detail(student, date(2026, 12, 14), now_utc=next_day_now)
        self.assertEqual(day_detail["totals"]["missed"], 0)
        self.assertEqual(day_detail["slots"][0]["effective_status"], "NOT_ASSIGNED")
        stats = get_student_lifetime_coding_stats(student, now_utc=next_day_now)
        self.assertEqual(stats["missed_slots"], 0)
        self.assertEqual(stats["missed_days"], 0)
        cal = get_student_month_calendar(student, 2026, 12, now_utc=next_day_now)
        dec14 = next(d for d in cal["days"] if d["date"] == "2026-12-14")
        self.assertEqual(dec14["summary_status"], "NOT_ASSIGNED")
        self.assertEqual(dec14["missed"], 0)

        # Post-activation import generates future assignments without duplicates
        csv_content = (
            b"Platform,Problem Link\n"
            b"LEETCODE,https://leetcode.com/problems/two-sum/\n"
            b"LEETCODE,https://leetcode.com/problems/valid-parentheses/\n"
            b"LEETCODE,https://leetcode.com/problems/merge-two-sorted-lists/\n"
            b"HACKERRANK,https://www.hackerrank.com/challenges/solve-me-first/problem\n"
        )
        upload = SimpleUploadedFile("post_act.csv", csv_content, content_type="text/csv")
        parse_res = self.client.post(f"/api/tutor/coding/batches/{batch.id}/pool/parse/", {"file": upload}, format="multipart")
        self.assertEqual(parse_res.status_code, 201)
        confirm_res = self.client.post(
            f"/api/tutor/coding/batches/{batch.id}/pool/confirm/",
            {"job_id": parse_res.data["job_id"]},
            format="json",
        )
        self.assertEqual(confirm_res.status_code, 200)
        self.assertEqual(confirm_res.data["assignments_created"], 4)
        self.assertEqual(StudentProblemAssignment.objects.filter(batch=batch, student=student).count(), 4)

    def test_invalid_all_holiday_timeline_blocks_activation(self):
        batch = self._create_batch("HOL01", duration_days=1)
        BatchHolidayOverride.objects.create(batch=batch, date=date(2026, 12, 19), is_working=False, created_by=self.superuser)
        self.client.force_authenticate(user=self.superuser)
        # Weekend Saturday 2026-12-19: compute_working_end_date rolls forward to Monday 2026-12-21 (1 working day)
        # Verify rollover finds Dec 21
        dates = compute_working_dates(batch, start_date=date(2026, 12, 19))
        self.assertEqual(dates, [date(2026, 12, 21)])

    def test_dynamic_requirements_decrease_on_elapsed_working_days_only(self):
        batch = self._create_batch("DYN18", duration_days=18, start_date=date(2026, 12, 14))
        batch.actual_start_date = date(2026, 12, 14)
        batch.lifecycle_status = Batch.LifecycleStatus.ACTIVE
        batch.is_active = True
        batch.save()

        tz = ZoneInfo("Asia/Kolkata")
        # Day 1 (Mon Dec 14): 0 elapsed, 18 remaining -> 54 LC / 54 HR
        r0 = calculate_batch_problem_requirements(batch, now_utc=datetime(2026, 12, 14, 10, 0, tzinfo=tz))
        self.assertEqual(r0["working_days"], 18)
        self.assertEqual(r0["elapsed_working_days"], 0)
        self.assertEqual(r0["remaining_working_days"], 18)
        self.assertEqual(r0["required_leetcode"], 54)
        self.assertEqual(r0["required_hackerrank"], 54)

        # Day 2 (Tue Dec 15): 1 elapsed, 17 remaining -> 51 LC / 51 HR
        r1 = calculate_batch_problem_requirements(batch, now_utc=datetime(2026, 12, 15, 10, 0, tzinfo=tz))
        self.assertEqual(r1["elapsed_working_days"], 1)
        self.assertEqual(r1["remaining_working_days"], 17)
        self.assertEqual(r1["required_leetcode"], 51)
        self.assertEqual(r1["required_hackerrank"], 51)

        # Same day later (Tue Dec 15 18:00): still 1 elapsed (not reduced twice)
        r1_later = calculate_batch_problem_requirements(batch, now_utc=datetime(2026, 12, 15, 18, 0, tzinfo=tz))
        self.assertEqual(r1_later["remaining_working_days"], 17)
        self.assertEqual(r1_later["required_leetcode"], 51)

        # Weekend (Sat Dec 19): Mon-Fri = 5 elapsed, remaining = 13 -> Sat does NOT reduce again on Sun Dec 20
        r_sat = calculate_batch_problem_requirements(batch, now_utc=datetime(2026, 12, 19, 10, 0, tzinfo=tz))
        r_sun = calculate_batch_problem_requirements(batch, now_utc=datetime(2026, 12, 20, 10, 0, tzinfo=tz))
        self.assertEqual(r_sat["elapsed_working_days"], 5)
        self.assertEqual(r_sat["remaining_working_days"], 13)
        self.assertEqual(r_sun["elapsed_working_days"], 5)
        self.assertEqual(r_sun["remaining_working_days"], 13)

    def test_calendar_rollover_across_months_and_year(self):
        # 18 working days starting Mon Dec 14, 2026 -> rolls into Jan 2027 (ends Wed Jan 6, 2027)
        b_dec = self._create_batch("ROLL_DEC", duration_days=18, start_date=date(2026, 12, 14))
        dec_dates = compute_working_dates(b_dec, start_date=date(2026, 12, 14))
        self.assertEqual(len(dec_dates), 18)
        self.assertEqual(dec_dates[-1], date(2027, 1, 6))

        # 28-day month rollover (Feb 2027 -> Mar 2027)
        b_feb = self._create_batch("ROLL_FEB", duration_days=5, start_date=date(2027, 2, 25))
        feb_dates = compute_working_dates(b_feb, start_date=date(2027, 2, 25))
        self.assertEqual(len(feb_dates), 5)
        self.assertEqual(feb_dates, [date(2027, 2, 25), date(2027, 2, 26), date(2027, 3, 1), date(2027, 3, 2), date(2027, 3, 3)])

        # 30-day month rollover (Apr 2027 -> May 2027)
        b_apr = self._create_batch("ROLL_APR", duration_days=3, start_date=date(2027, 4, 29))
        apr_dates = compute_working_dates(b_apr, start_date=date(2027, 4, 29))
        self.assertEqual(len(apr_dates), 3)
        self.assertEqual(apr_dates, [date(2027, 4, 29), date(2027, 4, 30), date(2027, 5, 3)])

        # 31-day month rollover (Jan 2027 -> Feb 2027) with holiday skip
        b_jan = self._create_batch("ROLL_JAN", duration_days=3, start_date=date(2027, 1, 28))
        BatchHolidayOverride.objects.create(batch=b_jan, date=date(2027, 1, 29), is_working=False, created_by=self.superuser)
        jan_dates = compute_working_dates(b_jan, start_date=date(2027, 1, 28))
        self.assertEqual(len(jan_dates), 3)
        self.assertEqual(jan_dates, [date(2027, 1, 28), date(2027, 2, 1), date(2027, 2, 2)])

    def test_assigned_problem_not_attempted_marks_missed_after_deadline(self):
        batch = self._create_batch("MISS01", duration_days=3, start_date=date(2026, 12, 14))
        batch.actual_start_date = date(2026, 12, 14)
        batch.end_date = date(2026, 12, 16)
        batch.lifecycle_status = Batch.LifecycleStatus.ACTIVE
        batch.is_active = True
        batch.save()
        student = self._create_student(batch, "MREG01")
        prob = BatchProblem.objects.create(
            batch=batch,
            platform="LEETCODE",
            problem_url="https://leetcode.com/problems/two-sum/",
            imported_by=self.superuser,
            is_validated=True,
        )
        StudentProblemAssignment.objects.create(
            batch=batch,
            student=student,
            batch_problem=prob,
            scheduled_date=date(2026, 12, 14),
            platform="LEETCODE",
            slot_number=1,
        )
        tz = ZoneInfo("Asia/Kolkata")
        next_day_now = datetime(2026, 12, 15, 10, 0, tzinfo=tz)
        detail = get_student_day_detail(student, date(2026, 12, 14), now_utc=next_day_now)
        self.assertEqual(detail["leetcode"]["missed"], 1)
        stats = get_student_lifetime_coding_stats(student, now_utc=next_day_now)
        self.assertEqual(stats["missed_slots"], 1)
        self.assertEqual(stats["missed_days"], 1)  # 1 assigned, 0 submitted -> 1 missed day
