import csv
import io
from pathlib import Path

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import IsSuperuserRole
from apps.accounts.utils import issue_password_setup_invitation
from apps.audit.services import log_audit
from apps.imports.models import ImportJob, ImportRow
from apps.imports.serializers import ImportJobSerializer, ImportRowSerializer, ImportValidateRequestSerializer
from apps.imports.services import guess_column_mapping, parse_uploaded_tabular_file, validate_import_rows
from apps.organisations.models import Batch, College, Department
from apps.students.models import StudentProfile


class ImportHistoryListView(generics.ListAPIView):
    permission_classes = [IsSuperuserRole]
    serializer_class = ImportJobSerializer

    def get_queryset(self):
        return ImportJob.objects.select_related("uploaded_by", "college", "department", "batch").order_by("-created_at")


class ImportDetailView(APIView):
    permission_classes = [IsSuperuserRole]

    def get(self, request, pk):
        job = get_object_or_404(
            ImportJob.objects.select_related("uploaded_by", "college", "department", "batch"), id=pk
        )
        rows = job.rows.all().order_by("row_number")[:500]
        return Response(
            {
                "job": ImportJobSerializer(job).data,
                "rows": ImportRowSerializer(rows, many=True).data,
            }
        )


class ImportParseView(APIView):
    permission_classes = [IsSuperuserRole]
    parser_classes = [MultiPartParser]

    def post(self, request):
        upload = request.FILES.get("file")
        if not upload:
            return Response(
                {"error": {"code": "missing_file", "message": "Upload a CSV or XLSX file.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if upload.size > settings.MAX_UPLOAD_SIZE_BYTES:
            return Response(
                {"error": {"code": "file_too_large", "message": f"File exceeds {settings.MAX_UPLOAD_SIZE_MB} MB limit.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ext = Path(upload.name).suffix.lower()
        if ext == ".csv":
            file_type = ImportJob.FileType.CSV
        elif ext in (".xlsx", ".xlsm"):
            file_type = ImportJob.FileType.XLSX
        else:
            return Response(
                {"error": {"code": "unsupported_format", "message": "Only CSV and XLSX files are supported.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        sheet_name = request.data.get("sheet_name") or None
        job = ImportJob.objects.create(
            uploaded_by=request.user,
            original_filename=upload.name,
            file_type=file_type,
            uploaded_file=upload,
            status=ImportJob.Status.PARSED,
        )

        try:
            parsed = parse_uploaded_tabular_file(job.uploaded_file.path, file_type, sheet_name=sheet_name)
        except Exception as exc:
            job.status = ImportJob.Status.FAILED
            job.save(update_fields=["status"])
            raise exc

        job.detected_encoding = parsed["encoding"]
        job.detected_delimiter = parsed["delimiter"]
        job.available_sheets = parsed["available_sheets"]
        job.selected_sheet = parsed["selected_sheet"]
        job.headers = parsed["headers"]
        job.column_mapping = guess_column_mapping(parsed["headers"])
        job.total_rows = len(parsed["rows"])
        job.save()

        return Response(
            {
                "job": ImportJobSerializer(job).data,
                "suggested_mapping": job.column_mapping,
                "sample_rows": parsed["rows"][:10],
            },
            status=status.HTTP_201_CREATED,
        )


class ImportSelectSheetView(APIView):
    permission_classes = [IsSuperuserRole]

    def post(self, request, pk):
        job = get_object_or_404(ImportJob, id=pk)
        if job.file_type != ImportJob.FileType.XLSX:
            return Response(
                {"error": {"code": "not_xlsx", "message": "Sheet selection is only applicable to XLSX files.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        sheet_name = request.data.get("sheet_name")
        if sheet_name not in (job.available_sheets or []):
            return Response(
                {"error": {"code": "invalid_sheet", "message": "Selected worksheet does not exist in workbook.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        parsed = parse_uploaded_tabular_file(job.uploaded_file.path, job.file_type, sheet_name=sheet_name)
        job.selected_sheet = parsed["selected_sheet"]
        job.headers = parsed["headers"]
        job.column_mapping = guess_column_mapping(parsed["headers"])
        job.total_rows = len(parsed["rows"])
        job.save()
        return Response(
            {
                "job": ImportJobSerializer(job).data,
                "suggested_mapping": job.column_mapping,
                "sample_rows": parsed["rows"][:10],
            }
        )


class ImportValidateView(APIView):
    permission_classes = [IsSuperuserRole]

    @transaction.atomic
    def post(self, request, pk):
        job = get_object_or_404(ImportJob.objects.select_for_update(), id=pk)
        if job.status in (ImportJob.Status.PROCESSING, ImportJob.Status.COMPLETED, ImportJob.Status.PARTIAL):
            return Response(
                {"error": {"code": "already_executed", "message": "This import job has already been executed or is currently processing.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )

        serializer = ImportValidateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        college = get_object_or_404(College, id=data["college_id"], is_active=True)
        department = get_object_or_404(Department, id=data["department_id"], college=college, is_active=True)
        batch = None
        if data.get("batch_id"):
            batch = get_object_or_404(Batch, id=data["batch_id"], department=department, is_active=True)

        sheet = data.get("sheet_name") or job.selected_sheet or None
        parsed = parse_uploaded_tabular_file(job.uploaded_file.path, job.file_type, sheet_name=sheet)
        validated_rows = validate_import_rows(parsed["rows"], data["column_mapping"])

        job.rows.all().delete()
        ImportRow.objects.bulk_create(
            [
                ImportRow(
                    job=job,
                    row_number=r["row_number"],
                    raw_data=r["raw_data"],
                    full_name=r["full_name"],
                    registration_number=r["registration_number"],
                    email=r["email"],
                    status=r["status"],
                    error_message=r["error_message"],
                )
                for r in validated_rows
            ]
        )

        valid_count = sum(1 for r in validated_rows if r["status"] == "VALID")
        invalid_count = sum(1 for r in validated_rows if r["status"] == "INVALID")
        duplicate_count = sum(1 for r in validated_rows if r["status"] == "DUPLICATE")

        job.selected_sheet = parsed["selected_sheet"]
        job.column_mapping = data["column_mapping"]
        job.college = college
        job.department = department
        job.batch = batch
        job.new_batch_name = data.get("new_batch_name", "").strip() if not batch else ""
        job.total_rows = len(validated_rows)
        job.valid_rows = valid_count
        job.status = ImportJob.Status.VALIDATED
        job.save()

        return Response(
            {
                "job": ImportJobSerializer(job).data,
                "summary": {
                    "total_rows": len(validated_rows),
                    "valid_rows": valid_count,
                    "invalid_rows": invalid_count,
                    "duplicate_rows": duplicate_count,
                },
                "rows": ImportRowSerializer(job.rows.all()[:500], many=True).data,
            }
        )


def _execute_import_job(job_id, request, *, allow_retry: bool = False) -> Response:
    """Atomically claim ImportJob and execute row persistence idempotently without leaking tokens."""
    with transaction.atomic():
        job = get_object_or_404(
            ImportJob.objects.select_for_update().select_related("college", "department", "batch"),
            id=job_id,
        )
        if job.status == ImportJob.Status.PROCESSING and not allow_retry:
            return Response(
                {"error": {"code": "already_processing", "message": "Import job is already being processed.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )
        if job.status == ImportJob.Status.COMPLETED:
            return Response(
                {"error": {"code": "already_completed", "message": "Import job has already completed.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )
        allowed_statuses = (
            (ImportJob.Status.VALIDATED, ImportJob.Status.PARTIAL, ImportJob.Status.FAILED, ImportJob.Status.PROCESSING)
            if allow_retry
            else (ImportJob.Status.VALIDATED,)
        )
        if job.status not in allowed_statuses:
            return Response(
                {
                    "error": {
                        "code": "invalid_job_status",
                        "message": f"Import job cannot be executed from status {job.status}.",
                        "details": None,
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )

        target_batch = job.batch
        if target_batch is None:
            if not job.department or not job.new_batch_name:
                return Response(
                    {"error": {"code": "missing_batch", "message": "Department and batch configuration missing.", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            target_batch = Batch.objects.create(department=job.department, name=job.new_batch_name)
            job.batch = target_batch
            log_audit(
                action="BATCH_CREATED_VIA_IMPORT",
                target_type="Batch",
                target_id=target_batch.id,
                college_id=job.college_id,
                batch_id=target_batch.id,
                after_data={"name": target_batch.name, "code": target_batch.code},
                request=request,
            )

        job.status = ImportJob.Status.PROCESSING
        job.save(update_fields=["batch", "status"])

    created_count = 0
    failed_count = 0
    skipped_count = 0
    newly_created_users: list[tuple[User, str]] = []
    email_sent = 0
    email_failed = 0

    try:
        for row in job.rows.all().order_by("row_number"):
            if row.status == ImportRow.Status.CREATED:
                created_count += 1
                continue
            if row.status in (ImportRow.Status.INVALID, ImportRow.Status.DUPLICATE, ImportRow.Status.SKIPPED):
                if row.status != ImportRow.Status.SKIPPED:
                    row.status = ImportRow.Status.SKIPPED
                    row.save(update_fields=["status"])
                skipped_count += 1
                continue

            # Process VALID rows (or FAILED rows during explicit retry)
            try:
                with transaction.atomic():
                    user = User.objects.create_user(
                        email=row.email,
                        full_name=row.full_name,
                        role=User.Role.STUDENT,
                        is_active=True,
                        must_change_password=True,
                    )
                    student = StudentProfile.objects.create(
                        user=user,
                        batch=target_batch,
                        registration_number=row.registration_number,
                    )
                    row.status = ImportRow.Status.CREATED
                    row.created_student = student
                    row.error_message = ""
                    row.save(update_fields=["status", "created_student", "error_message"])
                    created_count += 1
                    newly_created_users.append((user, student.registration_number))
            except IntegrityError:
                row.status = ImportRow.Status.FAILED
                row.error_message = "Duplicate email or registration number conflict at persistence."
                row.save(update_fields=["status", "error_message"])
                failed_count += 1
            except Exception as exc:
                row.status = ImportRow.Status.FAILED
                row.error_message = str(exc)[:300]
                row.save(update_fields=["status", "error_message"])
                failed_count += 1

        for user, reg_no in newly_created_users:
            ok = issue_password_setup_invitation(
                user,
                subject="CSL Platform — Student Account Invitation",
                body_prefix=f"Hello {user.full_name},\n\nYour CSL student account ({reg_no}) for batch {target_batch.name} is ready.",
            )
            if ok:
                email_sent += 1
            else:
                email_failed += 1
    except Exception:
        job.created_count = job.rows.filter(status=ImportRow.Status.CREATED).count()
        job.failed_count = job.rows.filter(status=ImportRow.Status.FAILED).count()
        job.skipped_count = job.rows.filter(status=ImportRow.Status.SKIPPED).count()
        job.status = ImportJob.Status.PARTIAL if job.created_count > 0 else ImportJob.Status.FAILED
        job.save(update_fields=["created_count", "failed_count", "skipped_count", "status"])
        raise

    job.created_count = created_count
    job.failed_count = failed_count
    job.skipped_count = skipped_count
    job.completed_at = timezone.now()
    if created_count == 0 and (failed_count > 0 or skipped_count > 0):
        job.status = ImportJob.Status.FAILED
    elif failed_count > 0 or skipped_count > 0:
        job.status = ImportJob.Status.PARTIAL
    else:
        job.status = ImportJob.Status.COMPLETED
    job.save()

    log_audit(
        action="STUDENTS_IMPORTED" if not allow_retry else "STUDENTS_IMPORT_RETRIED",
        target_type="ImportJob",
        target_id=job.id,
        college_id=job.college_id,
        batch_id=target_batch.id,
        after_data={
            "filename": job.original_filename,
            "created_count": created_count,
            "failed_count": failed_count,
            "skipped_count": skipped_count,
            "email_sent": email_sent,
            "email_failed": email_failed,
        },
        request=request,
    )

    return Response(
        {
            "job": ImportJobSerializer(job).data,
            "email_delivery": {"sent": email_sent, "failed": email_failed},
            "rows": ImportRowSerializer(job.rows.all()[:500], many=True).data,
        }
    )


class ImportConfirmView(APIView):
    permission_classes = [IsSuperuserRole]

    def post(self, request, pk):
        return _execute_import_job(pk, request, allow_retry=False)


class ImportRetryView(APIView):
    permission_classes = [IsSuperuserRole]

    def post(self, request, pk):
        return _execute_import_job(pk, request, allow_retry=True)


class ImportErrorReportCsvView(APIView):
    permission_classes = [IsSuperuserRole]

    def get(self, request, pk):
        job = get_object_or_404(ImportJob, id=pk)
        bad_rows = job.rows.exclude(status__in=[ImportRow.Status.CREATED, ImportRow.Status.VALID]).order_by("row_number")

        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["row_number", "full_name", "registration_number", "email", "status", "reason"])
        for r in bad_rows:
            writer.writerow([r.row_number, r.full_name, r.registration_number, r.email, r.status, r.error_message])

        response = HttpResponse(buffer.getvalue(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="import_errors_{job.id}.csv"'
        return response
