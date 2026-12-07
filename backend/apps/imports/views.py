import csv
import io
from pathlib import Path

from django.conf import settings
from django.contrib.auth.hashers import make_password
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
from apps.audit.services import log_audit
from apps.imports.models import ImportJob, ImportRow
from apps.imports.serializers import ImportJobSerializer, ImportRowSerializer, ImportValidateRequestSerializer
from apps.imports.services import (
    generate_student_import_password,
    guess_column_mapping,
    parse_uploaded_tabular_file,
    validate_import_rows,
)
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
            ],
            batch_size=500,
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
            ImportJob.objects.select_for_update(),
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
    mobile_col = (job.column_mapping or {}).get("mobile_number", "")

    def _persist_row_individually(row_obj: ImportRow, initial_password: str, mobile_clean: str = "") -> bool:
        nonlocal created_count, failed_count
        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    email=row_obj.email.strip().lower() if row_obj.email and row_obj.email.strip() else None,
                    full_name=row_obj.full_name,
                    role=User.Role.STUDENT,
                    password=initial_password,
                    is_active=True,
                    must_change_password=True,
                    onboarding_status=User.OnboardingStatus.ACTIVE,
                )
                student = StudentProfile.objects.create(
                    user=user,
                    batch=target_batch,
                    registration_number=row_obj.registration_number,
                    mobile_number=mobile_clean[:24],
                )
                row_obj.status = ImportRow.Status.CREATED
                row_obj.created_student = student
                row_obj.error_message = ""
                row_obj.save(update_fields=["status", "created_student", "error_message"])
                created_count += 1
                return True
        except IntegrityError:
            row_obj.status = ImportRow.Status.FAILED
            row_obj.error_message = "Duplicate email or registration number conflict at persistence."
            row_obj.save(update_fields=["status", "error_message"])
            failed_count += 1
            return False
        except Exception as exc:
            row_obj.status = ImportRow.Status.FAILED
            row_obj.error_message = str(exc)[:300]
            row_obj.save(update_fields=["status", "error_message"])
            failed_count += 1
            return False

    try:
        all_rows = list(job.rows.all().order_by("row_number"))
        skip_updates = []
        pending_rows = []

        for row in all_rows:
            if row.status == ImportRow.Status.CREATED:
                created_count += 1
            elif row.status in (ImportRow.Status.INVALID, ImportRow.Status.DUPLICATE, ImportRow.Status.SKIPPED):
                if row.status != ImportRow.Status.SKIPPED:
                    row.status = ImportRow.Status.SKIPPED
                    skip_updates.append(row)
                skipped_count += 1
            else:
                pending_rows.append(row)

        if skip_updates:
            ImportRow.objects.bulk_update(skip_updates, ["status"], batch_size=500)

        if pending_rows:
            candidate_emails = {r.email.strip().lower() for r in pending_rows if r.email}
            candidate_regs = {r.registration_number.strip().upper() for r in pending_rows if r.registration_number}
            existing_emails = set(User.objects.filter(email__in=candidate_emails).values_list("email", flat=True))
            existing_regs = set(
                StudentProfile.objects.filter(registration_number__in=candidate_regs).values_list("registration_number", flat=True)
            )
            seen_emails = set()
            seen_regs = set()

            prepared = []  # (row, raw_password, user_obj, profile_obj)
            failed_updates = []

            for row in pending_rows:
                email_norm = row.email.strip().lower() if (row.email and row.email.strip()) else None
                reg_norm = row.registration_number.strip().upper()
                if (
                    (email_norm is not None and (email_norm in existing_emails or email_norm in seen_emails))
                    or reg_norm in existing_regs
                    or reg_norm in seen_regs
                ):
                    row.status = ImportRow.Status.FAILED
                    row.error_message = "Duplicate email or registration number conflict at persistence."
                    failed_updates.append(row)
                    failed_count += 1
                    continue

                try:
                    mobile_raw = (row.raw_data or {}).get(mobile_col, "") if mobile_col else ""
                    mobile_clean = str(mobile_raw or "").strip()
                    if mobile_clean.startswith("'"):
                        mobile_clean = mobile_clean[1:].strip()
                    initial_password = generate_student_import_password(reg_norm, row.full_name)
                    hashed_password = make_password(initial_password)
                    user = User(
                        email=email_norm,
                        full_name=row.full_name.strip(),
                        role=User.Role.STUDENT,
                        password=hashed_password,
                        is_active=True,
                        must_change_password=True,
                        onboarding_status=User.OnboardingStatus.ACTIVE,
                    )
                    profile = StudentProfile(
                        user=user,
                        batch=target_batch,
                        registration_number=reg_norm,
                        mobile_number=mobile_clean[:24],
                    )
                    if email_norm is not None:
                        seen_emails.add(email_norm)
                    seen_regs.add(reg_norm)
                    prepared.append((row, initial_password, mobile_clean, user, profile))
                except Exception as exc:
                    row.status = ImportRow.Status.FAILED
                    row.error_message = str(exc)[:300]
                    failed_updates.append(row)
                    failed_count += 1

            if failed_updates:
                ImportRow.objects.bulk_update(failed_updates, ["status", "error_message"], batch_size=500)

            chunk_size = 100
            for idx in range(0, len(prepared), chunk_size):
                chunk = prepared[idx : idx + chunk_size]
                chunk_users = [item[3] for item in chunk]
                chunk_profiles = [item[4] for item in chunk]
                chunk_rows = [item[0] for item in chunk]
                try:
                    with transaction.atomic():
                        User.objects.bulk_create(chunk_users, batch_size=chunk_size)
                        StudentProfile.objects.bulk_create(chunk_profiles, batch_size=chunk_size)
                        for row_obj, _, _, _, profile_obj in chunk:
                            row_obj.status = ImportRow.Status.CREATED
                            row_obj.created_student = profile_obj
                            row_obj.error_message = ""
                        ImportRow.objects.bulk_update(
                            chunk_rows, ["status", "created_student", "error_message"], batch_size=chunk_size
                        )
                    created_count += len(chunk)
                except IntegrityError:
                    for row_obj, raw_pw, mobile_clean, _, _ in chunk:
                        _persist_row_individually(row_obj, raw_pw, mobile_clean)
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
        },
        request=request,
    )

    return Response(
        {
            "job": ImportJobSerializer(job).data,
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


class ImportSampleXlsxView(APIView):
    permission_classes = [IsSuperuserRole]

    def get(self, request):
        import openpyxl

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Students"
        headers = ["full_name", "registration_number", "email", "mobile_number"]
        ws.append(headers)
        rows = [
            ["Arun Kumar", "26CS1048", "", ""],
            ["Maria Joseph", "23CSEABX", "maria.joseph@example.com", "9876500002"],
            ["Karthik Rajan", "26CSE0003", "", "0987650003"],
        ]
        for r_idx, row in enumerate(rows, start=2):
            for c_idx, val in enumerate(row, start=1):
                cell = ws.cell(row=r_idx, column=c_idx, value=val)
                cell.number_format = "@"

        buf = io.BytesIO()
        wb.save(buf)
        response = HttpResponse(
            buf.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = 'attachment; filename="csl_student_import_template.xlsx"'
        return response
