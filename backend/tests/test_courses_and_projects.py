from rest_framework import status
from rest_framework.test import APITestCase

from tests.base import BasePlatformTestMixin


class CoursesAndProjectsTests(BasePlatformTestMixin, APITestCase):
    def setUp(self):
        self.create_org_tree()

    def test_course_locking_duplication_and_topic_approval_workflow(self):
        t1_client = self.auth_client("tutor1@csl.local")
        t2_client = self.auth_client("tutor2@csl.local")
        s1_client = self.auth_client("student1@csl.local")

        # Tutor 1 creates course + topics + subtopics
        c_resp = t1_client.post(
            "/api/tutor/courses/",
            {"title": "DSA Mastery", "description": "Core algorithms", "learning_objectives": "Arrays & Trees"},
            format="json",
        )
        self.assertEqual(c_resp.status_code, status.HTTP_201_CREATED)
        course_id = c_resp.data["id"]

        t_resp = t1_client.post(
            f"/api/tutor/courses/{course_id}/topics/",
            {"title": "Arrays & Hashing", "description": "Hashmaps", "learning_content": "Two-sum patterns"},
            format="json",
        )
        self.assertEqual(t_resp.status_code, status.HTTP_201_CREATED)
        topic1_id = t_resp.data["id"]

        t2_resp = t1_client.post(
            f"/api/tutor/courses/{course_id}/topics/",
            {"title": "Trees", "description": "DFS/BFS", "learning_content": "Traversals"},
            format="json",
        )
        topic2_id = t2_resp.data["id"]

        sub_resp = t1_client.post(
            f"/api/tutor/courses/{course_id}/topics/{topic1_id}/subtopics/",
            {"title": "Prefix Sums", "content": "Range queries"},
            format="json",
        )
        self.assertEqual(sub_resp.status_code, status.HTTP_201_CREATED)

        # Assign course to batch1 -> locks course!
        assign_resp = t1_client.post(
            f"/api/tutor/courses/{course_id}/assign-batch/",
            {"batch_id": str(self.batch1.id)},
            format="json",
        )
        self.assertEqual(assign_resp.status_code, status.HTTP_201_CREATED)
        assignment_id = assign_resp.data["id"]

        # Duplicate assignment rejected
        dup_assign = t1_client.post(
            f"/api/tutor/courses/{course_id}/assign-batch/",
            {"batch_id": str(self.batch1.id)},
            format="json",
        )
        self.assertEqual(dup_assign.status_code, status.HTTP_409_CONFLICT)

        # Direct API edit on locked course or topic rejected
        self.assertEqual(
            t1_client.patch(f"/api/tutor/courses/{course_id}/", {"title": "Edited"}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            t1_client.post(f"/api/tutor/courses/{course_id}/topics/", {"title": "New Topic"}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # Duplicate locked course creates unlocked editable copy
        dup_course = t1_client.post(f"/api/tutor/courses/{course_id}/duplicate/")
        self.assertEqual(dup_course.status_code, status.HTTP_201_CREATED)
        self.assertFalse(dup_course.data["is_locked"])
        self.assertEqual(len(dup_course.data["topics"]), 2)

        # Student marks topic 1 complete -> PENDING_APPROVAL (official % still 0!)
        req_resp = s1_client.post(
            f"/api/student/courses/{assignment_id}/topics/{topic1_id}/complete/",
            {"student_notes": "Solved 15 practice problems"},
            format="json",
        )
        self.assertEqual(req_resp.status_code, status.HTTP_200_OK)
        progress_id = req_resp.data["id"]

        course_detail = s1_client.get(f"/api/student/courses/{assignment_id}/")
        self.assertEqual(course_detail.data["stats"]["official_completion_percentage"], 0.0)
        self.assertEqual(course_detail.data["stats"]["pending_approvals"], 1)

        # Co-tutor (Tutor 2) acquires lock, requests changes -> student resubmits -> Tutor 2 acquires lock & approves -> 50%
        self.assertEqual(t2_client.post(f"/api/tutor/courses/approvals/{progress_id}/acquire-lock/").status_code, status.HTTP_200_OK)
        chg = t2_client.post(
            f"/api/tutor/courses/approvals/{progress_id}/review/",
            {"decision": "CHANGES_REQUESTED", "feedback": "Add notes on hash collisions"},
            format="json",
        )
        self.assertEqual(chg.status_code, status.HTTP_200_OK)

        resub = s1_client.post(
            f"/api/student/courses/{assignment_id}/topics/{topic1_id}/complete/",
            {"student_notes": "Added collision analysis"},
            format="json",
        )
        self.assertEqual(resub.status_code, status.HTTP_200_OK)

        self.assertEqual(t2_client.post(f"/api/tutor/courses/approvals/{progress_id}/acquire-lock/").status_code, status.HTTP_200_OK)
        app = t2_client.post(
            f"/api/tutor/courses/approvals/{progress_id}/review/",
            {"decision": "COMPLETED", "feedback": "Well done"},
            format="json",
        )
        self.assertEqual(app.status_code, status.HTTP_200_OK)

        course_detail2 = s1_client.get(f"/api/student/courses/{assignment_id}/")
        self.assertEqual(course_detail2.data["stats"]["official_completion_percentage"], 50.0)
        self.assertEqual(course_detail2.data["stats"]["approved_topics"], 1)

    def test_project_assignment_and_multi_attempt_history(self):
        t1_client = self.auth_client("tutor1@csl.local")
        s1_client = self.auth_client("student1@csl.local")

        # Cannot assign project to student2 (different batch)
        p_resp = t1_client.post(
            "/api/tutor/projects/",
            {
                "title": "Build REST API",
                "description": "Django project",
                "instructions": "Include unit tests",
                "student_id": str(self.student2.id),
            },
            format="json",
        )
        self.assertEqual(p_resp.status_code, status.HTTP_403_FORBIDDEN)

        # Assign to student1
        p_ok = t1_client.post(
            "/api/tutor/projects/",
            {
                "title": "Build REST API",
                "description": "Django project",
                "instructions": "Include unit tests",
                "student_id": str(self.student1.id),
            },
            format="json",
        )
        self.assertEqual(p_ok.status_code, status.HTTP_201_CREATED)

        s_projects = s1_client.get("/api/student/projects/")
        self.assertEqual(len(s_projects.data["results"]), 1)
        assign_id = s_projects.data["results"][0]["id"]

        # Attempt 1
        sub1 = s1_client.post(
            f"/api/student/projects/{assign_id}/submit/",
            {"github_url": "https://github.com/example/api-v1", "description": "Initial version"},
            format="json",
        )
        self.assertEqual(sub1.status_code, status.HTTP_201_CREATED)
        sub1_id = sub1.data["submissions"][0]["id"]

        # Tutor locks -> UNDER_REVIEW -> requests changes
        lock = t1_client.post(f"/api/tutor/projects/submissions/{sub1_id}/acquire-lock/")
        self.assertEqual(lock.status_code, status.HTTP_200_OK)
        self.assertEqual(lock.data["status"], "UNDER_REVIEW")

        chg = t1_client.post(
            f"/api/tutor/projects/submissions/{sub1_id}/review/",
            {"decision": "CHANGES_REQUESTED", "feedback": "Missing test suite"},
            format="json",
        )
        self.assertEqual(chg.status_code, status.HTTP_200_OK)

        # Attempt 2 (resubmission preserves attempt 1!)
        sub2 = s1_client.post(
            f"/api/student/projects/{assign_id}/submit/",
            {"github_url": "https://github.com/example/api-v2", "description": "Added pytest/Django tests"},
            format="json",
        )
        self.assertEqual(sub2.status_code, status.HTTP_201_CREATED)
        self.assertEqual(sub2.data["status"], "RESUBMITTED")
        self.assertEqual(len(sub2.data["submissions"]), 2)
        sub2_id = sub2.data["submissions"][0]["id"]  # ordered -attempt_number

        # Tutor locks and approves attempt 2
        self.assertEqual(t1_client.post(f"/api/tutor/projects/submissions/{sub2_id}/acquire-lock/").status_code, status.HTTP_200_OK)
        app = t1_client.post(
            f"/api/tutor/projects/submissions/{sub2_id}/review/",
            {"decision": "APPROVED", "feedback": "Great work"},
            format="json",
        )
        self.assertEqual(app.status_code, status.HTTP_200_OK)
        s_projects_after = s1_client.get("/api/student/projects/")
        self.assertEqual(s_projects_after.data["results"][0]["status"], "APPROVED")
        self.assertEqual(len(s_projects_after.data["results"][0]["submissions"]), 2)
