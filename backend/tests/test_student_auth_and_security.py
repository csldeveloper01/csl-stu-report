import io
from unittest.mock import MagicMock

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from apps.accounts.migrations import (  # noqa: E402
    __name__ as _mig_pkg,
)
from apps.accounts.models import User
from apps.accounts.rls import clear_rls_context, get_active_rls_state, rls_context
from apps.audit.models import AuditLog
from apps.organisations.models import CollegeAdminProfile, TutorBatchAssignment
from apps.students.credentials import generate_student_initial_password, normalize_registration_number
from apps.students.models import StudentProfile
from tests.base import BasePlatformTestMixin


class StudentAuthCredentialsAndSecurityTests(BasePlatformTestMixin, APITestCase):
    def setUp(self):
        self.create_org_tree()

    def test_initial_password_formula_and_normalization_rules(self):
        self.assertEqual(normalize_registration_number("  26cs 1048  "), "26CS1048")
        self.assertEqual(generate_student_initial_password("26CS1048", "Arun Kumar"), "1048-Aru")
        self.assertEqual(generate_student_initial_password("23cseabx", "Maria Joseph"), "EABX-Mar")
        self.assertEqual(generate_student_initial_password("0012", "A. B. Kumar"), "0012-ABK")
        self.assertEqual(generate_student_initial_password(" 26CS-1048 ", "  aRUN  kUMAR "), "1048-aRU")

        with self.assertRaises(ValueError):
            generate_student_initial_password("A12", "Arun Kumar")
        with self.assertRaises(ValueError):
            generate_student_initial_password("26CS1048", "A1 B2")

    def test_student_requires_no_email_or_phone_while_staff_requires_email(self):
        with self.assertRaises(ValidationError):
            User.objects.create(
                email=None,
                full_name="Broken Tutor",
                role=User.Role.TUTOR,
            )
        # DB-level CheckConstraint chk_staff_requires_email rejects NULL email even bypassing save()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.bulk_create(
                    [User(email=None, full_name="Bulk Broken Tutor", role=User.Role.TUTOR)]
                )

        su = self.auth_client("super@csl.local")
        create_res = su.post(
            "/api/admin/students/",
            {
                "full_name": "Arun Kumar",
                "registration_number": "  26cs1048 ",
                "batch": str(self.batch1.id),
            },
            format="json",
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(create_res.data["registration_number"], "26CS1048")
        self.assertIsNone(create_res.data["email"])
        self.assertEqual(create_res.data["mobile_number"], "")
        self.assertTrue(create_res.data["must_change_password"])
        self.assertEqual(create_res.data["generated_initial_password"], "1048-Aru")

        # Duplicate normalized registration number is rejected cleanly
        dup_res = su.post(
            "/api/admin/students/",
            {
                "full_name": "Other Student",
                "registration_number": "26CS 1048",
                "batch": str(self.batch1.id),
            },
            format="json",
        )
        self.assertEqual(dup_res.status_code, status.HTTP_400_BAD_REQUEST)

        # Generated initial password NEVER leaks in subsequent list/detail/audit responses or DB
        sid = create_res.data["id"]
        list_res = su.get("/api/admin/students/")
        self.assertNotIn("1048-Aru", str(list_res.data))
        detail_res = su.get(f"/api/admin/students/{sid}/")
        self.assertNotIn("generated_initial_password", detail_res.data)
        self.assertNotIn("1048-Aru", str(detail_res.data))
        profile_res = su.get(f"/api/admin/students/{sid}/profile-details/")
        self.assertNotIn("1048-Aru", str(profile_res.data))
        audit_res = su.get("/api/audit/")
        self.assertNotIn("1048-Aru", str(audit_res.data))

        user_obj = User.objects.get(student_profile__id=sid)
        self.assertTrue(user_obj.password.startswith("argon2"))
        self.assertFalse(AuditLog.objects.filter(after_data__icontains="1048-Aru").exists())

    def test_student_regno_login_channel_anti_enumeration_and_forced_password_change(self):
        su = self.auth_client("super@csl.local")
        res = su.post(
            "/api/admin/students/",
            {
                "full_name": "Maria Joseph",
                "registration_number": "23CSEABX",
                "email": "maria.optional@csl.local",
                "batch": str(self.batch1.id),
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data["generated_initial_password"], "EABX-Mar")

        # 1. Student email login MUST be rejected cleanly, matching non-existent credential error
        c = APIClient()
        email_attempt = c.post(
            "/api/auth/login/",
            {"email": "maria.optional@csl.local", "password": "EABX-Mar"},
            format="json",
        )
        self.assertEqual(email_attempt.status_code, status.HTTP_400_BAD_REQUEST)

        unknown_reg = c.post(
            "/api/auth/login/",
            {"login_type": "STUDENT", "registration_number": "NOPE9999", "password": "EABX-Mar"},
            format="json",
        )
        wrong_pwd = c.post(
            "/api/auth/login/",
            {"login_type": "STUDENT", "registration_number": "23CSEABX", "password": "WrongPassword!"},
            format="json",
        )
        self.assertEqual(unknown_reg.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(wrong_pwd.status_code, status.HTTP_400_BAD_REQUEST)
        # Non-enumeration: identical message for unknown reg_no and wrong password
        self.assertEqual(unknown_reg.data["error"]["message"], wrong_pwd.data["error"]["message"])

        # 2. Student logs in with lowercase/whitespace registration_number + initial password
        login_res = c.post(
            "/api/auth/login/",
            {"login_type": "STUDENT", "registration_number": "  23cseabx ", "password": "EABX-Mar"},
            format="json",
        )
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        self.assertTrue(login_res.data["user"]["must_change_password"])
        initial_refresh = c.cookies["csl_refresh_token"].value
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {login_res.data['access']}")

        # 3. Operational student routes blocked (403) until password change; /me and /change-password allowed
        self.assertEqual(c.get("/api/auth/me/").status_code, status.HTTP_200_OK)
        self.assertEqual(c.get("/api/student/dashboard/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(c.get("/api/student/courses/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(c.get("/api/student/projects/").status_code, status.HTTP_403_FORBIDDEN)

        # 4. Change password clears flag, invalidates old refresh cookie, and unlocks portal
        chg = c.post(
            "/api/auth/change-password/",
            {
                "current_password": "EABX-Mar",
                "new_password": "MariaNewStrong!2026",
                "confirm_password": "MariaNewStrong!2026",
            },
            format="json",
        )
        self.assertEqual(chg.status_code, status.HTTP_200_OK)
        self.assertFalse(chg.data["user"]["must_change_password"])
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {chg.data['access']}")
        self.assertEqual(c.get("/api/student/dashboard/").status_code, status.HTTP_200_OK)

        # Old refresh token cannot be replayed
        replay = APIClient()
        replay.cookies["csl_refresh_token"] = initial_refresh
        self.assertEqual(replay.post("/api/auth/refresh/").status_code, status.HTTP_401_UNAUTHORIZED)

    def test_suspended_user_existing_access_token_rejected_on_every_request(self):
        su = self.auth_client("super@csl.local")
        s_client = self.auth_client(self.student1.registration_number)
        self.assertEqual(s_client.get("/api/student/dashboard/").status_code, status.HTTP_200_OK)

        # Superuser suspends student1
        tog = su.post(f"/api/admin/students/{self.student1.id}/toggle-active/")
        self.assertEqual(tog.status_code, status.HTTP_200_OK)

        # Existing unexpired JWT access token is immediately rejected (401)
        self.assertEqual(s_client.get("/api/auth/me/").status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(s_client.get("/api/student/dashboard/").status_code, status.HTTP_401_UNAUTHORIZED)

    def test_bulk_csv_import_without_email_or_mobile_and_password_suppression(self):
        su = self.auth_client("super@csl.local")
        csv_data = (
            b"Full Name,Registration Number\n"
            b"Arun Kumar,26CS1048\n"
            b"Maria Joseph,23CSEABX\n"
            b"Bad Name,26CS1050\n"
        )
        # "Bad Name" has 7 alpha letters -> valid; test short letters in row 3 instead
        csv_data = (
            b"Full Name,Registration Number\n"
            b"Arun Kumar,26CS1048\n"
            b"Maria Joseph,23CSEABX\n"
            b"A1,26CS1050\n"
        )
        p = su.post(
            "/api/admin/imports/parse/",
            {"file": SimpleUploadedFile("no_email_phone.csv", csv_data, content_type="text/csv")},
            format="multipart",
        )
        self.assertEqual(p.status_code, status.HTTP_201_CREATED)
        job_id = p.data["job"]["id"]

        v = su.post(
            f"/api/admin/imports/{job_id}/validate/",
            {
                "column_mapping": {"full_name": "Full Name", "registration_number": "Registration Number"},
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "batch_id": str(self.batch1.id),
            },
            format="json",
        )
        self.assertEqual(v.status_code, status.HTTP_200_OK)
        self.assertEqual(v.data["summary"]["valid_rows"], 2)
        self.assertEqual(v.data["summary"]["invalid_rows"], 1)

        conf = su.post(f"/api/admin/imports/{job_id}/confirm/")
        self.assertEqual(conf.status_code, status.HTTP_200_OK)
        self.assertEqual(conf.data["job"]["created_count"], 2)
        # Never expose passwords in bulk import response
        self.assertNotIn("1048-Aru", str(conf.data))
        self.assertNotIn("EABX-Mar", str(conf.data))
        self.assertNotIn("generated_initial_password", str(conf.data))

        s_arun = StudentProfile.objects.select_related("user").get(registration_number="26CS1048")
        self.assertIsNone(s_arun.user.email)
        self.assertEqual(s_arun.mobile_number, "")
        self.assertTrue(s_arun.user.must_change_password)

        c = APIClient()
        login_res = c.post(
            "/api/auth/login/",
            {"login_type": "STUDENT", "registration_number": "26CS1048", "password": "1048-Aru"},
            format="json",
        )
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)

        # Sample XLSX template endpoint streams a valid workbook matching the minimal schema
        xlsx_res = su.get("/api/admin/imports/sample-xlsx/")
        self.assertEqual(xlsx_res.status_code, status.HTTP_200_OK)
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(xlsx_res.content))
        ws = wb.active
        headers = [ws.cell(1, col).value for col in range(1, 5)]
        self.assertEqual(headers, ["full_name", "registration_number", "email", "mobile_number"])
        self.assertEqual(ws.cell(2, 2).value, "26CS1048")
        self.assertEqual(ws.cell(4, 4).value, "0987650003")

    def test_mass_assignment_and_rbac_idor_protection(self):
        s_client = self.auth_client(self.student1.registration_number)
        # Student tries to escalate privileges via PATCH /api/auth/me/
        esc = s_client.patch(
            "/api/auth/me/",
            {
                "full_name": "Student One Updated",
                "role": "SUPERUSER",
                "is_superuser": True,
                "is_staff": True,
                "is_active": False,
                "must_change_password": False,
                "email": "hijack@csl.local",
            },
            format="json",
        )
        self.assertEqual(esc.status_code, status.HTTP_200_OK)
        self.student1_user.refresh_from_db()
        self.assertEqual(self.student1_user.full_name, "Student One Updated")
        self.assertEqual(self.student1_user.role, User.Role.STUDENT)
        self.assertFalse(self.student1_user.is_superuser)
        self.assertFalse(self.student1_user.is_staff)
        self.assertEqual(self.student1_user.email, "student1@csl.local")

        # Super Admin edit endpoint ignores attempts to reassign batch directly or clear must_change_password
        su = self.auth_client("super@csl.local")
        su.patch(
            f"/api/admin/students/{self.student1.id}/",
            {
                "full_name": "Student One Edited",
                "registration_number": "ALPHA26001",
                "batch": str(self.batch2.id),
                "must_change_password": False,
            },
            format="json",
        )
        self.student1.refresh_from_db()
        self.assertEqual(self.student1.batch_id, self.batch1.id)

        # Student cannot access admin or other-student tutor views
        self.assertEqual(s_client.get(f"/api/tutor/students/{self.student2.id}/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(s_client.get("/api/admin/students/").status_code, status.HTTP_403_FORBIDDEN)

        # Tutor 1 (batch1 only) cannot read batch2 student
        t1_client = self.auth_client("tutor1@csl.local")
        self.assertEqual(t1_client.get(f"/api/tutor/students/{self.student2.id}/").status_code, status.HTTP_404_NOT_FOUND)

    def test_rls_middleware_and_postgresql_policy_migration_structure(self):
        clear_rls_context()
        self.assertEqual(get_active_rls_state()["role"], "")

        # Nested rls_context cleanly restores previous state even if an error is raised
        with rls_context(role="STUDENT", user_id=str(self.student1_user.id)):
            self.assertEqual(get_active_rls_state()["role"], "STUDENT")
            with self.assertRaises(RuntimeError):
                with rls_context(role="AUTH_LOOKUP"):
                    self.assertEqual(get_active_rls_state()["role"], "AUTH_LOOKUP")
                    raise RuntimeError("boom")
            self.assertEqual(get_active_rls_state()["role"], "STUDENT")
        self.assertEqual(get_active_rls_state()["role"], "")

        # After an authenticated HTTP request finishes, RLSContextMiddleware guarantees clean reset
        s_client = self.auth_client(self.student1.registration_number)
        self.assertEqual(s_client.get("/api/student/dashboard/").status_code, status.HTTP_200_OK)
        self.assertEqual(get_active_rls_state()["role"], "")
        self.assertEqual(get_active_rls_state()["student_id"], "")

        # Inspect and exercise PostgreSQL RLS migration forward & reverse logic cleanly
        import importlib

        rls_mig = importlib.import_module("apps.accounts.migrations.0005_postgresql_rls")
        sql_blob = "\n".join(rls_mig.POSTGRESQL_RLS_STATEMENTS)
        for tbl in rls_mig.RLS_TABLES:
            self.assertIn(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;", sql_blob)
            self.assertIn(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;", sql_blob)
            self.assertIn(f"ON {tbl} FOR SELECT", sql_blob)
            self.assertIn(f"ON {tbl} FOR INSERT", sql_blob)

        mock_schema = MagicMock()
        mock_cursor = MagicMock()
        mock_schema.connection.vendor = "postgresql"
        mock_schema.connection.cursor.return_value.__enter__.return_value = mock_cursor
        rls_mig.apply_postgresql_rls(None, mock_schema)
        self.assertEqual(mock_cursor.execute.call_count, len(rls_mig.POSTGRESQL_RLS_STATEMENTS))

        mock_cursor.execute.reset_mock()
        rls_mig.revert_postgresql_rls(None, mock_schema)
        self.assertEqual(mock_cursor.execute.call_count, len(rls_mig.POSTGRESQL_RLS_REVERT_STATEMENTS))
