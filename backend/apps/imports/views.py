import csv
import io
from pathlib import Path

from django.conf import settings
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import PasswordSetupToken, User
from apps.accounts.permissions import IsSuperuserRole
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
        job = get_object_or_404(ImportJob, id=pk)
        if job.status in (ImportJob.Status.COMPLETED, ImportJob.Status.PARTIAL):
            return Response(
                {"error": {"code": "already_completed", "message": "This import job has already been executed.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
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


class ImportConfirmView(APIView):
    permission_classes = [IsSuperuserRole]

    def post(self, request, pk):
        job = get_object_or_404(ImportJob.objects.select_related("college", "department", "batch"), id=pk)
        if job.status != ImportJob.Status.VALIDATED:
            return Response(
                {"error": {"code": "not_validated", "message": "Import job must be validated before confirming.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        target_batch = job.batch
        if target_batch is None:
            if not job.department or not job.new_batch_name:
                return Response(
                    {"error": {"code": "missing_batch", "message": "Department and batch configuration missing.", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            with transaction.atomic():
                target_batch = Batch.objects.create(department=job.department, name=job.new_batch_name)
                job.batch = target_batch
                job.save(update_fields=["batch"])
                log_audit(
                    action="BATCH_CREATED_VIA_IMPORT",
                    target_type="Batch",
                    target_id=target_batch.id,
                    college_id=job.college_id,
                    batch_id=target_batch.id,
                    after_data={"name": target_batch.name, "code": target_batch.code},
                    request=request,
                )

        created_count = 0
        failed_count = 0
        skipped_count = 0
        setup_invitations = []

        for row in job.rows.all().order_by("row_number"):
            if row.status != ImportRow.Status.VALID:
                row.status = ImportRow.Status.SKIPPED
                row.save(update_fields=["status"])
                skipped_count += 1
                continue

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
                    _, _, setup_url = PasswordSetupToken.issue_for_user(user, purpose=PasswordSetupToken.Purpose.SETUP)
                    row.status = ImportRow.Status.CREATED
                    row.created_student = student
                    row.save(update_fields=["status", "created_student"])
                    created_count += 1
                    setup_invitations.append(
                        {
                            "full_name": user.full_name,
                            "registration_number": student.registration_number,
                            "email": user.email,
                            "setup_url": setup_url,
                        }
                    )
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

        # Send invitation emails outside row savepoints
        for inv in setup_invitations:
            send_mail(
                subject="CSL Platform — Student Account Invitation",
                message=(
                    f"Hello {inv['full_name']},\n\n"
                    f"Your CSL student account ({inv['registration_number']}) for batch {target_batch.name} is ready.\n"
                    f"Set your password here: {inv['setup_url']}\n"
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[inv["email"]],
                fail_silently=True,
            )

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
            action="STUDENTS_IMPORTED",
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
                "setup_invitations": setup_invitations,
                "rows": ImportRowSerializer(job.rows.all()[:500], many=True).data,
            }
        )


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
