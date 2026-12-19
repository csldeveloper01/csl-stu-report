from datetime import date, timedelta
from unittest.mock import MagicMock, patch

from botocore.exceptions import ClientError
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.attendance.models import AttendancePhotoEvidence, TutorAttendanceSubmission
from apps.organisations.models import Batch, College, Department, TutorBatchAssignment

User = get_user_model()

VALID_JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 64
VALID_PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


@override_settings(
    NEON_STORAGE_ENDPOINT_URL="https://storage.neon.tech",
    NEON_STORAGE_ACCESS_KEY_ID="test-key",
    NEON_STORAGE_SECRET_ACCESS_KEY="test-secret",
    NEON_STORAGE_BUCKET_NAME="csl-private-attendance",
    NEON_STORAGE_REGION="auto",
)
class AttendancePhotoStorageAndRetentionTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.superuser = User.objects.create_user(
            email="su_photo@csl.test",
            password="StrongPassword123!",
            full_name="Super Admin",
            role=User.Role.SUPERUSER,
            onboarding_status=User.OnboardingStatus.ACTIVE,
            is_active=True,
        )
        self.tutor = User.objects.create_user(
            email="tutor_photo@csl.test",
            password="StrongPassword123!",
            full_name="Tutor Photo",
            role=User.Role.TUTOR,
            onboarding_status=User.OnboardingStatus.ACTIVE,
            is_active=True,
        )
        self.other_tutor = User.objects.create_user(
            email="other_tutor@csl.test",
            password="StrongPassword123!",
            full_name="Other Tutor",
            role=User.Role.TUTOR,
            onboarding_status=User.OnboardingStatus.ACTIVE,
            is_active=True,
        )
        self.college = College.objects.create(name="Photo College", code="PC01", is_active=True)
        self.dept = Department.objects.create(college=self.college, name="CSE", code="CSE", is_active=True)
        self.batch = Batch.objects.create(
            college=self.college,
            name="Photo Batch",
            code="PB01",
            lifecycle_status=Batch.LifecycleStatus.ACTIVE,
            is_active=True,
        )
        self.batch.departments.add(self.dept)
        TutorBatchAssignment.objects.create(
            tutor=self.tutor,
            batch=self.batch,
            is_active=True,
            assigned_by=self.superuser,
        )

    @patch("apps.attendance.storage.boto3.client")
    def test_upload_submit_presigned_url_and_manual_review_flow(self, mock_boto_client):
        s3 = MagicMock()
        s3.generate_presigned_url.return_value = "https://storage.neon.tech/csl-private-attendance/signed-url"
        mock_boto_client.return_value = s3

        # Unauthorized tutor cannot upload for unassigned batch
        self.client.force_authenticate(user=self.other_tutor)
        bad_batch = self.client.post(
            "/api/tutor/attendance/photo-upload/",
            {
                "batch_id": str(self.batch.id),
                "photo": SimpleUploadedFile("selfie.jpg", VALID_JPEG_BYTES, content_type="image/jpeg"),
            },
            format="multipart",
        )
        self.assertEqual(bad_batch.status_code, 403)

        # Invalid magic-byte file rejected
        self.client.force_authenticate(user=self.tutor)
        fake_img = self.client.post(
            "/api/tutor/attendance/photo-upload/",
            {
                "batch_id": str(self.batch.id),
                "photo": SimpleUploadedFile("fake.jpg", b"NOT_AN_IMAGE", content_type="image/jpeg"),
            },
            format="multipart",
        )
        self.assertEqual(fake_img.status_code, 400)

        # Valid JPEG upload succeeds and sets 36h expiration
        up = self.client.post(
            "/api/tutor/attendance/photo-upload/",
            {
                "batch_id": str(self.batch.id),
                "date": "2026-12-18",
                "photo": SimpleUploadedFile("../evil path/selfie.jpg", VALID_JPEG_BYTES, content_type="image/jpeg"),
            },
            format="multipart",
        )
        self.assertEqual(up.status_code, 201, up.data)
        s3.put_object.assert_called_once()
        ev = AttendancePhotoEvidence.objects.get(id=up.data["id"])
        self.assertEqual(ev.content_type, "image/jpeg")
        self.assertNotIn("..", ev.object_key)
        self.assertEqual(ev.expires_at - ev.uploaded_at, timedelta(hours=36))

        # Submit tutor attendance for today
        from apps.organisations.lifecycle import get_batch_today

        today_str = get_batch_today(self.batch).isoformat()
        sub_res = self.client.post(
            "/api/tutor/attendance/submissions/",
            {
                "batch_id": str(self.batch.id),
                "date": today_str,
                "session_type": "MORNING",
                "activity_plan": "Conducted dynamic programming lab",
                "photo_evidence_id": str(ev.id),
            },
            format="json",
        )
        self.assertEqual(sub_res.status_code, 201, sub_res.data)
        self.assertEqual(sub_res.data["status"], "PENDING_VERIFICATION")
        sub_id = sub_res.data["id"]

        # Tutor cannot access Super Admin review or photo URL endpoint
        self.assertEqual(self.client.get(f"/api/admin/attendance/tutor-submissions/{sub_id}/photo/").status_code, 403)
        self.assertEqual(
            self.client.post(f"/api/admin/attendance/tutor-submissions/{sub_id}/review/", {"decision": "APPROVED"}).status_code,
            403,
        )

        # Super Admin gets short-lived presigned URL and approves
        self.client.force_authenticate(user=self.superuser)
        photo_url_res = self.client.get(f"/api/admin/attendance/tutor-submissions/{sub_id}/photo/")
        self.assertEqual(photo_url_res.status_code, 200)
        self.assertIn("url", photo_url_res.data)
        self.assertEqual(photo_url_res.data["expires_in_seconds"], 300)

        # Reject without reason fails
        bad_rej = self.client.post(
            f"/api/admin/attendance/tutor-submissions/{sub_id}/review/",
            {"decision": "REJECTED", "reason": ""},
            format="json",
        )
        self.assertEqual(bad_rej.status_code, 400)

        # Approve succeeds
        ok_app = self.client.post(
            f"/api/admin/attendance/tutor-submissions/{sub_id}/review/",
            {"decision": "APPROVED", "reason": "Verified"},
            format="json",
        )
        self.assertEqual(ok_app.status_code, 200)
        self.assertEqual(ok_app.data["status"], "APPROVED")

    @patch("apps.attendance.storage.boto3.client")
    def test_storage_outage_returns_503_and_does_not_create_db_row(self, mock_boto_client):
        s3 = MagicMock()
        s3.put_object.side_effect = ClientError({"Error": {"Code": "ServiceUnavailable", "Message": "Down"}}, "PutObject")
        mock_boto_client.return_value = s3

        self.client.force_authenticate(user=self.tutor)
        res = self.client.post(
            "/api/tutor/attendance/photo-upload/",
            {
                "batch_id": str(self.batch.id),
                "photo": SimpleUploadedFile("pic.png", VALID_PNG_BYTES, content_type="image/png"),
            },
            format="multipart",
        )
        self.assertEqual(res.status_code, 503)
        self.assertEqual(AttendancePhotoEvidence.objects.count(), 0)

    @patch("apps.attendance.storage.boto3.client")
    def test_36_hour_expiration_blocks_access_and_cleanup_deletes_physically(self, mock_boto_client):
        s3 = MagicMock()
        mock_boto_client.return_value = s3

        past_upload = timezone.now() - timedelta(hours=37)
        ev = AttendancePhotoEvidence.objects.create(
            object_key="attendance-photos/t/2026-12-16/abc.jpg",
            bucket_name="csl-private-attendance",
            original_filename="abc.jpg",
            content_type="image/jpeg",
            file_size=len(VALID_JPEG_BYTES),
            uploaded_by=self.tutor,
            uploaded_at=past_upload,
            expires_at=past_upload + timedelta(hours=36),
        )
        sub = TutorAttendanceSubmission.objects.create(
            tutor=self.tutor,
            batch=self.batch,
            date=date(2026, 12, 16),
            session_type="MORNING",
            activity_plan="Reviewed coding problems",
            photo_evidence=ev,
            status=TutorAttendanceSubmission.Status.APPROVED,
            reviewed_by=self.superuser,
            reviewed_at=past_upload + timedelta(hours=2),
        )

        # Even before cleanup runs, Super Admin cannot view expired photo (410 Gone)
        self.client.force_authenticate(user=self.superuser)
        res = self.client.get(f"/api/admin/attendance/tutor-submissions/{sub.id}/photo/")
        self.assertEqual(res.status_code, 410)

        # Simulated failed deletion increments attempts & retries safely on next run
        s3.delete_object.side_effect = ClientError({"Error": {"Code": "InternalError", "Message": "Retry"}}, "DeleteObject")
        call_command("cleanup_expired_attendance_photos")
        ev.refresh_from_db()
        self.assertEqual(ev.deletion_status, AttendancePhotoEvidence.DeletionStatus.FAILED)
        self.assertEqual(ev.deletion_attempts, 1)

        # Next run succeeds -> marks DELETED, keeps TutorAttendanceSubmission APPROVED intact
        s3.delete_object.side_effect = None
        call_command("cleanup_expired_attendance_photos")
        ev.refresh_from_db()
        sub.refresh_from_db()
        self.assertEqual(ev.deletion_status, AttendancePhotoEvidence.DeletionStatus.DELETED)
        self.assertIsNotNone(ev.deleted_at)
        self.assertEqual(sub.status, TutorAttendanceSubmission.Status.APPROVED)

        # Repeated cleanup is idempotent (no additional delete_object call)
        s3.delete_object.reset_mock()
        call_command("cleanup_expired_attendance_photos")
        s3.delete_object.assert_not_called()

    @patch("apps.attendance.storage.boto3.client")
    def test_date_lock_and_curriculum_daily_plan_to_student_dashboard(self, mock_boto_client):
        from apps.courses.models import BatchCourseAssignment, Course, CourseSubtopic, CourseTopic, StudentTopicProgress
        from apps.organisations.lifecycle import get_batch_today
        from apps.students.models import StudentProfile

        s3 = MagicMock()
        mock_boto_client.return_value = s3

        course = Course.objects.create(title="Full Stack", created_by=self.tutor)
        t1 = CourseTopic.objects.create(course=course, title="Backend", order_index=1)
        t2 = CourseTopic.objects.create(course=course, title="Frontend", order_index=2)
        st1 = CourseSubtopic.objects.create(topic=t1, title="Django Views", order_index=1)
        st2 = CourseSubtopic.objects.create(topic=t2, title="React Hooks", order_index=1)
        BatchCourseAssignment.objects.create(course=course, batch=self.batch, assigned_by=self.tutor, is_active=True)

        other_course = Course.objects.create(title="Unassigned Course", created_by=self.tutor)
        other_topic = CourseTopic.objects.create(course=other_course, title="Other", order_index=1)
        other_st = CourseSubtopic.objects.create(topic=other_topic, title="Other Sub", order_index=1)

        stu_user = User.objects.create_user(
            email="stu_plan@csl.test",
            password="StrongPassword123!",
            full_name="Plan Student",
            role=User.Role.STUDENT,
            onboarding_status=User.OnboardingStatus.ACTIVE,
            is_active=True,
        )
        StudentProfile.objects.create(
            user=stu_user,
            batch=self.batch,
            department=self.dept,
            registration_number="PLAN001",
        )

        self.client.force_authenticate(user=self.tutor)
        up = self.client.post(
            "/api/tutor/attendance/photo-upload/",
            {"batch_id": str(self.batch.id), "photo": SimpleUploadedFile("p.jpg", VALID_JPEG_BYTES, content_type="image/jpeg")},
            format="multipart",
        )
        ev_id = up.data["id"]
        today = get_batch_today(self.batch)

        # Backdated & future dates rejected
        for bad_date in (today - timedelta(days=1), today + timedelta(days=1)):
            bad_res = self.client.post(
                "/api/tutor/attendance/submissions/",
                {
                    "batch_id": str(self.batch.id),
                    "date": bad_date.isoformat(),
                    "session_type": "MORNING",
                    "activity_description": "Test",
                    "photo_evidence_id": ev_id,
                },
                format="json",
            )
            self.assertEqual(bad_res.status_code, 400)

        # Invalid subtopic from another course rejected
        bad_sub = self.client.post(
            "/api/tutor/attendance/submissions/",
            {
                "batch_id": str(self.batch.id),
                "date": today.isoformat(),
                "session_type": "MORNING",
                "course_id": str(course.id),
                "subtopic_ids": [str(other_st.id)],
                "photo_evidence_id": ev_id,
            },
            format="json",
        )
        self.assertEqual(bad_sub.status_code, 400)

        # Valid submission with subtopics from different parent topics
        ok = self.client.post(
            "/api/tutor/attendance/submissions/",
            {
                "batch_id": str(self.batch.id),
                "date": today.isoformat(),
                "session_type": "MORNING",
                "course_id": str(course.id),
                "subtopic_ids": [str(st1.id), str(st2.id), str(st1.id)],
                "assessment_work": "Quiz 1",
                "photo_evidence_id": ev_id,
            },
            format="json",
        )
        self.assertEqual(ok.status_code, 201, ok.data)
        self.assertEqual(len(ok.data["subtopics"]), 2)

        # Duplicate submission rejected (409)
        dup = self.client.post(
            "/api/tutor/attendance/submissions/",
            {
                "batch_id": str(self.batch.id),
                "date": today.isoformat(),
                "session_type": "MORNING",
                "activity_description": "Dup",
                "photo_evidence_id": ev_id,
            },
            format="json",
        )
        self.assertEqual(dup.status_code, 409)

        # Student dashboard shows todays_topics without auto-completing any topic
        self.assertEqual(StudentTopicProgress.objects.count(), 0)
        self.client.force_authenticate(user=stu_user)
        dash = self.client.get("/api/student/dashboard/")
        self.assertEqual(dash.status_code, 200)
        self.assertIsNotNone(dash.data["todays_topics"])
        self.assertEqual(dash.data["todays_topics"]["course_name"], "Full Stack")
        self.assertEqual(len(dash.data["todays_topics"]["subtopics"]), 2)

    @patch("apps.attendance.storage.boto3.client")
    def test_no_batch_and_sessionless_submission(self, mock_boto_client):
        mock_boto_client.return_value = MagicMock()
        from apps.attendance.services import get_batch_today
        from apps.courses.models import Course

        course = Course.objects.create(title="No Batch Course", created_by=self.tutor)
        self.client.force_authenticate(user=self.tutor)
        up = self.client.post(
            "/api/tutor/attendance/photo-upload/",
            {"photo": SimpleUploadedFile("nb.jpg", VALID_JPEG_BYTES, content_type="image/jpeg")},
            format="multipart",
        )
        self.assertEqual(up.status_code, 201, up.data)
        ev_id = up.data["id"]
        today = get_batch_today(None)

        # Reject course_id when batch_id is null
        bad = self.client.post(
            "/api/tutor/attendance/submissions/",
            {
                "batch_id": None,
                "date": today.isoformat(),
                "course_id": str(course.id),
                "photo_evidence_id": ev_id,
            },
            format="json",
        )
        self.assertEqual(bad.status_code, 400)

        # Valid No Batch + sessionless submission
        ok = self.client.post(
            "/api/tutor/attendance/submissions/",
            {
                "batch_id": None,
                "date": today.isoformat(),
                "assessment_work": "General Review",
                "activity_description": "No batch day",
                "photo_evidence_id": ev_id,
            },
            format="json",
        )
        self.assertEqual(ok.status_code, 201, ok.data)
        self.assertIsNone(ok.data["batch_id"])
        self.assertEqual(ok.data["batch_name"], "No Batch")

        # Duplicate No Batch submission on same date is rejected (409)
        dup = self.client.post(
            "/api/tutor/attendance/submissions/",
            {
                "batch_id": None,
                "date": today.isoformat(),
                "activity_description": "Dup no batch",
                "photo_evidence_id": ev_id,
            },
            format="json",
        )
        self.assertEqual(dup.status_code, 409)

        # Super Admin can approve No Batch submission; repeated approval returns 409
        self.client.force_authenticate(user=self.superuser)
        sub_id = ok.data["id"]
        app1 = self.client.post(
            f"/api/admin/attendance/tutor-submissions/{sub_id}/review/",
            {"decision": "APPROVED"},
            format="json",
        )
        self.assertEqual(app1.status_code, 200, app1.data)
        self.assertEqual(app1.data["status"], "APPROVED")

        app2 = self.client.post(
            f"/api/admin/attendance/tutor-submissions/{sub_id}/review/",
            {"decision": "APPROVED"},
            format="json",
        )
        self.assertEqual(app2.status_code, 409)
