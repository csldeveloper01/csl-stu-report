from django.core.files.uploadedfile import SimpleUploadedFile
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
    StudentTopicProgress,
    TopicReviewHistory,
)
from apps.courses.services import calculate_batch_completion_percentage, is_batch_threshold_met
from apps.organisations.models import TutorBatchAssignment
from apps.projects.models import Project, ProjectAssignment, ProjectBatchAssignment
from apps.students.models import StudentProfile
from tests.base import BasePlatformTestMixin


class BatchCourseAndProjectWorkflowTests(BasePlatformTestMixin, APITestCase):
    def setUp(self):
        self.create_org_tree()

        # Add 3 more active students to batch1 (total 4 active) + 1 inactive student (excluded from denominator)
        self.batch1_students = [self.student1]
        for idx in range(2, 5):
            u = User.objects.create_user(
                email=f"b1s{idx}@csl.local",
                full_name=f"Batch1 Student {idx}",
                role=User.Role.STUDENT,
                password="StrongPassword!123",
            )
            sp = StudentProfile.objects.create(
                user=u, batch=self.batch1, registration_number=f"ALPHA2600{idx}"
            )
            self.batch1_students.append(sp)

        inactive_user = User.objects.create_user(
            email="inactive_b1@csl.local",
            full_name="Inactive Student",
            role=User.Role.STUDENT,
            password="StrongPassword!123",
            is_active=False,
        )
        StudentProfile.objects.create(
            user=inactive_user, batch=self.batch1, registration_number="ALPHA26999"
        )

        # Outside tutor assigned only to batch2
        self.outsider_tutor = User.objects.create_user(
            email="outsider2@csl.local",
            full_name="Outsider Tutor 2",
            role=User.Role.TUTOR,
            password="StrongPassword!123",
        )
        TutorBatchAssignment.objects.create(
            tutor=self.outsider_tutor,
            batch=self.batch2,
            is_active=True,
            assigned_by=self.superuser,
        )

        # Course with 2 topics & subtopics assigned to batch1
        self.course = Course.objects.create(
            title="Backend Systems Engineering",
            description="Batch-tracked course",
            created_by=self.tutor1,
        )
        self.topic1 = CourseTopic.objects.create(course=self.course, title="Transactions & Locking", order_index=1)
        CourseSubtopic.objects.create(topic=self.topic1, title="Select For Update", order_index=1)
        self.topic2 = CourseTopic.objects.create(course=self.course, title="Query Optimization", order_index=2)
        self.assignment = BatchCourseAssignment.objects.create(
            course=self.course, batch=self.batch1, assigned_by=self.tutor1, is_active=True
        )

    def test_threshold_math_examples(self):
        self.assertFalse(is_batch_threshold_met(18, 30))
        self.assertEqual(str(calculate_batch_completion_percentage(18, 30)), "60.00")

        self.assertFalse(is_batch_threshold_met(22, 30))
        self.assertEqual(str(calculate_batch_completion_percentage(22, 30)), "73.33")

        self.assertTrue(is_batch_threshold_met(23, 30))
        self.assertEqual(str(calculate_batch_completion_percentage(23, 30)), "76.67")

        self.assertTrue(is_batch_threshold_met(30, 40))
        self.assertEqual(str(calculate_batch_completion_percentage(30, 40)), "75.00")

        self.assertFalse(is_batch_threshold_met(0, 0))

    def test_batch_course_completion_75_threshold_approval_and_student_visibility(self):
        tutor1_client = self.auth_client("tutor1@csl.local")
        tutor2_client = self.auth_client("tutor2@csl.local")
        outsider_client = self.auth_client("outsider2@csl.local")
        cadmin_client = self.auth_client("cadmin1@csl.local")

        s1_client = self.auth_client("student1@csl.local")
        s2_client = self.auth_client("b1s2@csl.local")
        s3_client = self.auth_client("b1s3@csl.local")
        s4_client = self.auth_client("b1s4@csl.local")

        # 1. Student 1 submits Topic 1 -> 1/4 = 25% -> approval unavailable
        resp1 = s1_client.post(
            f"/api/student/courses/{self.assignment.id}/topics/{self.topic1.id}/complete/",
            {"student_notes": "Completed lab 1"},
            format="json",
        )
        self.assertEqual(resp1.status_code, status.HTTP_200_OK)
        self.assertEqual(resp1.data["status"], StudentTopicProgress.Status.PENDING_APPROVAL)
        self.assertEqual(resp1.data["batch_completion"]["submitted_students_count"], 1)
        self.assertEqual(resp1.data["batch_completion"]["total_students_count"], 4)
        self.assertEqual(resp1.data["batch_completion"]["completion_percentage"], 25.0)
        self.assertFalse(resp1.data["batch_completion"]["can_approve"])

        # Student 2 submits Topic 1 -> 2/4 = 50% -> still blocked (<75%)
        self.assertEqual(
            s2_client.post(
                f"/api/student/courses/{self.assignment.id}/topics/{self.topic1.id}/complete/",
                {"student_notes": "Done"},
                format="json",
            ).status_code,
            status.HTTP_200_OK,
        )
        blocked = tutor1_client.post(
            f"/api/tutor/courses/batch-completions/{self.assignment.id}/topics/{self.topic1.id}/approve/",
            {},
            format="json",
        )
        self.assertEqual(blocked.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(blocked.data["error"]["code"], "threshold_not_reached")

        # 2. Student 3 submits Topic 1 -> 3/4 = 75.00% -> eligible for tutor approval (NOT auto-completed!)
        self.assertEqual(
            s3_client.post(
                f"/api/student/courses/{self.assignment.id}/topics/{self.topic1.id}/complete/",
                {"student_notes": "Done 3"},
                format="json",
            ).status_code,
            status.HTTP_200_OK,
        )
        detail = tutor1_client.get(f"/api/tutor/courses/batch-completions/{self.assignment.id}/")
        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        t1_data = detail.data["topics"][0]
        self.assertEqual(t1_data["batch_completion"]["status"], BatchTopicCompletion.Status.ELIGIBLE_FOR_APPROVAL)
        self.assertEqual(t1_data["batch_completion"]["completion_percentage"], 75.0)
        self.assertTrue(t1_data["batch_completion"]["can_approve"])
        self.assertEqual(len(t1_data["submitted_students"]), 3)
        self.assertEqual(len(t1_data["pending_students"]), 1)
        self.assertEqual(t1_data["pending_students"][0]["student_id"], str(self.batch1_students[3].id))

        # Unauthorized tutor / college admin cannot approve
        self.assertEqual(
            outsider_client.post(
                f"/api/tutor/courses/batch-completions/{self.assignment.id}/topics/{self.topic1.id}/approve/",
                {},
                format="json",
            ).status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertEqual(
            cadmin_client.post(
                f"/api/tutor/courses/batch-completions/{self.assignment.id}/topics/{self.topic1.id}/approve/",
                {},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # 3. Tutor 1 explicitly marks Topic 1 complete
        approve_resp = tutor1_client.post(
            f"/api/tutor/courses/batch-completions/{self.assignment.id}/topics/{self.topic1.id}/approve/",
            {"notes": "Verified batch understanding."},
            format="json",
        )
        self.assertEqual(approve_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(approve_resp.data["status"], BatchTopicCompletion.Status.COMPLETED)
        self.assertEqual(approve_resp.data["approved_by_name"], "Tutor One")
        self.assertIsNotNone(approve_resp.data["approved_at"])
        self.assertTrue(AuditLog.objects.filter(action="BATCH_TOPIC_COMPLETION_APPROVED").exists())

        # Co-tutor Tutor 2 sees exact same COMPLETED status, and duplicate approval returns 409
        t2_list = tutor2_client.get("/api/tutor/courses/batch-completions/")
        self.assertEqual(t2_list.status_code, status.HTTP_200_OK)
        self.assertEqual(t2_list.data[0]["topics_completed_count"], 1)
        self.assertEqual(t2_list.data[0]["overall_course_progress"], 50.0)
        self.assertFalse(t2_list.data[0]["is_course_completed"])
        self.assertEqual(
            tutor2_client.post(
                f"/api/tutor/courses/batch-completions/{self.assignment.id}/topics/{self.topic1.id}/approve/",
                {},
                format="json",
            ).status_code,
            status.HTTP_409_CONFLICT,
        )

        # 4. All students (even Student 4 who didn't submit!) see Topic 1 Completed + 50% progress,
        # while individual StudentTopicProgress & TopicReviewHistory remain completely preserved!
        s4_course = s4_client.get(f"/api/student/courses/{self.assignment.id}/")
        self.assertEqual(s4_course.data["stats"]["approved_topics"], 1)
        self.assertEqual(s4_course.data["stats"]["official_completion_percentage"], 50.0)
        self.assertEqual(s4_course.data["topics"][0]["batch_completion"]["status"], BatchTopicCompletion.Status.COMPLETED)
        self.assertEqual(s4_course.data["topics"][0]["progress"]["status"], StudentTopicProgress.Status.NOT_STARTED)

        # Student 1's individual submission history is still intact
        self.assertEqual(
            TopicReviewHistory.objects.filter(
                progress__student=self.student1, progress__topic=self.topic1
            ).count(),
            1,
        )

        # 5. All 4 students submit Topic 2 (above 75% -> 100%) and Tutor 2 approves -> course reaches 100%
        for sc in (s1_client, s2_client, s3_client, s4_client):
            self.assertEqual(
                sc.post(
                    f"/api/student/courses/{self.assignment.id}/topics/{self.topic2.id}/complete/",
                    {"student_notes": "Completed topic 2"},
                    format="json",
                ).status_code,
                status.HTTP_200_OK,
            )

        app2 = tutor2_client.post(
            f"/api/tutor/courses/batch-completions/{self.assignment.id}/topics/{self.topic2.id}/approve/",
            {},
            format="json",
        )
        self.assertEqual(app2.status_code, status.HTTP_200_OK)
        self.assertEqual(app2.data["completion_percentage"], 100.0)

        final_summary = tutor1_client.get("/api/tutor/courses/batch-completions/").data[0]
        self.assertEqual(final_summary["topics_completed_count"], 2)
        self.assertEqual(final_summary["overall_course_progress"], 100.0)
        self.assertTrue(final_summary["is_course_completed"])

    def test_batch_and_individual_project_assignment_and_independent_reviews(self):
        tutor1_client = self.auth_client("tutor1@csl.local")
        outsider_client = self.auth_client("outsider2@csl.local")
        cadmin_client = self.auth_client("cadmin1@csl.local")
        s1_client = self.auth_client("student1@csl.local")
        s2_client = self.auth_client("b1s2@csl.local")
        s3_client = self.auth_client("b1s3@csl.local")

        # 1. Individual project assignment preserved cleanly
        indiv_proj = tutor1_client.post(
            "/api/tutor/projects/",
            {
                "title": "CLI Task Manager",
                "description": "Individual assignment test",
                "instructions": "Build CLI app",
                "assignment_scope": "INDIVIDUAL",
                "student_id": str(self.student1.id),
            },
            format="json",
        )
        self.assertEqual(indiv_proj.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            ProjectAssignment.objects.filter(project_id=indiv_proj.data["id"]).count(), 1
        )

        # 2. Batch project creation + assign-batch endpoint (shared Project, independent student assignments)
        batch_proj = Project.objects.create(
            title="REST API Capstone",
            description="Batch capstone project",
            instructions="Implement Django REST service with tests",
            created_by=self.tutor1,
        )
        # Outsider tutor cannot assign to batch1 (tutor1's project -> 404 or batch -> 403)
        self.assertIn(
            outsider_client.post(
                f"/api/tutor/projects/{batch_proj.id}/assign-batch/",
                {"batch_id": str(self.batch1.id)},
                format="json",
            ).status_code,
            [status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND],
        )
        # Tutor1 cannot assign to unrelated batch2
        self.assertEqual(
            tutor1_client.post(
                f"/api/tutor/projects/{batch_proj.id}/assign-batch/",
                {"batch_id": str(self.batch2.id)},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        # College Admin & Student cannot assign
        self.assertEqual(
            cadmin_client.post(
                f"/api/tutor/projects/{batch_proj.id}/assign-batch/",
                {"batch_id": str(self.batch1.id)},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            s1_client.post(
                f"/api/tutor/projects/{batch_proj.id}/assign-batch/",
                {"batch_id": str(self.batch1.id)},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Authorized tutor assigns to batch1 -> creates 4 individual assignments (excludes inactive student)
        assign_resp = tutor1_client.post(
            f"/api/tutor/projects/{batch_proj.id}/assign-batch/",
            {"batch_id": str(self.batch1.id), "due_date": "2026-12-30T23:59:00Z"},
            format="json",
        )
        self.assertEqual(assign_resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(assign_resp.data["created_count"], 4)
        self.assertEqual(assign_resp.data["total_students"], 4)
        self.assertEqual(Project.objects.filter(id=batch_proj.id).count(), 1)
        self.assertEqual(ProjectBatchAssignment.objects.filter(project=batch_proj, batch=self.batch1).count(), 1)

        # Idempotent retry does not create duplicate assignments
        retry_resp = tutor1_client.post(
            f"/api/tutor/projects/{batch_proj.id}/assign-batch/",
            {"batch_id": str(self.batch1.id)},
            format="json",
        )
        self.assertEqual(retry_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(retry_resp.data["created_count"], 0)
        self.assertEqual(retry_resp.data["existing_count"], 4)
        self.assertEqual(ProjectAssignment.objects.filter(project=batch_proj).count(), 4)

        # 3. Students see the batch-assigned project & submit independently
        s1_projects = s1_client.get("/api/student/projects/").data["results"]
        s2_projects = s2_client.get("/api/student/projects/").data["results"]
        s3_projects = s3_client.get("/api/student/projects/").data["results"]
        s1_batch_assign = next(p for p in s1_projects if str(p["project"]) == str(batch_proj.id))
        s2_batch_assign = next(p for p in s2_projects if str(p["project"]) == str(batch_proj.id))
        s3_batch_assign = next(p for p in s3_projects if str(p["project"]) == str(batch_proj.id))

        sub1 = s1_client.post(
            f"/api/student/projects/{s1_batch_assign['id']}/submit/",
            {"github_url": "https://github.com/student1/capstone", "description": "Student 1 capstone"},
            format="json",
        )
        self.assertEqual(sub1.status_code, status.HTTP_201_CREATED)
        sub1_id = sub1.data["submissions"][0]["id"]

        sub2 = s2_client.post(
            f"/api/student/projects/{s2_batch_assign['id']}/submit/",
            {"github_url": "https://github.com/student2/capstone", "description": "Student 2 capstone"},
            format="json",
        )
        self.assertEqual(sub2.status_code, status.HTTP_201_CREATED)
        sub2_id = sub2.data["submissions"][0]["id"]

        # Student 3 remains ASSIGNED (unaffected by Student 1 & 2 submitting)
        s3_refetched = next(
            p for p in s3_client.get("/api/student/projects/").data["results"] if str(p["project"]) == str(batch_proj.id)
        )
        self.assertEqual(s3_refetched["status"], ProjectAssignment.Status.ASSIGNED)

        # 4. Tutor independently approves Student 1 and requests changes from Student 2
        self.assertEqual(tutor1_client.post(f"/api/tutor/projects/submissions/{sub1_id}/acquire-lock/", {}, format="json").status_code, status.HTTP_200_OK)
        self.assertEqual(
            tutor1_client.post(
                f"/api/tutor/projects/submissions/{sub1_id}/review/",
                {"decision": "APPROVED", "feedback": "Clean REST design"},
                format="json",
            ).status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(tutor1_client.post(f"/api/tutor/projects/submissions/{sub2_id}/acquire-lock/", {}, format="json").status_code, status.HTTP_200_OK)
        self.assertEqual(
            tutor1_client.post(
                f"/api/tutor/projects/submissions/{sub2_id}/review/",
                {"decision": "CHANGES_REQUESTED", "feedback": "Add unit tests"},
                format="json",
            ).status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(
            ProjectAssignment.objects.get(id=s1_batch_assign["id"]).status, ProjectAssignment.Status.APPROVED
        )
        self.assertEqual(
            ProjectAssignment.objects.get(id=s2_batch_assign["id"]).status, ProjectAssignment.Status.CHANGES_REQUESTED
        )
        self.assertEqual(
            ProjectAssignment.objects.get(id=s3_batch_assign["id"]).status, ProjectAssignment.Status.ASSIGNED
        )

        # 5. Verify assignment history & progress counts
        history_resp = tutor1_client.get("/api/tutor/projects/assignment-history/")
        self.assertEqual(history_resp.status_code, status.HTTP_200_OK)
        batch_row = next(r for r in history_resp.data if r["assignment_scope"] == "BATCH" and r["project_id"] == str(batch_proj.id))
        self.assertEqual(batch_row["assigned_students_count"], 4)
        self.assertEqual(batch_row["submissions_received_count"], 2)
        self.assertEqual(batch_row["pending_submissions_count"], 0)
        self.assertEqual(batch_row["reviewed_submissions_count"], 2)
        self.assertEqual(batch_row["approved_submissions_count"], 1)
