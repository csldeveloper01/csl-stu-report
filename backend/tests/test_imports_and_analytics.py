import io

import openpyxl
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework import status
from rest_framework.test import APITestCase

from apps.students.models import StudentProfile
from tests.base import BasePlatformTestMixin


class ImportsAnalyticsAndE2ETests(BasePlatformTestMixin, APITestCase):
    def setUp(self):
        self.create_org_tree()

    def test_csv_import_partial_success_duplicate_prevention_and_error_report(self):
        su_client = self.auth_client("super@csl.local")
        csv_content = (
            "Name;RegNo;Email;Mobile\n"
            "Alice Johnson;ALPHA26010;alice@csl.local;9876543210\n"
            "Bob Invalid;;bob@csl.local;9876543211\n"
            "Dup Existing;ALPHA26001;student1@csl.local;9876543212\n"
            "Charlie BadEmail;ALPHA26011;not-an-email;9876543213\n"
            "Diana Prince;ALPHA26012;diana@csl.local;9876540009\n"
        ).encode("utf-8-sig")

        upload = SimpleUploadedFile("students.csv", csv_content, content_type="text/csv")
        parse_resp = su_client.post("/api/admin/imports/parse/", {"file": upload}, format="multipart")
        self.assertEqual(parse_resp.status_code, status.HTTP_201_CREATED)
        job_id = parse_resp.data["job"]["id"]
        self.assertEqual(parse_resp.data["job"]["detected_delimiter"], ";")

        val_resp = su_client.post(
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
        self.assertEqual(val_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(val_resp.data["summary"]["valid_rows"], 2)
        self.assertEqual(val_resp.data["summary"]["invalid_rows"], 2)
        self.assertEqual(val_resp.data["summary"]["duplicate_rows"], 1)

        conf_resp = su_client.post(f"/api/admin/imports/{job_id}/confirm/")
        self.assertEqual(conf_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(conf_resp.data["job"]["created_count"], 2)
        self.assertEqual(conf_resp.data["job"]["skipped_count"], 3)
        self.assertEqual(conf_resp.data["job"]["status"], "PARTIAL")
        self.assertTrue(StudentProfile.objects.filter(registration_number="ALPHA26010").exists())
        self.assertTrue(StudentProfile.objects.filter(registration_number="ALPHA26012").exists())

        err_csv = su_client.get(f"/api/admin/imports/{job_id}/errors-csv/")
        self.assertEqual(err_csv.status_code, status.HTTP_200_OK)
        self.assertIn(b"Bob Invalid", err_csv.content)

    def test_xlsx_import_with_sheet_selection_and_new_batch(self):
        su_client = self.auth_client("super@csl.local")
        wb = openpyxl.Workbook()
        ws1 = wb.active
        ws1.title = "Metadata"
        ws1.append(["Notes"])
        ws1.append(["Ignore"])

        ws2 = wb.create_sheet("CSE_Students")
        ws2.append(["Full Name", "Registration Number", "Email Address", "Mobile Number"])
        ws2.append(["Eve Adams", "ALPHA26020", "eve@csl.local", "9988770042"])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)

        upload = SimpleUploadedFile(
            "roster.xlsx",
            buf.read(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        parse_resp = su_client.post("/api/admin/imports/parse/", {"file": upload}, format="multipart")
        self.assertEqual(parse_resp.status_code, status.HTTP_201_CREATED)
        job_id = parse_resp.data["job"]["id"]
        self.assertEqual(parse_resp.data["job"]["available_sheets"], ["Metadata", "CSE_Students"])

        sheet_resp = su_client.post(
            f"/api/admin/imports/{job_id}/select-sheet/",
            {"sheet_name": "CSE_Students"},
            format="json",
        )
        self.assertEqual(sheet_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(sheet_resp.data["job"]["selected_sheet"], "CSE_Students")

        val_resp = su_client.post(
            f"/api/admin/imports/{job_id}/validate/",
            {
                "sheet_name": "CSE_Students",
                "column_mapping": {
                    "full_name": "Full Name",
                    "registration_number": "Registration Number",
                    "email": "Email Address",
                    "mobile_number": "Mobile Number",
                },
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "new_batch_name": "CSE Imported Cohort",
            },
            format="json",
        )
        self.assertEqual(val_resp.status_code, status.HTTP_200_OK)

        conf_resp = su_client.post(f"/api/admin/imports/{job_id}/confirm/")
        self.assertEqual(conf_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(conf_resp.data["job"]["created_count"], 1)
        self.assertIsNotNone(conf_resp.data["job"]["batch_code"])

    def test_college_admin_analytics_and_csv_report_export(self):
        ca_client = self.auth_client("cadmin1@csl.local")
        ov = ca_client.get("/api/college-admin/overview/")
        self.assertEqual(ov.status_code, status.HTTP_200_OK)
        self.assertEqual(ov.data["metrics"]["total_students"], 1)

        rep = ca_client.get("/api/college-admin/reports/?export=csv")
        self.assertEqual(rep.status_code, status.HTTP_200_OK)
        self.assertIn(b"ALPHA26001", rep.content)
        self.assertNotIn(b"BETA26001", rep.content)
