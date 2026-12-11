from django.conf import settings
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from apps.accounts.models import PasswordSetupToken, User
from apps.organisations.models import Batch, BatchDepartment, College, CollegeAdminProfile, Department, TutorBatchAssignment
from apps.students.models import StudentProfile


class BasePlatformTestMixin:
    def create_org_tree(self):
        self.college1 = College.objects.create(name="Alpha Engineering College", code="ALPHA")
        self.college2 = College.objects.create(name="Beta Science College", code="BETA")
        self.dept1 = Department.objects.create(college=self.college1, name="Computer Science", code="CSE")
        self.dept2 = Department.objects.create(college=self.college2, name="Information Tech", code="IT")
        self.batch1 = Batch.objects.create(
            college=self.college1,
            name="CSE 2026 A",
            lifecycle_status=Batch.LifecycleStatus.ACTIVE,
            is_active=True,
        )
        BatchDepartment.objects.create(batch=self.batch1, department=self.dept1)
        self.batch2 = Batch.objects.create(
            college=self.college2,
            name="IT 2026 A",
            lifecycle_status=Batch.LifecycleStatus.ACTIVE,
            is_active=True,
        )
        BatchDepartment.objects.create(batch=self.batch2, department=self.dept2)

        self.superuser = User.objects.create_superuser(
            email="super@csl.local", full_name="Root Admin", password="StrongPassword!123"
        )
        self.tutor1 = User.objects.create_user(
            email="tutor1@csl.local", full_name="Tutor One", role=User.Role.TUTOR, password="StrongPassword!123"
        )
        self.tutor2 = User.objects.create_user(
            email="tutor2@csl.local", full_name="Tutor Two", role=User.Role.TUTOR, password="StrongPassword!123"
        )
        TutorBatchAssignment.objects.create(
            tutor=self.tutor1, batch=self.batch1, is_active=True, assigned_by=self.superuser
        )
        TutorBatchAssignment.objects.create(
            tutor=self.tutor2, batch=self.batch1, is_active=True, assigned_by=self.superuser
        )

        self.cadmin1_user = User.objects.create_user(
            email="cadmin1@csl.local", full_name="College Admin 1", role=User.Role.COLLEGE_ADMIN, password="StrongPassword!123"
        )
        self.cadmin1 = CollegeAdminProfile.objects.create(user=self.cadmin1_user, college=self.college1)

        self.student1_user = User.objects.create_user(
            email="student1@csl.local", full_name="Student One", role=User.Role.STUDENT, password="StrongPassword!123"
        )
        self.student1 = StudentProfile.objects.create(
            user=self.student1_user, batch=self.batch1, department=self.dept1, registration_number="ALPHA26001"
        )

        self.student2_user = User.objects.create_user(
            email="student2@csl.local", full_name="Student Two", role=User.Role.STUDENT, password="StrongPassword!123"
        )
        self.student2 = StudentProfile.objects.create(
            user=self.student2_user, batch=self.batch2, department=self.dept2, registration_number="BETA26001"
        )

    def auth_client(self, identifier: str, password: str = "StrongPassword!123") -> APIClient:
        client = APIClient()
        normalized = (identifier or "").strip()
        student_profile = StudentProfile.objects.select_related("user").filter(
            registration_number__iexact=normalized
        ).first()
        if student_profile is None and "@" in normalized:
            student_profile = StudentProfile.objects.select_related("user").filter(
                user__email__iexact=normalized, user__role=User.Role.STUDENT
            ).first()
        if student_profile is not None:
            payload = {
                "login_type": "STUDENT",
                "registration_number": student_profile.registration_number,
                "password": password,
            }
        else:
            payload = {"login_type": "STAFF", "email": normalized, "password": password}
        resp = client.post("/api/auth/login/", payload, format="json")
        assert resp.status_code == 200, f"Login failed for {identifier}: {resp.data}"
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
        return client
