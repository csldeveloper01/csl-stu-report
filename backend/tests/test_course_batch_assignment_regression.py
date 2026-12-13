import uuid

from django.db.backends.postgresql.base import DatabaseWrapper
from django.db.backends.postgresql.features import DatabaseFeatures
from rest_framework import status
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.courses.models import (
    BatchCourseAssignment,
    BatchTopicCompletion,
    Course,
    CourseSubtopic,
    CourseTopic,
)
from apps.organisations.models import Batch, BatchDepartment, TutorBatchAssignment
from tests.base import BasePlatformTestMixin


class CourseBatchAssignmentRegressionTests(BasePlatformTestMixin, APITestCase):
    def setUp(self):
        self.create_org_tree()
        self.batch3 = Batch.objects.create(
            college=self.college1,
            name="CSE 2026 B",
            lifecycle_status=Batch.LifecycleStatus.ACTIVE,
            is_active=True,
        )
        BatchDepartment.objects.create(batch=self.batch3, department=self.dept1)
        TutorBatchAssignment.objects.create(
            tutor=self.tutor1, batch=self.batch3, is_active=True, assigned_by=self.superuser
        )
        TutorBatchAssignment.objects.create(
            tutor=self.tutor2, batch=self.batch3, is_active=True, assigned_by=self.superuser
        )
        self.outsider_tutor = User.objects.create_user(
            email="outsider_assign@csl.local",
            full_name="Outsider Assign Tutor",
            role=User.Role.TUTOR,
            password="StrongPassword!123",
        )
        TutorBatchAssignment.objects.create(
            tutor=self.outsider_tutor, batch=self.batch2, is_active=True, assigned_by=self.superuser
        )

        self.course = Course.objects.create(
            title="Algorithms & Data Structures",
            description="Core DSA curriculum",
            created_by=self.tutor1,
        )
        self.topic1 = CourseTopic.objects.create(course=self.course, title="Arrays & Hashing", order_index=1)
        CourseSubtopic.objects.create(topic=self.topic1, title="Two Pointers", order_index=1)

    def test_postgresql_select_for_update_never_emits_left_outer_join(self):
        """Regression guard: PostgreSQL forbids SELECT FOR UPDATE on nullable LEFT OUTER JOIN tables."""
        pg = DatabaseWrapper(
            {
                "NAME": "db",
                "USER": "u",
                "PASSWORD": "p",
                "HOST": "localhost",
                "PORT": "5432",
                "OPTIONS": {},
                "TIME_ZONE": "UTC",
                "CONN_MAX_AGE": 0,
                "CONN_HEALTH_CHECKS": False,
                "AUTOCOMMIT": True,
                "ATOMIC_REQUESTS": False,
                "ENGINE": "django.db.backends.postgresql",
            }
        )
        pg.features_class = DatabaseFeatures
        pg.in_atomic_block = True
        pg.autocommit = False
        pg.get_autocommit = lambda: False

        # Exactly mirrors sync_assignment_batch_topics query construction
        qs = BatchTopicCompletion.objects.select_for_update().filter(assignment_id=uuid.uuid4()).order_by()
        sql, _ = qs.query.get_compiler(connection=pg).as_sql()
        self.assertIn("FOR UPDATE", sql)
        self.assertNotIn("LEFT OUTER JOIN", sql)

    def test_assign_batch_workflow_permissions_duplicates_and_visibility(self):
        tutor1_client = self.auth_client("tutor1@csl.local")
        tutor2_client = self.auth_client("tutor2@csl.local")
        outsider_client = self.auth_client("outsider_assign@csl.local")
        student1_client = self.auth_client("student1@csl.local")
        cadmin_client = self.auth_client("cadmin1@csl.local")
        super_client = self.auth_client("super@csl.local")

        # Invalid course UUID / invalid batch UUID return 404 / 400 cleanly instead of HTTP 500
        self.assertEqual(
            tutor1_client.post(
                "/api/tutor/courses/not-a-uuid/assign-batch/",
                {"batch_id": str(self.batch1.id)},
                format="json",
            ).status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertEqual(
            tutor1_client.post(
                f"/api/tutor/courses/{self.course.id}/assign-batch/",
                {"batch_id": "not-a-uuid"},
                format="json",
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # 1. Tutor assigns course to authorized batch (batch1) -> HTTP 201
        resp = tutor1_client.post(
            f"/api/tutor/courses/{self.course.id}/assign-batch/",
            {"batch_id": str(self.batch1.id)},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(str(resp.data["batch"]), str(self.batch1.id))
        self.assertTrue(
            BatchTopicCompletion.objects.filter(
                assignment_id=resp.data["id"], topic=self.topic1
            ).exists()
        )
        self.assertTrue(AuditLog.objects.filter(action="COURSE_ASSIGNED_TO_BATCH", target_id=resp.data["id"]).exists())

        # 2. Unauthorized batch rejected with HTTP 403
        unauth_resp = tutor1_client.post(
            f"/api/tutor/courses/{self.course.id}/assign-batch/",
            {"batch_id": str(self.batch2.id)},
            format="json",
        )
        self.assertEqual(unauth_resp.status_code, status.HTTP_403_FORBIDDEN)

        # Unrelated tutor cannot assign another tutor's course
        self.assertEqual(
            outsider_client.post(
                f"/api/tutor/courses/{self.course.id}/assign-batch/",
                {"batch_id": str(self.batch2.id)},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # 3. Duplicate assignment to same batch rejected with HTTP 409
        dup_resp = tutor1_client.post(
            f"/api/tutor/courses/{self.course.id}/assign-batch/",
            {"batch_id": str(self.batch1.id)},
            format="json",
        )
        self.assertEqual(dup_resp.status_code, status.HTTP_409_CONFLICT)

        # 4 & 5. Co-tutor on batch1 can view assigned course and assign the course to another authorized batch (batch3)
        t2_courses = tutor2_client.get("/api/tutor/courses/").data["results"]
        self.assertTrue(any(str(c["id"]) == str(self.course.id) and c["is_locked"] for c in t2_courses))
        second_assign = tutor2_client.post(
            f"/api/tutor/courses/{self.course.id}/assign-batch/",
            {"batch_id": str(self.batch3.id)},
            format="json",
        )
        self.assertEqual(second_assign.status_code, status.HTTP_201_CREATED)
        self.assertEqual(BatchCourseAssignment.objects.filter(course=self.course).count(), 2)

        # 6. Student in batch1 can access the assigned course
        stu_courses = student1_client.get("/api/student/courses/").data
        self.assertEqual(len(stu_courses), 1)
        self.assertEqual(stu_courses[0]["title"], "Algorithms & Data Structures")
        stu_detail = student1_client.get(f"/api/student/courses/{stu_courses[0]['assignment_id']}/")
        self.assertEqual(stu_detail.status_code, status.HTTP_200_OK)
        self.assertEqual(len(stu_detail.data["topics"]), 1)

        # 7. Tutor batch-completions list sees both assigned batches cleanly
        t1_batch_comps = tutor1_client.get("/api/tutor/courses/batch-completions/").data
        self.assertEqual(len(t1_batch_comps), 2)

        # 8. College Admin remains strictly read-only
        self.assertEqual(
            cadmin_client.post(
                f"/api/tutor/courses/{self.course.id}/assign-batch/",
                {"batch_id": str(self.batch1.id)},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(cadmin_client.get("/api/college-admin/analytics/courses/").status_code, status.HTTP_200_OK)

        # 9. Super Admin retains tutor-batch assignment management and stays isolated from tutor-only endpoints
        self.assertEqual(super_client.get("/api/admin/tutors/").status_code, status.HTTP_200_OK)
        self.assertEqual(
            super_client.post(
                f"/api/tutor/courses/{self.course.id}/assign-batch/",
                {"batch_id": str(self.batch1.id)},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_assign_course_respects_batch_lifecycle_status(self):
        from apps.students.models import StudentProfile

        tutor1_client = self.auth_client("tutor1@csl.local")

        # Create INACTIVE, COMPLETED, and CANCELLED batches assigned to tutor1
        inactive_batch = Batch.objects.create(
            college=self.college1,
            name="Inactive Prep Batch",
            code="PREP01",
            lifecycle_status=Batch.LifecycleStatus.INACTIVE,
            is_active=False,
        )
        completed_batch = Batch.objects.create(
            college=self.college1,
            name="Completed Batch",
            code="COMP01",
            lifecycle_status=Batch.LifecycleStatus.COMPLETED,
            is_active=False,
        )
        cancelled_batch = Batch.objects.create(
            college=self.college1,
            name="Cancelled Batch",
            code="CANC01",
            lifecycle_status=Batch.LifecycleStatus.CANCELLED,
            is_active=False,
        )
        for b in (inactive_batch, completed_batch, cancelled_batch):
            BatchDepartment.objects.create(batch=b, department=self.dept1)
            TutorBatchAssignment.objects.create(
                tutor=self.tutor1, batch=b, is_active=True, assigned_by=self.superuser
            )

        # Student in inactive batch cannot access courses
        inactive_student_user = User.objects.create_user(
            email="inactive_stu@csl.local",
            full_name="Inactive Student",
            role=User.Role.STUDENT,
            password="StrongPassword!123",
            is_active=True,
            onboarding_status=User.OnboardingStatus.ACTIVE,
        )
        StudentProfile.objects.create(
            user=inactive_student_user,
            batch=inactive_batch,
            department=self.dept1,
            registration_number="INACT001",
        )

        # 1. Empty course cannot be assigned to INACTIVE batch
        empty_course = Course.objects.create(title="Empty Course", created_by=self.tutor1)
        empty_res = tutor1_client.post(
            f"/api/tutor/courses/{empty_course.id}/assign-batch/",
            {"batch_id": str(inactive_batch.id)},
            format="json",
        )
        self.assertEqual(empty_res.status_code, status.HTTP_400_BAD_REQUEST)

        # 2. Tutor CAN assign course to assigned INACTIVE batch
        ok_inactive = tutor1_client.post(
            f"/api/tutor/courses/{self.course.id}/assign-batch/",
            {"batch_id": str(inactive_batch.id)},
            format="json",
        )
        self.assertEqual(ok_inactive.status_code, status.HTTP_201_CREATED, ok_inactive.data)
        self.assertTrue(
            BatchTopicCompletion.objects.filter(
                assignment_id=ok_inactive.data["id"], topic=self.topic1
            ).exists()
        )
        inactive_batch.refresh_from_db()
        self.assertEqual(inactive_batch.lifecycle_status, Batch.LifecycleStatus.INACTIVE)
        self.assertFalse(inactive_batch.is_active)

        # 3. Duplicate assignment to INACTIVE batch returns 409 Conflict
        dup_res = tutor1_client.post(
            f"/api/tutor/courses/{self.course.id}/assign-batch/",
            {"batch_id": str(inactive_batch.id)},
            format="json",
        )
        self.assertEqual(dup_res.status_code, status.HTTP_409_CONFLICT)

        # 4. Student in INACTIVE batch remains blocked from course endpoint
        from rest_framework.test import APIClient
        stu_client = APIClient()
        stu_client.force_authenticate(user=inactive_student_user)
        self.assertEqual(stu_client.get("/api/student/courses/").status_code, status.HTTP_403_FORBIDDEN)

        # 5. Tutor CAN assign course to assigned ACTIVE batch
        ok_active = tutor1_client.post(
            f"/api/tutor/courses/{self.course.id}/assign-batch/",
            {"batch_id": str(self.batch1.id)},
            format="json",
        )
        self.assertEqual(ok_active.status_code, status.HTTP_201_CREATED, ok_active.data)

        # 6. Tutor CANNOT assign to COMPLETED batch
        comp_res = tutor1_client.post(
            f"/api/tutor/courses/{self.course.id}/assign-batch/",
            {"batch_id": str(completed_batch.id)},
            format="json",
        )
        self.assertEqual(comp_res.status_code, status.HTTP_400_BAD_REQUEST)

        # 7. Tutor CANNOT assign to CANCELLED batch
        canc_res = tutor1_client.post(
            f"/api/tutor/courses/{self.course.id}/assign-batch/",
            {"batch_id": str(cancelled_batch.id)},
            format="json",
        )
        self.assertEqual(canc_res.status_code, status.HTTP_400_BAD_REQUEST)

        # 8. Tutor CANNOT assign to unassigned batch
        unassigned_res = tutor1_client.post(
            f"/api/tutor/courses/{self.course.id}/assign-batch/",
            {"batch_id": str(self.batch2.id)},
            format="json",
        )
        self.assertEqual(unassigned_res.status_code, status.HTTP_403_FORBIDDEN)
