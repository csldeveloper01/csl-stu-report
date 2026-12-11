from django.conf import settings
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from apps.accounts.models import PasswordSetupToken, User
from apps.audit.models import AuditLog
from tests.base import BasePlatformTestMixin


class AuthAndPermissionsTests(BasePlatformTestMixin, APITestCase):
    def setUp(self):
        self.create_org_tree()

    def test_jwt_cookie_login_refresh_and_logout(self):
        client = APIClient()
        resp = client.post(
            "/api/auth/login/",
            {
                "login_type": "STUDENT",
                "registration_number": self.student1.registration_number,
                "password": "StrongPassword!123",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", resp.data)
        self.assertIn(settings.JWT_COOKIE_NAME, resp.cookies)
        self.assertTrue(resp.cookies[settings.JWT_COOKIE_NAME]["httponly"])

        # Refresh via HttpOnly cookie
        refresh_resp = client.post("/api/auth/refresh/")
        self.assertEqual(refresh_resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", refresh_resp.data)

        # Logout blacklists token and clears cookie
        logout_resp = client.post("/api/auth/logout/")
        self.assertEqual(logout_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(logout_resp.cookies[settings.JWT_COOKIE_NAME].value, "")

    def test_inactive_user_cannot_login(self):
        self.student1_user.is_active = False
        self.student1_user.save()
        client = APIClient()
        resp = client.post(
            "/api/auth/login/",
            {
                "login_type": "STUDENT",
                "registration_number": self.student1.registration_number,
                "password": "StrongPassword!123",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_must_change_password_blocks_operational_endpoints(self):
        self.student1_user.must_change_password = True
        self.student1_user.save()
        client = self.auth_client("student1@csl.local")

        dash_resp = client.get("/api/student/dashboard/")
        self.assertEqual(dash_resp.status_code, status.HTTP_403_FORBIDDEN)

        chg_resp = client.post(
            "/api/auth/change-password/",
            {
                "current_password": "StrongPassword!123",
                "new_password": "NewStrongPassword!456",
                "confirm_password": "NewStrongPassword!456",
            },
            format="json",
        )
        self.assertEqual(chg_resp.status_code, status.HTTP_200_OK)
        dash_resp2 = client.get("/api/student/dashboard/")
        self.assertEqual(dash_resp2.status_code, status.HTTP_200_OK)

    def test_setup_password_token_flow_is_disabled_under_simplified_auth(self):
        new_user = User.objects.create_user(
            email="invited@csl.local", full_name="Invited User", role=User.Role.TUTOR, must_change_password=True
        )
        _, raw_token, _ = PasswordSetupToken.issue_for_user(new_user)
        client = APIClient()
        resp = client.post(
            "/api/auth/setup-password/",
            {
                "uid": str(new_user.id),
                "token": raw_token,
                "new_password": "InvitedUserPass!789",
                "confirm_password": "InvitedUserPass!789",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_superuser_blocked_from_academic_operations(self):
        su_client = self.auth_client("super@csl.local")
        self.assertEqual(
            su_client.post("/api/tutor/courses/", {"title": "X", "description": "Y"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            su_client.post("/api/tutor/projects/", {"title": "P", "description": "D", "instructions": "I"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(su_client.get("/api/tutor/coding/submissions/").status_code, status.HTTP_403_FORBIDDEN)

    def test_college_admin_isolation_and_read_only(self):
        ca_client = self.auth_client("cadmin1@csl.local")
        # Cannot access student2 from college2
        resp = ca_client.get(f"/api/college-admin/students/{self.student2.id}/")
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)

        # Student list only returns college1 students
        list_resp = ca_client.get("/api/college-admin/students/")
        self.assertEqual(list_resp.status_code, status.HTTP_200_OK)
        reg_nos = [r["registration_number"] for r in list_resp.data["results"]]
        self.assertIn("ALPHA26001", reg_nos)
        self.assertNotIn("BETA26001", reg_nos)

        # Cannot create org or academic entities
        self.assertEqual(
            ca_client.post("/api/organisations/colleges/", {"name": "Hack", "code": "HACK"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            ca_client.post("/api/tutor/courses/", {"title": "Hack", "description": "Hack"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_organisation_rules_and_controlled_batch_correction(self):
        su_client = self.auth_client("super@csl.local")
        # Duplicate college code rejected
        dup_col = su_client.post("/api/organisations/colleges/", {"name": "Dup", "code": "alpha"}, format="json")
        self.assertEqual(dup_col.status_code, status.HTTP_400_BAD_REQUEST)

        # Department cannot move to another college after batches exist
        move_dept = su_client.patch(
            f"/api/organisations/departments/{self.dept1.id}/",
            {"college": str(self.college2.id)},
            format="json",
        )
        self.assertEqual(move_dept.status_code, status.HTTP_400_BAD_REQUEST)

        # Batch code stays immutable when name changes
        old_code = self.batch1.code
        upd_batch = su_client.patch(
            f"/api/organisations/batches/{self.batch1.id}/",
            {"name": "CSE 2026 Renamed", "code": "TAMPERED"},
            format="json",
        )
        self.assertEqual(upd_batch.status_code, status.HTTP_200_OK)
        self.batch1.refresh_from_db()
        self.assertEqual(self.batch1.code, old_code)
        self.assertEqual(self.batch1.name, "CSE 2026 Renamed")

        # Normal student edit cannot change batch
        bad_patch = su_client.patch(
            f"/api/admin/students/{self.student1.id}/",
            {"batch": str(self.batch2.id)},
            format="json",
        )
        self.assertEqual(bad_patch.status_code, status.HTTP_400_BAD_REQUEST)

        # Controlled administrative batch correction succeeds for a batch sharing the student's department & writes audit log
        from apps.organisations.models import Batch, BatchDepartment

        batch_alt = Batch.objects.create(
            college=self.college1,
            name="CSE 2026 Alt",
            lifecycle_status=Batch.LifecycleStatus.ACTIVE,
            is_active=True,
        )
        BatchDepartment.objects.create(batch=batch_alt, department=self.dept1)

        good_corr = su_client.post(
            f"/api/admin/students/{self.student1.id}/correct-batch/",
            {
                "batch_id": str(batch_alt.id),
                "reason": "Initial batch allocation typo during onboarding",
                "confirm_correction": True,
            },
            format="json",
        )
        self.assertEqual(good_corr.status_code, status.HTTP_200_OK)
        self.student1.refresh_from_db()
        self.assertEqual(self.student1.batch_id, batch_alt.id)
        self.assertTrue(AuditLog.objects.filter(action="STUDENT_BATCH_CORRECTED", target_id=str(self.student1.id)).exists())
