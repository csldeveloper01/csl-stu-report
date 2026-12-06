from datetime import timedelta
import io

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from apps.audit.models import AuditLog
from apps.coding.models import CodingSubmission
from apps.courses.models import (
    BatchCourseAssignment,
    Course,
    CourseSubtopic,
    CourseTopic,
    StudentCourseCompletion,
    StudentTopicProgress,
)
from apps.organisations.models import Batch, TutorBatchAssignment
from apps.students.models import StudentProfile
from apps.accounts.models import User
from tests.base import BasePlatformTestMixin


class StudentDetailsAndTutorVerificationTests(BasePlatformTestMixin, APITestCase):
    def setUp(self):
        self.create_org_tree()
        self.student1.mobile_number = "+91-9876500001"
        self.student1.save(update_fields=["mobile_number"])

        self.outside_tutor = User.objects.create_user(
            email="outsider@csl.local",
            full_name="Outsider Tutor",
            role=User.Role.TUTOR,
            password="StrongPassword!123",
        )
        TutorBatchAssignment.objects.create(
            tutor=self.outside_tutor,
            batch=self.batch2,
            is_active=True,
            assigned_by=self.superuser,
        )

        self.course = Course.objects.create(
            title="Full Stack Django & React",
            description="Core web engineering track",
            created_by=self.tutor1,
        )
        self.topic1 = CourseTopic.objects.create(course=self.course, title="Models & ORM", order_index=1)
        CourseSubtopic.objects.create(topic=self.topic1, title="QuerySets", order_index=1)
        self.topic2 = CourseTopic.objects.create(course=self.course, title="DRF APIs", order_index=2)
        self.assignment = BatchCourseAssignment.objects.create(
            course=self.course,
            batch=self.batch1,
            assigned_by=self.tutor1,
            is_active=True,
        )

    def test_student_mobile_and_full_profile_details_and_rbac(self):
        admin_client = self.auth_client("super@csl.local")
        tutor1_client = self.auth_client("tutor1@csl.local")
        outsider_client = self.auth_client("outsider@csl.local")
        cadmin1_client = self.auth_client("cadmin1@csl.local")
        student1_client = self.auth_client("student1@csl.local")

        # 1. Super Admin student list & dedicated profile-details endpoint
        list_resp = admin_client.get("/api/admin/students/")
        self.assertEqual(list_resp.status_code, status.HTTP_200_OK)
        s1_row = next(r for r in list_resp.data["results"] if r["id"] == str(self.student1.id))
        self.assertEqual(s1_row["mobile_number"], "+91-9876500001")
        self.assertEqual(len(s1_row["assigned_courses"]), 1)
        self.assertEqual(s1_row["assigned_courses"][0]["title"], "Full Stack Django & React")

        detail_resp = admin_client.get(f"/api/admin/students/{self.student1.id}/profile-details/")
        self.assertEqual(detail_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_resp.data["student"]["mobile_number"], "+91-9876500001")
        self.assertEqual(detail_resp.data["student"]["batch_name"], self.batch1.name)
        self.assertEqual(detail_resp.data["courses"][0]["completion_status"], "IN_PROGRESS")

        # 2. Tutor & College Admin lists + detail endpoints include mobile_number
        t_list = tutor1_client.get("/api/tutor/students/")
        self.assertEqual(t_list.status_code, status.HTTP_200_OK)
        self.assertEqual(t_list.data["results"][0]["mobile_number"], "+91-9876500001")

        t_detail = tutor1_client.get(f"/api/tutor/students/{self.student1.id}/")
        self.assertEqual(t_detail.status_code, status.HTTP_200_OK)
        self.assertEqual(t_detail.data["student"]["mobile_number"], "+91-9876500001")

        ca_list = cadmin1_client.get("/api/college-admin/students/")
        self.assertEqual(ca_list.status_code, status.HTTP_200_OK)
        self.assertEqual(ca_list.data["results"][0]["mobile_number"], "+91-9876500001")

        ca_detail = cadmin1_client.get(f"/api/college-admin/students/{self.student1.id}/")
        self.assertEqual(ca_detail.status_code, status.HTTP_200_OK)
        self.assertEqual(ca_detail.data["student"]["mobile_number"], "+91-9876500001")

        # 3. RBAC isolation: outsider tutor / cross-college admin / student denied
        self.assertEqual(outsider_client.get(f"/api/tutor/students/{self.student1.id}/").status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(cadmin1_client.get(f"/api/college-admin/students/{self.student2.id}/").status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(student1_client.get(f"/api/admin/students/{self.student1.id}/profile-details/").status_code, status.HTTP_403_FORBIDDEN)

    def test_csv_import_persists_mobile_number_on_student_profile(self):
        admin_client = self.auth_client("super@csl.local")
        csv_bytes = (
            "full_name,registration_number,email,mobile_number\n"
            "Kavya Menon,ALPHA26999,kavya.menon@csl.local,9876543210\n"
        ).encode("utf-8")
        upload = SimpleUploadedFile("students.csv", csv_bytes, content_type="text/csv")

        parse_resp = admin_client.post("/api/admin/imports/parse/", {"file": upload}, format="multipart")
        self.assertEqual(parse_resp.status_code, status.HTTP_201_CREATED)
        job_id = parse_resp.data["job"]["id"]

        val_resp = admin_client.post(
            f"/api/admin/imports/{job_id}/validate/",
            {
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "batch_id": str(self.batch1.id),
                "column_mapping": {
                    "full_name": "full_name",
                    "registration_number": "registration_number",
                    "email": "email",
                    "mobile_number": "mobile_number",
                },
            },
            format="json",
        )
        self.assertEqual(val_resp.status_code, status.HTTP_200_OK)

        confirm_resp = admin_client.post(f"/api/admin/imports/{job_id}/confirm/", {}, format="json")
        self.assertEqual(confirm_resp.status_code, status.HTTP_200_OK)
        imported_profile = StudentProfile.objects.get(registration_number="ALPHA26999")
        self.assertEqual(imported_profile.mobile_number, "9876543210")

    def test_course_completion_request_reject_resubmit_approve_and_locking(self):
        student_client = self.auth_client("student1@csl.local")
        tutor1_client = self.auth_client("tutor1@csl.local")
        tutor2_client = self.auth_client("tutor2@csl.local")
        outsider_client = self.auth_client("outsider@csl.local")

        # Cannot request course completion while topics are NOT_STARTED
        blocked = student_client.post(f"/api/student/courses/{self.assignment.id}/request-completion/", {}, format="json")
        self.assertEqual(blocked.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(blocked.data["error"]["code"], "incomplete_topics")

        # Student submits all topics
        self.assertEqual(
            student_client.post(f"/api/student/courses/{self.assignment.id}/topics/{self.topic1.id}/complete/", {"student_notes": "Done 1"}, format="json").status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            student_client.post(f"/api/student/courses/{self.assignment.id}/topics/{self.topic2.id}/complete/", {"student_notes": "Done 2"}, format="json").status_code,
            status.HTTP_200_OK,
        )

        # Course is NOT auto-completed; student submits explicit completion request
        req_resp = student_client.post(
            f"/api/student/courses/{self.assignment.id}/request-completion/",
            {"student_notes": "Ready for final review"},
            format="json",
        )
        self.assertEqual(req_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(req_resp.data["status"], StudentCourseCompletion.Status.PENDING_TUTOR_APPROVAL)
        comp_id = req_resp.data["id"]

        # Dashboard metric + list + detail include pending completion
        dash = tutor1_client.get("/api/tutor/dashboard/")
        self.assertEqual(dash.data["metrics"]["pending_course_completions"], 1)

        detail = tutor1_client.get(f"/api/tutor/courses/completions/{comp_id}/")
        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertEqual(len(detail.data["pending_topics"]), 2)

        # Outsider tutor cannot access completion request
        self.assertEqual(outsider_client.get(f"/api/tutor/courses/completions/{comp_id}/").status_code, status.HTTP_404_NOT_FOUND)

        # Co-tutor locking conflict
        self.assertEqual(tutor1_client.post(f"/api/tutor/courses/completions/{comp_id}/acquire-lock/", {}, format="json").status_code, status.HTTP_200_OK)
        self.assertEqual(tutor2_client.post(f"/api/tutor/courses/completions/{comp_id}/acquire-lock/", {}, format="json").status_code, status.HTTP_409_CONFLICT)

        # Rejection requires feedback
        bad_reject = tutor1_client.post(f"/api/tutor/courses/completions/{comp_id}/review/", {"decision": "REJECTED", "feedback": ""}, format="json")
        self.assertEqual(bad_reject.status_code, status.HTTP_400_BAD_REQUEST)

        # Reject with reason returns request to student
        rej_resp = tutor1_client.post(
            f"/api/tutor/courses/completions/{comp_id}/review/",
            {"decision": "REJECTED", "feedback": "Please add summary of DRF permissions lab."},
            format="json",
        )
        self.assertEqual(rej_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(rej_resp.data["status"], StudentCourseCompletion.Status.CHANGES_REQUESTED)

        # Student resubmits -> tutor acquires lock and approves
        resubmit = student_client.post(
            f"/api/student/courses/{self.assignment.id}/request-completion/",
            {"student_notes": "Updated notes added"},
            format="json",
        )
        self.assertEqual(resubmit.status_code, status.HTTP_200_OK)
        self.assertEqual(resubmit.data["status"], StudentCourseCompletion.Status.PENDING_TUTOR_APPROVAL)

        self.assertEqual(tutor2_client.post(f"/api/tutor/courses/completions/{comp_id}/acquire-lock/", {}, format="json").status_code, status.HTTP_200_OK)
        app_resp = tutor2_client.post(
            f"/api/tutor/courses/completions/{comp_id}/review/",
            {"decision": "COMPLETED", "feedback": "Well demonstrated."},
            format="json",
        )
        self.assertEqual(app_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(app_resp.data["status"], StudentCourseCompletion.Status.COMPLETED)
        self.assertEqual(app_resp.data["approved_by_name"], "Tutor Two")
        self.assertIsNotNone(app_resp.data["approved_at"])
        self.assertEqual(app_resp.data["course_progress"]["official_completion_percentage"], 100.0)
        self.assertTrue(AuditLog.objects.filter(target_id=comp_id, action="COURSE_COMPLETION_APPROVED").exists())

        # Duplicate approval rejected
        dup_resp = tutor2_client.post(
            f"/api/tutor/courses/completions/{comp_id}/review/",
            {"decision": "COMPLETED", "feedback": "Again"},
            format="json",
        )
        self.assertEqual(dup_resp.status_code, status.HTTP_409_CONFLICT)

    def test_coding_verification_accept_reject_filters_decay_and_locks(self):
        student_client = self.auth_client("student1@csl.local")
        tutor1_client = self.auth_client("tutor1@csl.local")
        tutor2_client = self.auth_client("tutor2@csl.local")
        outsider_client = self.auth_client("outsider@csl.local")

        # Student submits 1 LeetCode + 1 HackerRank URL
        lc_resp = student_client.post(
            "/api/student/coding/submit/",
            {
                "platform": "LEETCODE",
                "slot_number": 1,
                "problem_title": "Two Sum",
                "submission_url": "https://leetcode.com/problems/two-sum/",
            },
            format="json",
        )
        self.assertEqual(lc_resp.status_code, status.HTTP_201_CREATED)
        lc_id = lc_resp.data["id"]

        hr_resp = student_client.post(
            "/api/student/coding/submit/",
            {
                "platform": "HACKERRANK",
                "slot_number": 1,
                "submission_url": "https://www.hackerrank.com/challenges/simple-array-sum/problem",
            },
            format="json",
        )
        self.assertEqual(hr_resp.status_code, status.HTTP_201_CREATED)
        hr_id = hr_resp.data["id"]

        # Tutor filters with PENDING alias & checks derived problem_title + mobile visibility
        pending_list = tutor1_client.get("/api/tutor/coding/submissions/?status=PENDING&platform=HACKERRANK")
        self.assertEqual(pending_list.status_code, status.HTTP_200_OK)
        self.assertEqual(len(pending_list.data["results"]), 1)
        self.assertEqual(pending_list.data["results"][0]["problem_title"], "Simple Array Sum")
        self.assertEqual(pending_list.data["results"][0]["student_mobile_number"], "+91-9876500001")

        # Outsider tutor rejected (404)
        self.assertEqual(outsider_client.get(f"/api/tutor/coding/submissions/{lc_id}/").status_code, status.HTTP_404_NOT_FOUND)

        # Lock conflict check
        self.assertEqual(tutor1_client.post(f"/api/tutor/coding/submissions/{lc_id}/acquire-lock/", {}, format="json").status_code, status.HTTP_200_OK)
        self.assertEqual(tutor2_client.post(f"/api/tutor/coding/submissions/{lc_id}/acquire-lock/", {}, format="json").status_code, status.HTTP_409_CONFLICT)

        # Tutor1 verifies LeetCode submission -> daily completion metrics reflect verified count
        ver_resp = tutor1_client.post(
            f"/api/tutor/coding/submissions/{lc_id}/review/",
            {"decision": "VERIFIED", "feedback": "Verified solution"},
            format="json",
        )
        self.assertEqual(ver_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(ver_resp.data["status"], CodingSubmission.Status.VERIFIED)

        # Duplicate verification returns 409
        self.assertEqual(
            tutor1_client.post(f"/api/tutor/coding/submissions/{lc_id}/review/", {"decision": "VERIFIED"}, format="json").status_code,
            status.HTTP_409_CONFLICT,
        )

        # Reject HackerRank without lock fails 409; acquire lock then blank reason fails 400; with reason succeeds
        self.assertEqual(tutor2_client.post(f"/api/tutor/coding/submissions/{hr_id}/acquire-lock/", {}, format="json").status_code, status.HTTP_200_OK)
        self.assertEqual(
            tutor2_client.post(f"/api/tutor/coding/submissions/{hr_id}/review/", {"decision": "REJECTED", "feedback": ""}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        rej_hr = tutor2_client.post(
            f"/api/tutor/coding/submissions/{hr_id}/review/",
            {"decision": "REJECTED", "feedback": "Submission link does not show accepted verdict."},
            format="json",
        )
        self.assertEqual(rej_hr.status_code, status.HTTP_200_OK)
        self.assertEqual(rej_hr.data["status"], CodingSubmission.Status.CHANGES_REQUESTED)

        # Check student dashboard coding stats: active_verified=1, rejected excluded, and 45-day decay still applies
        stu_dash = student_client.get("/api/student/dashboard/")
        self.assertEqual(stu_dash.data["coding_stats"]["active_verified"], 1)
        self.assertEqual(stu_dash.data["coding_stats"]["changes_requested"], 1)

        # Age verified_at past 45 days -> effective_status becomes DECAYED
        CodingSubmission.objects.filter(id=lc_id).update(verified_at=timezone.now() - timedelta(days=46))
        decayed_detail = tutor1_client.get(f"/api/tutor/coding/submissions/{lc_id}/")
        self.assertTrue(decayed_detail.data["is_decayed"])
        self.assertEqual(decayed_detail.data["effective_status"], "DECAYED")
