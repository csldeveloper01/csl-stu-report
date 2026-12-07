from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.imports.models import ImportJob, ImportRow
from apps.students.models import StudentProfile
from tests.base import BasePlatformTestMixin


class ImportConfirmRetryAndRecoveryTests(BasePlatformTestMixin, APITestCase):
    def setUp(self):
        self.create_org_tree()
        self.su = self.auth_client("super@csl.local")

    def _create_validated_job(self, csv_text: str, filename: str = "roster.csv") -> str:
        parse_res = self.su.post(
            "/api/admin/imports/parse/",
            {"file": SimpleUploadedFile(filename, csv_text.encode("utf-8"), content_type="text/csv")},
            format="multipart",
        )
        self.assertEqual(parse_res.status_code, status.HTTP_201_CREATED)
        job_id = parse_res.data["job"]["id"]
        val_res = self.su.post(
            f"/api/admin/imports/{job_id}/validate/",
            {
                "column_mapping": {"full_name": "full_name", "registration_number": "registration_number"},
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "batch_id": str(self.batch1.id),
            },
            format="json",
        )
        self.assertEqual(val_res.status_code, status.HTTP_200_OK)
        return job_id

    def test_confirm_duplicate_confirm_409_and_consistent_manual_vs_bulk_passwords(self):
        mail.outbox.clear()
        manual_res = self.su.post(
            "/api/admin/students/",
            {"full_name": "Arun Kumar", "registration_number": "26CS1048", "batch": str(self.batch1.id)},
            format="json",
        )
        self.assertEqual(manual_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(manual_res.data["generated_initial_password"], "1048-Aru")

        job_id = self._create_validated_job(
            "full_name,registration_number\n"
            "Maria Joseph,23CSEABX\n"
            "Rohan Verma,26CS1049\n"
        )
        conf_res = self.su.post(f"/api/admin/imports/{job_id}/confirm/")
        self.assertEqual(conf_res.status_code, status.HTTP_200_OK)
        self.assertEqual(conf_res.data["job"]["status"], ImportJob.Status.COMPLETED)
        self.assertEqual(conf_res.data["job"]["created_count"], 2)
        self.assertEqual(len(mail.outbox), 0)

        maria = User.objects.get(student_profile__registration_number="23CSEABX")
        self.assertTrue(maria.must_change_password)
        self.assertTrue(maria.check_password("EABX-Mar"))

        # Duplicate confirm returns 409 with job state & actionable details
        dup_conf = self.su.post(f"/api/admin/imports/{job_id}/confirm/")
        self.assertEqual(dup_conf.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(dup_conf.data["error"]["code"], "already_completed")
        self.assertEqual(dup_conf.data["job"]["status"], ImportJob.Status.COMPLETED)

    def test_fresh_vs_stale_processing_locks_and_partial_retry_idempotency(self):
        job_id = self._create_validated_job(
            "full_name,registration_number\n"
            "First Student,26CS2001\n"
            "Second Student,26CS2002\n"
            "Third Student,26CS2003\n"
            "Duplicate Student,26CS2003\n"
        )
        job = ImportJob.objects.get(id=job_id)

        # Simulate active PROCESSING lock -> BOTH confirm and retry return 409 without double execution
        job.status = ImportJob.Status.PROCESSING
        job.processing_started_at = timezone.now()
        job.save(update_fields=["status", "processing_started_at"])

        self.assertEqual(self.su.post(f"/api/admin/imports/{job_id}/confirm/").status_code, status.HTTP_409_CONFLICT)
        retry_active = self.su.post(f"/api/admin/imports/{job_id}/retry/")
        self.assertEqual(retry_active.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(retry_active.data["error"]["code"], "already_processing")

        # Simulate partial progress before worker stalled (> 3 minutes ago): First Student already created
        u1 = User.objects.create_user(
            email=None,
            full_name="First Student",
            role=User.Role.STUDENT,
            password="hashed_placeholder",
            must_change_password=True,
        )
        sp1 = StudentProfile.objects.create(user=u1, batch=self.batch1, registration_number="26CS2001")
        row1 = ImportRow.objects.get(job=job, registration_number="26CS2001")
        row1.status = ImportRow.Status.CREATED
        row1.created_student = sp1
        row1.save(update_fields=["status", "created_student"])

        row2 = ImportRow.objects.get(job=job, registration_number="26CS2002")
        row2.status = ImportRow.Status.FAILED
        row2.error_message = "Simulated prior failure"
        row2.save(update_fields=["status", "error_message"])

        job.processing_started_at = timezone.now() - timedelta(minutes=5)
        job.save(update_fields=["processing_started_at"])

        # Stale PROCESSING job recovers cleanly on retry without duplicating 26CS2001
        retry_stale = self.su.post(f"/api/admin/imports/{job_id}/retry/")
        self.assertEqual(retry_stale.status_code, status.HTTP_200_OK)
        self.assertEqual(retry_stale.data["job"]["status"], ImportJob.Status.PARTIAL)
        self.assertEqual(retry_stale.data["job"]["created_count"], 3)
        self.assertEqual(retry_stale.data["job"]["skipped_count"], 1)
        self.assertEqual(retry_stale.data["job"]["failed_count"], 0)
        self.assertEqual(StudentProfile.objects.filter(registration_number="26CS2001").count(), 1)
        self.assertEqual(StudentProfile.objects.filter(registration_number="26CS2002").count(), 1)
        self.assertEqual(StudentProfile.objects.filter(registration_number="26CS2003").count(), 1)

    def test_chunk_db_error_falls_back_row_by_row_and_fatal_error_returns_sanitized_500(self):
        job_id = self._create_validated_job(
            "full_name,registration_number\n"
            "Healthy Row,26CS3001\n"
            "Conflict Late,26CS3002\n"
        )
        # Insert 26CS3002 AFTER validation so DB raises conflict during chunk persistence
        late_user = User.objects.create_user(email=None, full_name="Existing", role=User.Role.STUDENT)
        StudentProfile.objects.create(user=late_user, batch=self.batch1, registration_number="26CS3002")

        conf = self.su.post(f"/api/admin/imports/{job_id}/confirm/")
        self.assertEqual(conf.status_code, status.HTTP_200_OK)
        self.assertEqual(conf.data["job"]["created_count"], 1)
        self.assertEqual(conf.data["job"]["failed_count"], 1)
        self.assertEqual(conf.data["job"]["status"], ImportJob.Status.PARTIAL)

        # Fatal unexpected DB error returns structured JSON 500 and resets job out of PROCESSING
        job2_id = self._create_validated_job(
            "full_name,registration_number\n"
            "Crash Test,26CS3009\n"
        )
        with patch("apps.imports.views.StudentProfile.objects.filter", side_effect=DatabaseError("Simulated DB outage")):
            err_res = self.su.post(f"/api/admin/imports/{job2_id}/confirm/")
        self.assertEqual(err_res.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
        self.assertEqual(err_res.data["error"]["code"], "import_execution_failed")
        self.assertEqual(err_res.data["error"]["details"]["job_id"], job2_id)
        job2 = ImportJob.objects.get(id=job2_id)
        self.assertEqual(job2.status, ImportJob.Status.FAILED)
        self.assertIsNone(job2.processing_started_at)
        self.assertIn("DatabaseError", job2.last_error)

    def test_row_limit_exceeded_returns_400_validation_error(self):
        rows = ["full_name,registration_number"]
        for i in range(1, 505):
            rows.append(f"Student {i},26CS{i:04d}")
        parse_res = self.su.post(
            "/api/admin/imports/parse/",
            {"file": SimpleUploadedFile("large.csv", "\n".join(rows).encode("utf-8"), content_type="text/csv")},
            format="multipart",
        )
        self.assertEqual(parse_res.status_code, status.HTTP_201_CREATED)
        job_id = parse_res.data["job"]["id"]
        val_res = self.su.post(
            f"/api/admin/imports/{job_id}/validate/",
            {
                "column_mapping": {"full_name": "full_name", "registration_number": "registration_number"},
                "college_id": str(self.college1.id),
                "department_id": str(self.dept1.id),
                "batch_id": str(self.batch1.id),
            },
            format="json",
        )
        self.assertEqual(val_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(val_res.data["error"]["code"], "row_limit_exceeded")
