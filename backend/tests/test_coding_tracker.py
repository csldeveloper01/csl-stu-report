from datetime import date, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from apps.coding.models import BatchWorkingSchedule, CodingSubmission
from apps.coding.services import get_student_day_detail, get_student_lifetime_coding_stats, get_student_month_calendar
from apps.organisations.models import TutorBatchAssignment
from tests.base import BasePlatformTestMixin


class CodingTrackerTests(BasePlatformTestMixin, APITestCase):
    def setUp(self):
        self.create_org_tree()
        # Ensure student1 started 60 days ago on a Monday-like timeline
        self.fixed_today = date(2026, 12, 4)  # Friday
        self.fixed_now = datetime(2026, 12, 4, 14, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        self.student1.created_at = self.fixed_now - timedelta(days=60)
        self.student1.save(update_fields=["created_at"])

    def test_six_slot_submission_url_validation_and_resubmit(self):
        s_client = self.auth_client("student1@csl.local")
        t1_client = self.auth_client("tutor1@csl.local")

        with patch("django.utils.timezone.now", return_value=self.fixed_now):
            # Reject mismatched platform URL
            bad = s_client.post(
                "/api/student/coding/submit/",
                {
                    "date": "2026-12-04",
                    "platform": "LEETCODE",
                    "slot_number": 1,
                    "submission_url": "https://www.hackerrank.com/challenges/solve-me-first",
                },
                format="json",
            )
            self.assertEqual(bad.status_code, status.HTTP_400_BAD_REQUEST)

            # Reject future date
            fut = s_client.post(
                "/api/student/coding/submit/",
                {
                    "date": "2026-12-07",
                    "platform": "LEETCODE",
                    "slot_number": 1,
                    "submission_url": "https://leetcode.com/problems/two-sum/",
                },
                format="json",
            )
            self.assertEqual(fut.status_code, status.HTTP_400_BAD_REQUEST)

            # Valid submit
            ok = s_client.post(
                "/api/student/coding/submit/",
                {
                    "date": "2026-12-04",
                    "platform": "LEETCODE",
                    "slot_number": 1,
                    "submission_url": "https://leetcode.com/problems/two-sum/",
                },
                format="json",
            )
            self.assertEqual(ok.status_code, status.HTTP_201_CREATED)
            sub_id = ok.data["id"]

            # Pending submission cannot be overwritten by student
            dup = s_client.post(
                "/api/student/coding/submit/",
                {
                    "date": "2026-12-04",
                    "platform": "LEETCODE",
                    "slot_number": 1,
                    "submission_url": "https://leetcode.com/problems/add-two-numbers/",
                },
                format="json",
            )
            self.assertEqual(dup.status_code, status.HTTP_400_BAD_REQUEST)

            # Tutor acquires lock then requests changes
            self.assertEqual(t1_client.post(f"/api/tutor/coding/submissions/{sub_id}/acquire-lock/").status_code, status.HTTP_200_OK)
            chg = t1_client.post(
                f"/api/tutor/coding/submissions/{sub_id}/review/",
                {"decision": "CHANGES_REQUESTED", "feedback": "Provide direct submission link"},
                format="json",
            )
            self.assertEqual(chg.status_code, status.HTTP_200_OK)

            # Student resubmits and history preserves both events
            resub = s_client.post(
                "/api/student/coding/submit/",
                {
                    "date": "2026-12-04",
                    "platform": "LEETCODE",
                    "slot_number": 1,
                    "submission_url": "https://leetcode.com/submissions/detail/999/",
                },
                format="json",
            )
            self.assertEqual(resub.status_code, status.HTTP_200_OK)
            self.assertEqual(resub.data["status"], "PENDING_REVIEW")
            self.assertEqual(len(resub.data["review_history"]), 3)

    def test_concurrent_review_lock_and_double_approval_prevention(self):
        s_client = self.auth_client("student1@csl.local")
        t1_client = self.auth_client("tutor1@csl.local")
        t2_client = self.auth_client("tutor2@csl.local")

        with patch("django.utils.timezone.now", return_value=self.fixed_now):
            sub_resp = s_client.post(
                "/api/student/coding/submit/",
                {
                    "date": "2026-12-04",
                    "platform": "HACKERRANK",
                    "slot_number": 1,
                    "submission_url": "https://www.hackerrank.com/challenges/simple-array-sum",
                },
                format="json",
            )
            sub_id = sub_resp.data["id"]

            # Tutor 1 acquires lock
            l1 = t1_client.post(f"/api/tutor/coding/submissions/{sub_id}/acquire-lock/")
            self.assertEqual(l1.status_code, status.HTTP_200_OK)

            # Tutor 2 sees conflict on lock and review
            l2 = t2_client.post(f"/api/tutor/coding/submissions/{sub_id}/acquire-lock/")
            self.assertEqual(l2.status_code, status.HTTP_409_CONFLICT)
            r2 = t2_client.post(
                f"/api/tutor/coding/submissions/{sub_id}/review/",
                {"decision": "VERIFIED", "feedback": "Looks good"},
                format="json",
            )
            self.assertEqual(r2.status_code, status.HTTP_409_CONFLICT)

            # Tutor 1 approves
            r1 = t1_client.post(
                f"/api/tutor/coding/submissions/{sub_id}/review/",
                {"decision": "VERIFIED", "feedback": "Verified"},
                format="json",
            )
            self.assertEqual(r1.status_code, status.HTTP_200_OK)

            # Tutor 2 cannot approve again or overwrite
            r2_after = t2_client.post(
                f"/api/tutor/coding/submissions/{sub_id}/review/",
                {"decision": "CHANGES_REQUESTED", "feedback": "Overwrite attempt"},
                format="json",
            )
            self.assertEqual(r2_after.status_code, status.HTTP_409_CONFLICT)

    def test_45_day_decay_from_verified_at_and_missed_vs_future_days(self):
        # Verified 46 days ago -> DECAYED, but lifetime_verified still counts it
        sub_old = CodingSubmission.objects.create(
            student=self.student1,
            batch=self.batch1,
            date=date(2026, 10, 15),
            platform="LEETCODE",
            slot_number=1,
            submission_url="https://leetcode.com/problems/two-sum/",
            submitted_at=self.fixed_now - timedelta(days=50),
            status=CodingSubmission.Status.VERIFIED,
            verified_by=self.tutor1,
            verified_at=self.fixed_now - timedelta(days=46),
        )
        # Submitted 50 days ago, verified 10 days ago -> STILL ACTIVE (not decayed!)
        sub_recent_verify = CodingSubmission.objects.create(
            student=self.student1,
            batch=self.batch1,
            date=date(2026, 10, 15),
            platform="LEETCODE",
            slot_number=2,
            submission_url="https://leetcode.com/problems/3sum/",
            submitted_at=self.fixed_now - timedelta(days=50),
            status=CodingSubmission.Status.VERIFIED,
            verified_by=self.tutor1,
            verified_at=self.fixed_now - timedelta(days=10),
        )
        # Pending review from 50 days ago -> NEVER becomes MISSED
        CodingSubmission.objects.create(
            student=self.student1,
            batch=self.batch1,
            date=date(2026, 10, 15),
            platform="LEETCODE",
            slot_number=3,
            submission_url="https://leetcode.com/problems/4sum/",
            submitted_at=self.fixed_now - timedelta(days=50),
            status=CodingSubmission.Status.PENDING_REVIEW,
        )

        detail = get_student_day_detail(self.student1, date(2026, 10, 15), now_utc=self.fixed_now)
        slot_statuses = {(s["platform"], s["slot_number"]): s["effective_status"] for s in detail["slots"]}
        self.assertEqual(slot_statuses[("LEETCODE", 1)], "DECAYED")
        self.assertEqual(slot_statuses[("LEETCODE", 2)], "VERIFIED")
        self.assertEqual(slot_statuses[("LEETCODE", 3)], "PENDING_REVIEW")
        self.assertEqual(slot_statuses[("HACKERRANK", 1)], "MISSED")

        stats = get_student_lifetime_coding_stats(self.student1, now_utc=self.fixed_now)
        self.assertEqual(stats["lifetime_verified"], 2)
        self.assertEqual(stats["active_verified"], 1)
        self.assertEqual(stats["decayed_verified"], 1)

        # Future working day is never MISSED
        future_detail = get_student_day_detail(self.student1, date(2026, 12, 8), now_utc=self.fixed_now)
        for s in future_detail["slots"]:
            self.assertEqual(s["effective_status"], "NOT_SUBMITTED")

    def test_weekend_configuration_non_retroactive_and_tutor_removal(self):
        t1_client = self.auth_client("tutor1@csl.local")
        with patch("django.utils.timezone.now", return_value=self.fixed_now):
            # Retroactive schedule change rejected
            bad = t1_client.post(
                "/api/tutor/coding/schedules/",
                {
                    "batch": str(self.batch1.id),
                    "effective_from": "2026-11-01",
                    "saturday_working": True,
                    "sunday_working": False,
                },
                format="json",
            )
            self.assertEqual(bad.status_code, status.HTTP_400_BAD_REQUEST)

            # Future Saturday (2026-12-05) enabled
            good = t1_client.post(
                "/api/tutor/coding/schedules/",
                {
                    "batch": str(self.batch1.id),
                    "effective_from": "2026-12-05",
                    "saturday_working": True,
                    "sunday_working": False,
                },
                format="json",
            )
            self.assertEqual(good.status_code, status.HTTP_201_CREATED)

        cal = get_student_month_calendar(self.student1, 2026, 12, now_utc=self.fixed_now)
        days_map = {d["date"]: d for d in cal["days"]}
        self.assertTrue(days_map["2026-12-05"]["is_working_day"])
        self.assertFalse(days_map["2026-12-06"]["is_working_day"])  # Sunday non-working

        # Removing tutor2 revokes future access without deleting review history
        TutorBatchAssignment.objects.filter(tutor=self.tutor2, batch=self.batch1).update(is_active=False)
        t2_client = self.auth_client("tutor2@csl.local")
        self.assertEqual(t2_client.get(f"/api/tutor/students/{self.student1.id}/").status_code, status.HTTP_404_NOT_FOUND)

    def test_late_submission_for_past_assigned_problem(self):
        from apps.coding.models import BatchProblem, StudentProblemAssignment

        stu_client = self.auth_client("student1@csl.local")
        past_date = date(2026, 12, 1)  # Tuesday (earlier than fixed_now Dec 2)
        bp = BatchProblem.objects.create(
            batch=self.batch1,
            platform=CodingSubmission.Platform.LEETCODE,
            problem_url="https://leetcode.com/problems/two-sum/",
            imported_by=self.tutor1,
        )
        assign = StudentProblemAssignment.objects.create(
            student=self.student1,
            batch=self.batch1,
            batch_problem=bp,
            platform=CodingSubmission.Platform.LEETCODE,
            scheduled_date=past_date,
            slot_number=1,
        )

        with patch("django.utils.timezone.now", return_value=self.fixed_now):
            # Unassigned past slot is still rejected
            unassigned_res = stu_client.post(
                "/api/student/coding/submit/",
                {
                    "date": past_date.isoformat(),
                    "platform": "HACKERRANK",
                    "slot_number": 1,
                    "submission_url": "https://www.hackerrank.com/challenges/solve-me-first/problem",
                },
                format="json",
            )
            self.assertEqual(unassigned_res.status_code, status.HTTP_400_BAD_REQUEST)

            # Assigned past problem can be completed late
            late_res = stu_client.post(
                "/api/student/coding/submit/",
                {
                    "date": past_date.isoformat(),
                    "platform": "LEETCODE",
                    "slot_number": 1,
                    "submission_url": "https://leetcode.com/problems/two-sum/submissions/1/",
                },
                format="json",
            )
            self.assertEqual(late_res.status_code, status.HTTP_201_CREATED, late_res.data)
            self.assertEqual(late_res.data["date"], past_date.isoformat())
            self.assertEqual(late_res.data["status"], CodingSubmission.Status.PENDING_REVIEW)

            sub = CodingSubmission.objects.get(id=late_res.data["id"])
            self.assertEqual(sub.student_assignment_id, assign.id)
            self.assertEqual(sub.date, past_date)
            self.assertEqual(sub.submitted_at, self.fixed_now)

    def test_bulk_approve_coding_submissions_partial_failures_and_audit(self):
        from apps.audit.models import AuditLog

        t1_client = self.auth_client("tutor1@csl.local")
        stu_client = self.auth_client("student1@csl.local")

        # Create pending, already-verified, and rejected submissions
        pending1 = CodingSubmission.objects.create(
            student=self.student1,
            batch=self.batch1,
            date=date(2026, 12, 2),
            platform="LEETCODE",
            slot_number=1,
            submission_url="https://leetcode.com/problems/two-sum/",
            submitted_at=self.fixed_now,
            status=CodingSubmission.Status.PENDING_REVIEW,
        )
        pending2 = CodingSubmission.objects.create(
            student=self.student1,
            batch=self.batch1,
            date=date(2026, 12, 2),
            platform="HACKERRANK",
            slot_number=1,
            submission_url="https://www.hackerrank.com/challenges/solve-me-first/problem",
            submitted_at=self.fixed_now,
            status=CodingSubmission.Status.PENDING_REVIEW,
        )
        already_verified = CodingSubmission.objects.create(
            student=self.student1,
            batch=self.batch1,
            date=date(2026, 12, 2),
            platform="LEETCODE",
            slot_number=2,
            submission_url="https://leetcode.com/problems/3sum/",
            submitted_at=self.fixed_now,
            status=CodingSubmission.Status.VERIFIED,
            verified_by=self.tutor1,
            verified_at=self.fixed_now,
        )
        rejected = CodingSubmission.objects.create(
            student=self.student1,
            batch=self.batch1,
            date=date(2026, 12, 2),
            platform="LEETCODE",
            slot_number=3,
            submission_url="https://leetcode.com/problems/4sum/",
            submitted_at=self.fixed_now,
            status=CodingSubmission.Status.CHANGES_REQUESTED,
        )

        # Student cannot invoke bulk approve
        self.assertEqual(
            stu_client.post(
                "/api/tutor/coding/submissions/bulk-approve/",
                {"submission_ids": [str(pending1.id)]},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Unassigned tutor cannot approve batch1 submissions
        TutorBatchAssignment.objects.filter(tutor=self.tutor2, batch=self.batch1).update(is_active=False)
        t2_client = self.auth_client("tutor2@csl.local")
        unauth_res = t2_client.post(
            "/api/tutor/coding/submissions/bulk-approve/",
            {"submission_ids": [str(pending1.id)]},
            format="json",
        )
        self.assertEqual(unauth_res.status_code, status.HTTP_200_OK)
        self.assertEqual(unauth_res.data["approved_count"], 0)
        self.assertEqual(unauth_res.data["failed_count"], 1)

        # Partial failures: duplicates, already verified, rejected, invalid UUID, missing UUID
        missing_uuid = "00000000-0000-0000-0000-000000000000"
        res = t1_client.post(
            "/api/tutor/coding/submissions/bulk-approve/",
            {
                "submission_ids": [
                    str(pending1.id),
                    str(pending1.id),  # duplicate
                    str(pending2.id),
                    str(already_verified.id),
                    str(rejected.id),
                    "not-a-uuid",
                    missing_uuid,
                ]
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        self.assertEqual(res.data["approved_count"], 2)
        self.assertEqual(res.data["skipped_count"], 1)
        self.assertEqual(res.data["failed_count"], 3)

        pending1.refresh_from_db()
        pending2.refresh_from_db()
        rejected.refresh_from_db()
        self.assertEqual(pending1.status, CodingSubmission.Status.VERIFIED)
        self.assertEqual(pending2.status, CodingSubmission.Status.VERIFIED)
        self.assertEqual(rejected.status, CodingSubmission.Status.CHANGES_REQUESTED)
        self.assertEqual(pending1.review_history.count(), 1)
        self.assertTrue(
            AuditLog.objects.filter(
                action="CODING_SUBMISSION_VERIFIED",
                target_id=str(pending1.id),
            ).exists()
        )

    def test_bulk_approve_select_all_matching_cross_batch_and_filters(self):
        from apps.organisations.models import Batch

        t1_client = self.auth_client("tutor1@csl.local")
        batch2 = Batch.objects.create(
            college=self.college1,
            name="Batch Two",
            code="CSL-B2",
            is_active=True,
            lifecycle_status=Batch.LifecycleStatus.ACTIVE,
        )
        TutorBatchAssignment.objects.create(tutor=self.tutor1, batch=batch2, assigned_by=self.superuser, is_active=True)

        # Batch1 LC pending, Batch2 HR pending
        s1 = CodingSubmission.objects.create(
            student=self.student1,
            batch=self.batch1,
            date=date(2026, 12, 2),
            platform="LEETCODE",
            slot_number=1,
            submission_url="https://leetcode.com/problems/two-sum/",
            submitted_at=self.fixed_now,
            status=CodingSubmission.Status.PENDING_REVIEW,
        )
        s2 = CodingSubmission.objects.create(
            student=self.student1,
            batch=batch2,
            date=date(2026, 12, 2),
            platform="HACKERRANK",
            slot_number=1,
            submission_url="https://www.hackerrank.com/challenges/solve-me-first/problem",
            submitted_at=self.fixed_now,
            status=CodingSubmission.Status.PENDING_REVIEW,
        )

        # Unassigned batch filter returns 403
        unauth_batch = Batch.objects.create(
            college=self.college1,
            name="Other Batch",
            code="CSL-OTHER",
            is_active=True,
            lifecycle_status=Batch.LifecycleStatus.ACTIVE,
        )
        bad = t1_client.post(
            "/api/tutor/coding/submissions/bulk-approve/",
            {"select_all_matching": True, "filters": {"batch": str(unauth_batch.id)}},
            format="json",
        )
        self.assertEqual(bad.status_code, status.HTTP_403_FORBIDDEN)

        # Platform filter approves only matching LC submission across batches
        res_lc = t1_client.post(
            "/api/tutor/coding/submissions/bulk-approve/",
            {"select_all_matching": True, "filters": {"platform": "LEETCODE"}},
            format="json",
        )
        self.assertEqual(res_lc.status_code, status.HTTP_200_OK, res_lc.data)
        self.assertEqual(res_lc.data["approved_count"], 1)
        s1.refresh_from_db()
        s2.refresh_from_db()
        self.assertEqual(s1.status, CodingSubmission.Status.VERIFIED)
        self.assertEqual(s2.status, CodingSubmission.Status.PENDING_REVIEW)

        # Empty filters approves remaining pending submission in Batch 2
        res_all = t1_client.post(
            "/api/tutor/coding/submissions/bulk-approve/",
            {"select_all_matching": True, "filters": {}},
            format="json",
        )
        self.assertEqual(res_all.status_code, status.HTTP_200_OK, res_all.data)
        self.assertEqual(res_all.data["approved_count"], 1)
        s2.refresh_from_db()
        self.assertEqual(s2.status, CodingSubmission.Status.VERIFIED)
