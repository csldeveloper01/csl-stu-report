from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.organisations.models import Batch, College, Department
from apps.students.models import StudentProfile

User = get_user_model()


class StudentOneTimeRegNoUpdateTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.superuser = User.objects.create_user(
            email="su_reg@csl.test",
            password="StrongPassword123!",
            full_name="Super Admin",
            role=User.Role.SUPERUSER,
            onboarding_status=User.OnboardingStatus.ACTIVE,
            is_active=True,
        )
        self.college = College.objects.create(name="Reg College", code="RC01", is_active=True)
        self.dept = Department.objects.create(college=self.college, name="CSE", code="CSE", is_active=True)
        self.batch = Batch.objects.create(
            college=self.college,
            name="Active Batch",
            code="AB01",
            lifecycle_status=Batch.LifecycleStatus.ACTIVE,
            is_active=True,
        )
        self.batch.departments.add(self.dept)

        self.stu1_user = User.objects.create_user(
            email="stu1_reg@csl.test",
            password="StrongPassword123!",
            full_name="Student One",
            role=User.Role.STUDENT,
            onboarding_status=User.OnboardingStatus.ACTIVE,
            is_active=True,
        )
        self.stu1 = StudentProfile.objects.create(
            user=self.stu1_user,
            batch=self.batch,
            department=self.dept,
            registration_number="26CS1001",
        )

        self.stu2_user = User.objects.create_user(
            email="stu2_reg@csl.test",
            password="StrongPassword123!",
            full_name="Student Two",
            role=User.Role.STUDENT,
            onboarding_status=User.OnboardingStatus.ACTIVE,
            is_active=True,
        )
        self.stu2 = StudentProfile.objects.create(
            user=self.stu2_user,
            batch=self.batch,
            department=self.dept,
            registration_number="26CS1002",
        )

    def test_student_one_time_update_failures_do_not_consume_permission(self):
        self.client.force_authenticate(user=self.stu1_user)

        # Duplicate registration number rejected without consuming permission
        dup = self.client.post(
            "/api/student/update-registration-number/",
            {"registration_number": "26CS1002"},
            format="json",
        )
        self.assertEqual(dup.status_code, 400)
        self.stu1.refresh_from_db()
        self.assertFalse(self.stu1.student_reg_no_updated)
        self.assertEqual(self.stu1.registration_number, "26CS1001")

        # Too short rejected without consuming permission
        short = self.client.post(
            "/api/student/update-registration-number/",
            {"registration_number": "12"},
            format="json",
        )
        self.assertEqual(short.status_code, 400)
        self.stu1.refresh_from_db()
        self.assertFalse(self.stu1.student_reg_no_updated)

        # First valid update succeeds with normalization
        ok = self.client.post(
            "/api/student/update-registration-number/",
            {"registration_number": "  26cs-1099  "},
            format="json",
        )
        self.assertEqual(ok.status_code, 200, ok.data)
        self.assertEqual(ok.data["registration_number"], "26CS-1099")
        self.assertTrue(ok.data["student_reg_no_updated"])
        self.stu1.refresh_from_db()
        self.assertEqual(self.stu1.registration_number, "26CS-1099")
        self.assertEqual(self.stu1.original_registration_number, "26CS1001")
        self.assertTrue(self.stu1.student_reg_no_updated)

        # Second student update is rejected (409)
        second = self.client.post(
            "/api/student/update-registration-number/",
            {"registration_number": "26CS1100"},
            format="json",
        )
        self.assertEqual(second.status_code, 409)

        # Admin override succeeds after student used their one-time update
        self.client.force_authenticate(user=self.superuser)
        admin_res = self.client.post(
            f"/api/admin/students/{self.stu1.id}/update-registration-number/",
            {"registration_number": "26CS1111", "reason": "Verified ID card correction"},
            format="json",
        )
        self.assertEqual(admin_res.status_code, 200, admin_res.data)
        self.assertEqual(admin_res.data["registration_number"], "26CS1111")
        self.assertTrue(admin_res.data["student_reg_no_updated"])
        self.stu1.refresh_from_db()
        self.assertEqual(self.stu1.registration_number, "26CS1111")
        self.assertTrue(self.stu1.student_reg_no_updated)

        # Audit log recorded for admin override
        audit = AuditLog.objects.filter(
            action="STUDENT_REGISTRATION_NUMBER_UPDATED",
            target_id=self.stu1.id,
        ).latest("created_at")
        self.assertEqual(audit.before_data["registration_number"], "26CS-1099")
        self.assertEqual(audit.after_data["registration_number"], "26CS1111")
        self.assertEqual(audit.after_data["reason"], "Verified ID card correction")
        self.assertEqual(audit.actor_id, self.superuser.id)

        # Student permission is NOT restored after admin override
        self.client.force_authenticate(user=self.stu1_user)
        after_admin = self.client.post(
            "/api/student/update-registration-number/",
            {"registration_number": "26CS1222"},
            format="json",
        )
        self.assertEqual(after_admin.status_code, 409)

    def test_inactive_batch_student_and_admin_can_update_registration_number(self):
        inactive_batch = Batch.objects.create(
            college=self.college,
            name="Prep Batch",
            code="PREP99",
            lifecycle_status=Batch.LifecycleStatus.INACTIVE,
            is_active=False,
        )
        inactive_batch.departments.add(self.dept)
        inact_user = User.objects.create_user(
            email="inact_reg@csl.test",
            password="StrongPassword123!",
            full_name="Inactive Batch Student",
            role=User.Role.STUDENT,
            onboarding_status=User.OnboardingStatus.ACTIVE,
            is_active=True,
        )
        inact_profile = StudentProfile.objects.create(
            user=inact_user,
            batch=inactive_batch,
            department=self.dept,
            registration_number="26PREP01",
        )

        # Student in INACTIVE batch can use their one-time update
        self.client.force_authenticate(user=inact_user)
        res = self.client.post(
            "/api/student/update-registration-number/",
            {"registration_number": "26PREP02"},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["registration_number"], "26PREP02")
        self.assertTrue(res.data["student_reg_no_updated"])

        # Batch assignment and inactive lifecycle status remain unchanged
        inact_profile.refresh_from_db()
        inactive_batch.refresh_from_db()
        self.assertEqual(inact_profile.batch_id, inactive_batch.id)
        self.assertEqual(inactive_batch.lifecycle_status, Batch.LifecycleStatus.INACTIVE)
        self.assertFalse(inactive_batch.is_active)

        # Second student update in INACTIVE batch is rejected
        dup_attempt = self.client.post(
            "/api/student/update-registration-number/",
            {"registration_number": "26PREP03"},
            format="json",
        )
        self.assertEqual(dup_attempt.status_code, 409)

        # Admin override also works for INACTIVE batch without activating batch or restoring student flag
        self.client.force_authenticate(user=self.superuser)
        admin_res = self.client.post(
            f"/api/admin/students/{inact_profile.id}/update-registration-number/",
            {"registration_number": "26PREP99", "reason": "Prep correction"},
            format="json",
        )
        self.assertEqual(admin_res.status_code, 200, admin_res.data)
        self.assertEqual(admin_res.data["registration_number"], "26PREP99")
        self.assertTrue(admin_res.data["student_reg_no_updated"])
        inactive_batch.refresh_from_db()
        self.assertFalse(inactive_batch.is_active)
