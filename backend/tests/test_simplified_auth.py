import io
from unittest.mock import patch

import openpyxl
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from apps.accounts.models import PasswordSetupToken, User
from apps.audit.models import AuditLog
from apps.imports.models import ImportRow
from apps.students.models import StudentProfile
from tests.base import BasePlatformTestMixin


class SimplifiedAuthAndPasswordTests(BasePlatformTestMixin, APITestCase):
    def setUp(self):
        self.create_org_tree()

    def _login(self, identifier: str, password: str, *, login_type: str = "STAFF"):
        client = APIClient()
        payload = (
            {"login_type": "STUDENT", "registration_number": identifier, "password": password}
            if login_type == "STUDENT"
            else {"login_type": "STAFF", "email": identifier, "password": password}
        )
        resp = client.post("/api/auth/login/", payload, format="json")
        return resp, client

    # =========================================================================
    # 1. ACCOUNT CREATION WITH MANUAL PASSWORDS & IMMEDIATE LOGIN (NO EMAIL)
    # =========================================================================
    def test_account_creation_for_all_roles_is_immediately_usable_without_email(self):
        su = self.auth_client("super@csl.local")
        mail.outbox.clear()

        with patch("apps.accounts.utils.send_mail", side_effect=RuntimeError("SMTP unavailable")):
            # A. Create Super Admin
            sa_resp = su.post(
                "/api/admin/super-admins/",
                {
                    "full_name": "Second Superuser",
                    "email": "super2@csl.local",
                    "password": "SuperTwoPass!123",
                    "confirm_password": "SuperTwoPass!123",
                },
                format="json",
            )
            self.assertEqual(sa_resp.status_code, status.HTTP_201_CREATED)
            self.assertTrue(sa_resp.data["is_active"])
            self.assertEqual(sa_resp.data["onboarding_status"], User.OnboardingStatus.ACTIVE)
            self.assertFalse(sa_resp.data["must_change_password"])
            self.assertNotIn("password", sa_resp.data)

            # B. Create College Admin
            ca_resp = su.post(
                "/api/admin/college-admins/",
                {
                    "full_name": "Direct College Admin",
                    "email": "direct.ca@csl.local",
                    "college": str(self.college1.id),
                    "password": "CollegePass!123",
                    "confirm_password": "CollegePass!123",
                },
                format="json",
            )
            self.assertEqual(ca_resp.status_code, status.HTTP_201_CREATED)
            self.assertTrue(ca_resp.data["is_active"])
            self.assertEqual(ca_resp.data["onboarding_status"], User.OnboardingStatus.ACTIVE)
            self.assertFalse(ca_resp.data["must_change_password"])
            self.assertNotIn("password", ca_resp.data)

            # C. Create Tutor
            tut_resp = su.post(
                "/api/admin/tutors/",
                {
                    "full_name": "Direct Tutor",
                    "email": "direct.tutor@csl.local",
                    "batch_ids": [str(self.batch1.id)],
                    "password": "TutorDirect!123",
                    "confirm_password": "TutorDirect!123",
                },
                format="json",
            )
            self.assertEqual(tut_resp.status_code, status.HTTP_201_CREATED)
            self.assertTrue(tut_resp.data["is_active"])
            self.assertEqual(tut_resp.data["onboarding_status"], User.OnboardingStatus.ACTIVE)
            self.assertFalse(tut_resp.data["must_change_password"])
            self.assertNotIn("password", tut_resp.data)

        self.assertEqual(len(mail.outbox), 0)

        # Mismatched passwords must fail validation cleanly
        bad_ca = su.post(
            "/api/admin/college-admins/",
            {
                "full_name": "Mismatch CA",
                "email": "bad.ca@csl.local",
                "college": str(self.college1.id),
                "password": "StrongPassword!123",
                "confirm_password": "DifferentPassword!123",
            },
            format="json",
        )
        self.assertEqual(bad_ca.status_code, status.HTTP_400_BAD_REQUEST)

        # All three accounts log in immediately and access their role APIs without forced password change
        for email, pwd, check_url in [
            ("super2@csl.local", "SuperTwoPass!123", "/api/admin/super-admins/"),
            ("direct.ca@csl.local", "CollegePass!123", "/api/college-admin/overview/"),
            ("direct.tutor@csl.local", "TutorDirect!123", "/api/tutor/dashboard/"),
        ]:
            login_res, client = self._login(email, pwd)
            self.assertEqual(login_res.status_code, status.HTTP_200_OK)
            self.assertFalse(login_res.data["user"]["must_change_password"])
            client.credentials(HTTP_AUTHORIZATION=f"Bearer {login_res.data['access']}")
            self.assertEqual(client.get(check_url).status_code, status.HTTP_200_OK)

    # =========================================================================
    # 2. STUDENT CSV & XLSX IMPORT AUTO-PASSWORD GENERATION & VALIDATION
    # =========================================================================
    def test_csv_import_password_formula_leading_zeros_and_row_validation(self):
        su = self.auth_client("super@csl.local")
        mail.outbox.clear()

        csv_content = (
            "Full Name,Register Number,Email,Mobile Number\n"
            "Formula Exact,23CS1045,formula1@csl.local,9876543210\n"
            "Leading Zeros,0012,zeros@csl.local,0987650007\n"
            "Formatted Phone,23CS0099,fmt@csl.local,+91 98765-40042\n"
            "Missing Reg,,missingreg@csl.local,9876543211\n"
            "Short Reg,A12,shortreg@csl.local,9876543212\n"
            "Missing Mobile,23CS1046,missingmob@csl.local,\n"
            "Invalid Mobile Short,23CS1047,badmob1@csl.local,12345\n"
            "Invalid Mobile Alpha,23CS1048,badmob2@csl.local,98765ABCDE\n"
            "Existing Email,23CS1049,student1@csl.local,9876543213\n"
            "Dup In File,23CS1050,formula1@csl.local,9876543214\n"
        ).encode("utf-8")

        parse_resp = su.post(
            "/api/admin/imports/parse/",
            {"file": SimpleUploadedFile("roster.csv", csv_content, content_type="text/csv")},
            format="multipart",
        )
        self.assertEqual(parse_resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(parse_resp.data["suggested_mapping"]["mobile_number"], "Mobile Number")
        job_id = parse_resp.data["job"]["id"]

        val_resp = su.post(
            f"/api/admin/imports/{job_id}/validate/",
            {
                "column_mapping": parse_resp.data["suggested_mapping"],
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "batch_id": str(self.batch1.id),
            },
            format="json",
        )
        self.assertEqual(val_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(val_resp.data["summary"]["valid_rows"], 4)
        self.assertEqual(val_resp.data["summary"]["invalid_rows"], 4)
        self.assertEqual(val_resp.data["summary"]["duplicate_rows"], 2)

        with patch("apps.accounts.utils.send_mail", side_effect=RuntimeError("SMTP unavailable")):
            conf_resp = su.post(f"/api/admin/imports/{job_id}/confirm/")
        self.assertEqual(conf_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(conf_resp.data["job"]["created_count"], 4)
        self.assertEqual(conf_resp.data["job"]["skipped_count"], 6)
        self.assertEqual(len(mail.outbox), 0)

        # Verify generated passwords follow Last4Reg-First3Name, are Argon2 hashed, set must_change_password=True,
        # never leak in API/error CSV, and authenticate via registration_number only
        expected_creds = [
            ("23CS1045", "formula1@csl.local", "1045-For"),
            ("0012", "zeros@csl.local", "0012-Lea"),
            ("23CS0099", "fmt@csl.local", "0099-For"),
            ("23CS1046", "missingmob@csl.local", "1046-Mis"),
        ]
        for reg_no, email, raw_pw in expected_creds:
            u = User.objects.get(email=email)
            self.assertTrue(u.is_active)
            self.assertTrue(u.must_change_password)
            self.assertEqual(u.onboarding_status, User.OnboardingStatus.ACTIVE)
            self.assertTrue(u.password.startswith("argon2"))
            self.assertNotIn(raw_pw, str(conf_resp.data))

            login_res, _ = self._login(reg_no, raw_pw, login_type="STUDENT")
            self.assertEqual(login_res.status_code, status.HTTP_200_OK)
            email_login_res, _ = self._login(email, raw_pw, login_type="STAFF")
            self.assertEqual(email_login_res.status_code, status.HTTP_400_BAD_REQUEST)

        err_csv = su.get(f"/api/admin/imports/{job_id}/errors-csv/")
        self.assertEqual(err_csv.status_code, status.HTTP_200_OK)
        for _reg, _email, raw_pw in expected_creds:
            self.assertNotIn(raw_pw.encode(), err_csv.content)
        self.assertFalse(ImportRow.objects.filter(job_id=job_id, error_message__icontains="1045-For").exists())

    def test_xlsx_import_preserves_leading_zeros_and_strips_float_suffix(self):
        su = self.auth_client("super@csl.local")
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Students"
        ws.append(["Name", "RegNo", "Email", "Mobile"])
        ws.append(["Excel String Zero", "23CS0008", "xls1@csl.local", "0000120005"])
        ws.append(["Excel Numeric", 23001099, "xls2@csl.local", 9876541234.0])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)

        p = su.post(
            "/api/admin/imports/parse/",
            {
                "file": SimpleUploadedFile(
                    "excel_students.xlsx",
                    buf.read(),
                    content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
            format="multipart",
        )
        self.assertEqual(p.status_code, status.HTTP_201_CREATED)
        job_id = p.data["job"]["id"]
        v = su.post(
            f"/api/admin/imports/{job_id}/validate/",
            {
                "column_mapping": {
                    "full_name": "Name",
                    "registration_number": "RegNo",
                    "email": "Email",
                    "mobile_number": "Mobile",
                },
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "batch_id": str(self.batch1.id),
            },
            format="json",
        )
        self.assertEqual(v.status_code, status.HTTP_200_OK)
        c = su.post(f"/api/admin/imports/{job_id}/confirm/")
        self.assertEqual(c.status_code, status.HTTP_200_OK)
        self.assertEqual(c.data["job"]["created_count"], 2)

        # New formula: Last 4 chars of RegNo + "-" + First 3 alphabetic letters of Full Name
        self.assertEqual(self._login("23CS0008", "0008-Exc", login_type="STUDENT")[0].status_code, status.HTTP_200_OK)
        self.assertEqual(self._login("23001099", "1099-Exc", login_type="STUDENT")[0].status_code, status.HTTP_200_OK)
        # Student email login must be rejected
        self.assertEqual(self._login("xls1@csl.local", "0008-Exc", login_type="STAFF")[0].status_code, status.HTTP_400_BAD_REQUEST)

    # =========================================================================
    # 3. SUPER ADMIN PASSWORD MANAGEMENT & AUTHORIZATION GUARDS
    # =========================================================================
    def test_super_admin_can_reset_passwords_across_all_roles_and_old_passwords_fail(self):
        su = self.auth_client("super@csl.local")
        su2 = User.objects.create_superuser("su2@csl.local", "Second SU", "OldSuper!123")

        targets = [
            ("student", f"/api/admin/students/{self.student1.id}/reset-password/", self.student1.registration_number, "StrongPassword!123", "NewStud!999", self.student1_user.id, "STUDENT"),
            ("tutor", f"/api/admin/tutors/{self.tutor1.id}/reset-password/", "tutor1@csl.local", "StrongPassword!123", "NewTut!999", self.tutor1.id, "STAFF"),
            ("college_admin", f"/api/admin/college-admins/{self.cadmin1.id}/reset-password/", "cadmin1@csl.local", "StrongPassword!123", "NewCA!999", self.cadmin1_user.id, "STAFF"),
            ("super_admin", f"/api/admin/super-admins/{su2.id}/reset-password/", "su2@csl.local", "OldSuper!123", "NewSU2!999", su2.id, "STAFF"),
        ]

        with patch("apps.accounts.utils.send_mail", side_effect=RuntimeError("SMTP down")):
            for label, url, identifier, old_pw, new_pw, uid, ltype in targets:
                res = su.post(
                    url,
                    {"new_password": new_pw, "confirm_password": new_pw},
                    format="json",
                )
                self.assertEqual(res.status_code, status.HTTP_200_OK, msg=f"Failed reset for {label}")
                self.assertNotIn(new_pw, str(res.data))

                # Old password rejected, new password succeeds immediately
                self.assertEqual(self._login(identifier, old_pw, login_type=ltype)[0].status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(self._login(identifier, new_pw, login_type=ltype)[0].status_code, status.HTTP_200_OK)

                # Audit entry recorded with resetting admin and without plaintext password
                audit = AuditLog.objects.filter(
                    action="ADMIN_PASSWORD_RESET", target_id=str(uid)
                ).latest("created_at")
                self.assertEqual(audit.actor_id, self.superuser.id)
                self.assertNotIn(new_pw, str(audit.after_data))

        # Rescuing a legacy pre-simplification pending user activates them on password set
        legacy_tutor = User.objects.create_user(
            email="legacy.pending@csl.local",
            full_name="Legacy Pending",
            role=User.Role.TUTOR,
            is_active=False,
            must_change_password=True,
            onboarding_status=User.OnboardingStatus.PENDING_REGISTRATION,
        )
        rescue = su.post(
            f"/api/admin/tutors/{legacy_tutor.id}/reset-password/",
            {"new_password": "RescuePass!123", "confirm_password": "RescuePass!123"},
            format="json",
        )
        self.assertEqual(rescue.status_code, status.HTTP_200_OK)
        self.assertEqual(self._login("legacy.pending@csl.local", "RescuePass!123")[0].status_code, status.HTTP_200_OK)

        # Self-suspend protection for Super Admin
        self.assertEqual(
            su.post(f"/api/admin/super-admins/{self.superuser.id}/toggle-active/").status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_non_superusers_cannot_access_password_reset_or_superadmin_endpoints(self):
        endpoints = [
            f"/api/admin/students/{self.student1.id}/reset-password/",
            f"/api/admin/tutors/{self.tutor1.id}/reset-password/",
            f"/api/admin/college-admins/{self.cadmin1.id}/reset-password/",
            f"/api/admin/super-admins/{self.superuser.id}/reset-password/",
            "/api/admin/super-admins/",
        ]
        payload = {"new_password": "HijackPass!123", "confirm_password": "HijackPass!123"}

        # Anonymous blocked
        anon = APIClient()
        for url in endpoints:
            self.assertEqual(anon.post(url, payload, format="json").status_code, status.HTTP_401_UNAUTHORIZED)

        # Student, Tutor, College Admin blocked
        for role_email in ["student1@csl.local", "tutor1@csl.local", "cadmin1@csl.local"]:
            c = self.auth_client(role_email)
            for url in endpoints:
                self.assertEqual(c.post(url, payload, format="json").status_code, status.HTTP_403_FORBIDDEN)

    def test_forgot_password_and_email_token_endpoints_are_disabled_and_non_enumerating(self):
        mail.outbox.clear()
        anon = APIClient()

        r_existing = anon.post("/api/auth/password-reset/request/", {"email": "student1@csl.local"}, format="json")
        r_missing = anon.post("/api/auth/password-reset/request/", {"email": "nobody@csl.local"}, format="json")
        self.assertEqual(r_existing.status_code, status.HTTP_200_OK)
        self.assertEqual(r_missing.status_code, status.HTTP_200_OK)
        self.assertEqual(r_existing.data, r_missing.data)
        self.assertTrue(r_existing.data["disabled"])
        self.assertEqual(len(mail.outbox), 0)

        _, raw_tok, _ = PasswordSetupToken.issue_for_user(self.tutor1)
        self.assertEqual(
            anon.post(
                "/api/auth/setup-password/",
                {
                    "uid": str(self.tutor1.id),
                    "token": raw_tok,
                    "new_password": "BypassPass!123",
                    "confirm_password": "BypassPass!123",
                },
                format="json",
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_bulk_csv_import_ten_and_fifty_students_is_query_bounded_and_integrity_safe(self):
        su = self.auth_client("super@csl.local")

        # 1. Empty CSV rejected at parse stage
        empty_parse = su.post(
            "/api/admin/imports/parse/",
            {"file": SimpleUploadedFile("empty.csv", b"   \n", content_type="text/csv")},
            format="multipart",
        )
        self.assertEqual(empty_parse.status_code, status.HTTP_400_BAD_REQUEST)

        # 2. 50-student valid CSV verifies bounded query count via bulk_create & bulk_update (O(1) queries, not O(N)*5)
        rows = ["full_name,registration_number,email,mobile_number"]
        for i in range(1, 51):
            rows.append(f"Student {i},26CSE{i:04d},bulk{i}@example.com,987650{i:04d}")
        csv_bytes = "\n".join(rows).encode("utf-8")

        p = su.post(
            "/api/admin/imports/parse/",
            {"file": SimpleUploadedFile("bulk50.csv", csv_bytes, content_type="text/csv")},
            format="multipart",
        )
        self.assertEqual(p.status_code, status.HTTP_201_CREATED)
        job_id = p.data["job"]["id"]

        # Missing required column mapping (registration_number) fails validation cleanly
        bad_map = su.post(
            f"/api/admin/imports/{job_id}/validate/",
            {
                "column_mapping": {"full_name": "full_name", "email": "email"},
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "batch_id": str(self.batch1.id),
            },
            format="json",
        )
        self.assertEqual(bad_map.status_code, status.HTTP_400_BAD_REQUEST)

        v = su.post(
            f"/api/admin/imports/{job_id}/validate/",
            {
                "column_mapping": p.data["suggested_mapping"],
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "batch_id": str(self.batch1.id),
            },
            format="json",
        )
        self.assertEqual(v.status_code, status.HTTP_200_OK)
        self.assertEqual(v.data["summary"]["valid_rows"], 50)

        from django.db import connection as db_conn
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(db_conn) as qctx:
            conf = su.post(f"/api/admin/imports/{job_id}/confirm/")
        self.assertEqual(conf.status_code, status.HTTP_200_OK)
        self.assertEqual(conf.data["job"]["created_count"], 50)
        self.assertLessEqual(len(qctx), 25)
        self.assertEqual(self._login("26CSE0001", "0001-Stu", login_type="STUDENT")[0].status_code, status.HTTP_200_OK)
        self.assertEqual(self._login("26CSE0050", "0050-Stu", login_type="STUDENT")[0].status_code, status.HTTP_200_OK)

        # 3. Conflict inserted between validate & confirm does not abort valid rows or leave orphan User without StudentProfile
        csv2 = (
            "full_name,registration_number,email,mobile_number\n"
            "Conflict Late,26CSE0901,lateconflict@example.com,9876540901\n"
            "Healthy Late,26CSE0902,latehealthy@example.com,9876540902\n"
        ).encode("utf-8")
        p2 = su.post(
            "/api/admin/imports/parse/",
            {"file": SimpleUploadedFile("race.csv", csv2, content_type="text/csv")},
            format="multipart",
        )
        job2_id = p2.data["job"]["id"]
        su.post(
            f"/api/admin/imports/{job2_id}/validate/",
            {
                "column_mapping": p2.data["suggested_mapping"],
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "batch_id": str(self.batch1.id),
            },
            format="json",
        )
        # Simulate another request creating Conflict Late's email right before confirm
        User.objects.create_user(
            email="lateconflict@example.com",
            full_name="Pre Existing",
            role=User.Role.STUDENT,
            password="PrePassword!123",
        )
        conf2 = su.post(f"/api/admin/imports/{job2_id}/confirm/")
        self.assertEqual(conf2.status_code, status.HTTP_200_OK)
        self.assertEqual(conf2.data["job"]["created_count"], 1)
        self.assertEqual(conf2.data["job"]["failed_count"], 1)
        self.assertEqual(User.objects.filter(email="latehealthy@example.com").count(), 1)
        self.assertEqual(StudentProfile.objects.filter(registration_number="26CSE0902").count(), 1)
        self.assertEqual(User.objects.filter(role=User.Role.STUDENT, student_profile__isnull=True).count(), 1)  # only the manual User above without profile
