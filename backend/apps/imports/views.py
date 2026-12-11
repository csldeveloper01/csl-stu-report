import csv
import io
import logging
from pathlib import Path

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import DatabaseError, IntegrityError, close_old_connections, transaction
from django.db.models import Count
from django.db.models.functions import Lower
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
from apps.imports.serializers import (
    STALE_PROCESSING_SECONDS,
    ImportJobSerializer,
    ImportRowSerializer,
    ImportValidateRequestSerializer,
)

logger = logging.getLogger(__name__)
MAX_SYNC_IMPORT_ROWS = 500
IMPORT_EXEC_CHUNK_SIZE = 50
from apps.imports.services import (
    analyze_import_departments,
    generate_student_import_password,
    generate_unique_department_code,
    guess_column_mapping,
    normalize_department_name,
    parse_uploaded_tabular_file,
    validate_import_rows,
)
from apps.organisations.models import Batch, BatchDepartment, College, Department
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
        department = None
        if data.get("department_id"):
            department = get_object_or_404(Department, id=data["department_id"], college=college, is_active=True)
        dept_col = (data.get("column_mapping") or {}).get("department", "")
        if not department and not dept_col:
            return Response(
                {
                    "error": {
                        "code": "department_required",
                        "message": "Select a target department or map a department column from your file.",
                        "details": None,
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        batch = None
        if data.get("batch_id"):
            batch = Batch.objects.filter(id=data["batch_id"]).select_related("college").first()
            if batch is None:
                return Response(
                    {"error": {"code": "batch_not_found", "message": "Selected batch does not exist.", "details": None}},
                    status=status.HTTP_404_NOT_FOUND,
                )
            if batch.college_id != college.id:
                return Response(
                    {
                        "error": {
                            "code": "batch_college_mismatch",
                            "message": "Selected batch does not belong to the chosen college.",
                            "details": None,
                        }
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if department and not dept_col and not batch.departments.filter(id=department.id).exists():
                return Response(
                    {
                        "error": {
                            "code": "batch_department_mismatch",
                            "message": "Selected batch is not associated with the chosen department and college.",
                            "details": None,
                        }
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if batch.lifecycle_status not in (
                Batch.LifecycleStatus.DRAFT,
                Batch.LifecycleStatus.INACTIVE,
                Batch.LifecycleStatus.ACTIVE,
            ):
                return Response(
                    {
                        "error": {
                            "code": "ineligible_batch_status",
                            "message": (
                                f"Students cannot be imported into a {batch.lifecycle_status} batch. "
                                "Only DRAFT, INACTIVE (Preparing), or ACTIVE batches are eligible."
                            ),
                            "details": {"lifecycle_status": batch.lifecycle_status},
                        }
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        sheet = data.get("sheet_name") or job.selected_sheet or None
        parsed = parse_uploaded_tabular_file(job.uploaded_file.path, job.file_type, sheet_name=sheet)
        if len(parsed["rows"]) > MAX_SYNC_IMPORT_ROWS:
            return Response(
                {
                    "error": {
                        "code": "row_limit_exceeded",
                        "message": f"Maximum {MAX_SYNC_IMPORT_ROWS} rows are supported per import file (found {len(parsed['rows'])}). Please split larger rosters into batches of up to {MAX_SYNC_IMPORT_ROWS} students.",
                        "details": {"max_rows": MAX_SYNC_IMPORT_ROWS, "row_count": len(parsed["rows"])},
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        validated_rows = validate_import_rows(parsed["rows"], data["column_mapping"])
        dept_analysis = analyze_import_departments(validated_rows, college)

        if not department:
            missing_dept_rows = [
                r["row_number"]
                for r in validated_rows
                if r["status"] == "VALID" and not r.get("department_name")
            ]
            if missing_dept_rows:
                return Response(
                    {
                        "error": {
                            "code": "missing_row_department",
                            "message": f"Row(s) {', '.join(map(str, missing_dept_rows[:5]))} have an empty department value. Select a fallback target department or fill all department cells.",
                            "details": {"rows": missing_dept_rows[:20]},
                        }
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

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
                "department_resolution": dept_analysis,
                "rows": ImportRowSerializer(job.rows.all()[:500], many=True).data,
            }
        )


def _recalculate_job_counts(job: ImportJob) -> tuple[int, int, int]:
    counts = {
        row["status"]: row["cnt"]
        for row in job.rows.values("status").annotate(cnt=Count("id"))
    }
    return (
        counts.get(ImportRow.Status.CREATED, 0),
        counts.get(ImportRow.Status.FAILED, 0),
        counts.get(ImportRow.Status.SKIPPED, 0),
    )


def _execute_import_job(job_id, request, *, allow_retry: bool = False) -> Response:
    """Atomically claim ImportJob and execute row persistence idempotently in safe chunks."""
    with transaction.atomic():
        job = get_object_or_404(
            ImportJob.objects.select_for_update(),
            id=job_id,
        )
        is_stale_processing = (
            job.status == ImportJob.Status.PROCESSING
            and (
                job.processing_started_at is None
                or (timezone.now() - job.processing_started_at).total_seconds() >= STALE_PROCESSING_SECONDS
            )
        )
        if job.status == ImportJob.Status.COMPLETED:
            return Response(
                {
                    "error": {
                        "code": "already_completed",
                        "message": "Import job has already completed.",
                        "details": {"status": job.status, "created_count": job.created_count},
                    },
                    "job": ImportJobSerializer(job).data,
                },
                status=status.HTTP_409_CONFLICT,
            )
        if job.status == ImportJob.Status.PROCESSING and (not allow_retry or not is_stale_processing):
            return Response(
                {
                    "error": {
                        "code": "already_processing",
                        "message": (
                            "Import job is currently being processed. Please wait for it to finish."
                            if not is_stale_processing
                            else "Import job is stuck in PROCESSING state. Use Retry to recover remaining rows."
                        ),
                        "details": {
                            "status": job.status,
                            "is_stale_processing": is_stale_processing,
                            "processing_started_at": job.processing_started_at.isoformat() if job.processing_started_at else None,
                        },
                    },
                    "job": ImportJobSerializer(job).data,
                },
                status=status.HTTP_409_CONFLICT,
            )
        if not allow_retry and job.status != ImportJob.Status.VALIDATED:
            return Response(
                {
                    "error": {
                        "code": "invalid_job_status",
                        "message": f"Import job is in {job.status} status. Use Retry to process remaining rows.",
                        "details": {"status": job.status},
                    },
                    "job": ImportJobSerializer(job).data,
                },
                status=status.HTTP_409_CONFLICT,
            )
        if allow_retry and job.status not in (
            ImportJob.Status.VALIDATED,
            ImportJob.Status.PARTIAL,
            ImportJob.Status.FAILED,
        ) and not is_stale_processing:
            return Response(
                {
                    "error": {
                        "code": "invalid_job_status",
                        "message": f"Import job cannot be retried from status {job.status}.",
                        "details": {"status": job.status},
                    },
                    "job": ImportJobSerializer(job).data,
                },
                status=status.HTTP_409_CONFLICT,
            )

        # Lock parent college to prevent concurrent duplicate department creation
        if job.college_id:
            College.objects.select_for_update().filter(id=job.college_id).first()

        col_map = dict(job.column_mapping or {})
        dept_col = col_map.get("department", "")
        raw_resolutions = request.data.get("department_resolutions")
        if isinstance(raw_resolutions, dict):
            resolutions = {normalize_department_name(k).casefold(): v for k, v in raw_resolutions.items() if k}
            col_map["_department_resolutions"] = resolutions
        else:
            resolutions = col_map.get("_department_resolutions") or {}

        existing_by_key = {
            normalize_department_name(d.name).casefold(): d
            for d in Department.objects.filter(college=job.college).order_by("name")
        }
        resolved_by_key: dict[str, Department] = {}
        unresolved_names: list[str] = []

        if dept_col:
            rows_to_check = job.rows.filter(status__in=[ImportRow.Status.VALID, ImportRow.Status.FAILED])
            for r in rows_to_check:
                csv_dept = normalize_department_name((r.raw_data or {}).get(dept_col, ""))
                if not csv_dept:
                    if not job.department:
                        return Response(
                            {
                                "error": {
                                    "code": "missing_department",
                                    "message": "One or more rows have empty department values and no fallback department is configured.",
                                    "details": None,
                                }
                            },
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                    continue
                key = csv_dept.casefold()
                if key in resolved_by_key:
                    continue
                if key in existing_by_key:
                    resolved_by_key[key] = existing_by_key[key]
                    continue

                decision = resolutions.get(key) if isinstance(resolutions, dict) else None
                if not isinstance(decision, dict):
                    if csv_dept not in unresolved_names:
                        unresolved_names.append(csv_dept)
                    continue

                action_type = decision.get("action")
                if action_type == "MAP_EXISTING":
                    target_dept_id = decision.get("department_id")
                    mapped_dept = Department.objects.filter(id=target_dept_id, college=job.college).first()
                    if not mapped_dept:
                        return Response(
                            {
                                "error": {
                                    "code": "invalid_department_mapping",
                                    "message": f"Selected target department for '{csv_dept}' does not belong to this college.",
                                    "details": {"department": csv_dept},
                                }
                            },
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                    resolved_by_key[key] = mapped_dept
                elif action_type == "CREATE":
                    new_dept = Department.objects.create(
                        college=job.college,
                        name=csv_dept,
                        code=generate_unique_department_code(job.college, csv_dept),
                        is_active=True,
                    )
                    existing_by_key[key] = new_dept
                    resolved_by_key[key] = new_dept
                    log_audit(
                        action="DEPARTMENT_CREATED_VIA_IMPORT",
                        target_type="Department",
                        target_id=new_dept.id,
                        college_id=job.college_id,
                        after_data={"name": new_dept.name, "code": new_dept.code, "import_job_id": str(job.id)},
                        request=request,
                    )
                else:
                    if csv_dept not in unresolved_names:
                        unresolved_names.append(csv_dept)

            if unresolved_names:
                return Response(
                    {
                        "error": {
                            "code": "unresolved_departments",
                            "message": f"Resolve new department(s) before confirming import: {', '.join(unresolved_names)}",
                            "details": {"unresolved_departments": unresolved_names},
                        }
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        target_batch = job.batch
        if target_batch is None:
            batch_name_clean = (job.new_batch_name or "").strip()
            primary_dept = job.department or (next(iter(resolved_by_key.values()), None))
            if not primary_dept or not batch_name_clean:
                return Response(
                    {"error": {"code": "missing_batch", "message": "Department and batch configuration missing.", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            existing_batch = Batch.objects.filter(
                college=job.college, name__iexact=batch_name_clean
            ).first()
            if existing_batch is not None:
                target_batch = existing_batch
            else:
                target_batch = Batch.objects.create(college=job.college, name=batch_name_clean)
                log_audit(
                    action="BATCH_CREATED_VIA_IMPORT",
                    target_type="Batch",
                    target_id=target_batch.id,
                    college_id=job.college_id,
                    batch_id=target_batch.id,
                    after_data={"name": target_batch.name, "code": target_batch.code},
                    request=request,
                )
            job.batch = target_batch

        # Ensure every resolved department is linked to target_batch
        depts_to_link = set(resolved_by_key.values())
        if job.department:
            depts_to_link.add(job.department)
        for dept_obj in depts_to_link:
            BatchDepartment.objects.get_or_create(batch=target_batch, department=dept_obj)

        job.column_mapping = col_map
        job.status = ImportJob.Status.PROCESSING
        job.processing_started_at = timezone.now()
        job.last_error = ""
        job.save(update_fields=["batch", "column_mapping", "status", "processing_started_at", "last_error"])

    mobile_col = (job.column_mapping or {}).get("mobile_number", "")

    def _resolve_row_department(row_obj: ImportRow) -> Department:
        if dept_col and isinstance(row_obj.raw_data, dict):
            csv_dept = normalize_department_name(row_obj.raw_data.get(dept_col, ""))
            if csv_dept:
                return resolved_by_key[csv_dept.casefold()]
        return job.department

    def _persist_row_individually(row_obj: ImportRow, initial_password: str, mobile_clean: str = "") -> bool:
        try:
            with transaction.atomic():
                email_val = row_obj.email.strip().lower() if row_obj.email and row_obj.email.strip() else None
                user = User.objects.create_user(
                    email=email_val,
                    full_name=(row_obj.full_name or "").strip()[:150],
                    role=User.Role.STUDENT,
                    password=initial_password,
                    is_active=True,
                    must_change_password=True,
                    onboarding_status=User.OnboardingStatus.ACTIVE,
                )
                student = StudentProfile.objects.create(
                    user=user,
                    batch=target_batch,
                    department=_resolve_row_department(row_obj),
                    registration_number=row_obj.registration_number.strip().upper(),
                    mobile_number=mobile_clean[:24],
                )
                row_obj.status = ImportRow.Status.CREATED
                row_obj.created_student = student
                row_obj.error_message = ""
                row_obj.save(update_fields=["status", "created_student", "error_message"])
                return True
        except IntegrityError:
            row_obj.status = ImportRow.Status.FAILED
            row_obj.error_message = "Duplicate email or registration number conflict at persistence."
            row_obj.save(update_fields=["status", "error_message"])
            return False
        except (DatabaseError, DjangoValidationError, ValueError) as exc:
            row_obj.status = ImportRow.Status.FAILED
            row_obj.error_message = str(exc)[:300]
            row_obj.save(update_fields=["status", "error_message"])
            return False
        except Exception as exc:
            logger.exception("Unexpected error persisting import row_id=%s job_id=%s", row_obj.id, job_id)
            row_obj.status = ImportRow.Status.FAILED
            row_obj.error_message = f"{type(exc).__name__}: {str(exc)[:250]}"
            row_obj.save(update_fields=["status", "error_message"])
            return False

    try:
        close_old_connections()
        all_rows = list(job.rows.all().order_by("row_number"))
        skip_updates = []
        pending_rows = []

        for row in all_rows:
            if row.status == ImportRow.Status.CREATED:
                continue
            if row.status in (ImportRow.Status.INVALID, ImportRow.Status.DUPLICATE, ImportRow.Status.SKIPPED):
                if row.status != ImportRow.Status.SKIPPED:
                    row.status = ImportRow.Status.SKIPPED
                    skip_updates.append(row)
            else:
                pending_rows.append(row)

        if len(pending_rows) > MAX_SYNC_IMPORT_ROWS:
            raise DjangoValidationError(
                f"Import job has {len(pending_rows)} pending rows, exceeding synchronous limit of {MAX_SYNC_IMPORT_ROWS}."
            )

        if skip_updates:
            ImportRow.objects.bulk_update(skip_updates, ["status"], batch_size=500)

        if pending_rows:
            candidate_emails = {r.email.strip().lower() for r in pending_rows if r.email and r.email.strip()}
            candidate_regs = {r.registration_number.strip().upper() for r in pending_rows if r.registration_number}
            existing_emails = (
                set(
                    User.objects.annotate(email_lower=Lower("email"))
                    .filter(email_lower__in=candidate_emails)
                    .values_list("email_lower", flat=True)
                )
                if candidate_emails
                else set()
            )
            existing_regs = (
                set(
                    StudentProfile.objects.filter(registration_number__in=candidate_regs).values_list(
                        "registration_number", flat=True
                    )
                )
                if candidate_regs
                else set()
            )
            seen_emails = set()
            seen_regs = set()

            eligible_items = []  # (row, reg_norm, email_norm, full_name_clean, mobile_clean, raw_pw)
            failed_updates = []

            for row in pending_rows:
                email_norm = row.email.strip().lower() if (row.email and row.email.strip()) else None
                reg_norm = (row.registration_number or "").strip().upper()
                full_name_clean = (row.full_name or "").strip()

                if not reg_norm or len(reg_norm) > 64:
                    row.status = ImportRow.Status.FAILED
                    row.error_message = "Registration number is missing or exceeds 64 characters."
                    failed_updates.append(row)
                    continue
                if not full_name_clean or len(full_name_clean) > 150:
                    row.status = ImportRow.Status.FAILED
                    row.error_message = "Full name is missing or exceeds 150 characters."
                    failed_updates.append(row)
                    continue
                if email_norm is not None and len(email_norm) > 254:
                    row.status = ImportRow.Status.FAILED
                    row.error_message = "Email address exceeds 254 characters."
                    failed_updates.append(row)
                    continue
                if (
                    (email_norm is not None and (email_norm in existing_emails or email_norm in seen_emails))
                    or reg_norm in existing_regs
                    or reg_norm in seen_regs
                ):
                    row.status = ImportRow.Status.FAILED
                    row.error_message = "Duplicate email or registration number conflict at persistence."
                    failed_updates.append(row)
                    continue

                try:
                    mobile_raw = (row.raw_data or {}).get(mobile_col, "") if mobile_col else ""
                    mobile_clean = str(mobile_raw or "").strip()
                    if mobile_clean.startswith("'"):
                        mobile_clean = mobile_clean[1:].strip()
                    initial_password = generate_student_import_password(reg_norm, full_name_clean)
                    if email_norm is not None:
                        seen_emails.add(email_norm)
                    seen_regs.add(reg_norm)
                    eligible_items.append((row, reg_norm, email_norm, full_name_clean, mobile_clean, initial_password))
                except Exception as exc:
                    row.status = ImportRow.Status.FAILED
                    row.error_message = str(exc)[:300]
                    failed_updates.append(row)

            if failed_updates:
                ImportRow.objects.bulk_update(failed_updates, ["status", "error_message"], batch_size=500)

            # Hash and persist in small chunks so DB transactions never stay open during password hashing
            for idx in range(0, len(eligible_items), IMPORT_EXEC_CHUNK_SIZE):
                chunk_specs = eligible_items[idx : idx + IMPORT_EXEC_CHUNK_SIZE]
                chunk_prepared = []
                for row_obj, reg_norm, email_norm, full_name_clean, mobile_clean, raw_pw in chunk_specs:
                    hashed_password = make_password(raw_pw)
                    user = User(
                        email=email_norm,
                        full_name=full_name_clean,
                        role=User.Role.STUDENT,
                        password=hashed_password,
                        is_active=True,
                        must_change_password=True,
                        onboarding_status=User.OnboardingStatus.ACTIVE,
                    )
                    profile = StudentProfile(
                        user=user,
                        batch=target_batch,
                        department=_resolve_row_department(row_obj),
                        registration_number=reg_norm,
                        mobile_number=mobile_clean[:24],
                    )
                    chunk_prepared.append((row_obj, raw_pw, mobile_clean, user, profile))

                chunk_users = [item[3] for item in chunk_prepared]
                chunk_profiles = [item[4] for item in chunk_prepared]
                chunk_rows = [item[0] for item in chunk_prepared]
                try:
                    close_old_connections()
                    with transaction.atomic():
                        User.objects.bulk_create(chunk_users, batch_size=IMPORT_EXEC_CHUNK_SIZE)
                        StudentProfile.objects.bulk_create(chunk_profiles, batch_size=IMPORT_EXEC_CHUNK_SIZE)
                        for row_obj, _, _, _, profile_obj in chunk_prepared:
                            row_obj.status = ImportRow.Status.CREATED
                            row_obj.created_student = profile_obj
                            row_obj.error_message = ""
                        ImportRow.objects.bulk_update(
                            chunk_rows,
                            ["status", "created_student", "error_message"],
                            batch_size=IMPORT_EXEC_CHUNK_SIZE,
                        )
                except (IntegrityError, DatabaseError, DjangoValidationError):
                    for row_obj, raw_pw, mobile_clean, _, _ in chunk_prepared:
                        _persist_row_individually(row_obj, raw_pw, mobile_clean)
    except Exception as exc:
        logger.exception("Import execution failed for job_id=%s", job_id)
        close_old_connections()
        try:
            created_count, failed_count, skipped_count = _recalculate_job_counts(job)
            job.created_count = created_count
            job.failed_count = failed_count
            job.skipped_count = skipped_count
            job.processing_started_at = None
            job.last_error = f"{type(exc).__name__}: {str(exc)[:240]}"
            job.status = ImportJob.Status.PARTIAL if created_count > 0 else ImportJob.Status.FAILED
            job.save(
                update_fields=[
                    "created_count",
                    "failed_count",
                    "skipped_count",
                    "processing_started_at",
                    "last_error",
                    "status",
                ]
            )
            job_data = ImportJobSerializer(job).data
        except Exception:
            logger.exception("Failed updating error state for job_id=%s", job_id)
            job_data = None
        return Response(
            {
                "error": {
                    "code": "import_execution_failed",
                    "message": "Import execution encountered an unexpected error. Any already-created student accounts were preserved.",
                    "details": {"job_id": str(job_id), "error_type": type(exc).__name__},
                },
                "job": job_data,
            },
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    created_count, failed_count, skipped_count = _recalculate_job_counts(job)
    job.created_count = created_count
    job.failed_count = failed_count
    job.skipped_count = skipped_count
    job.processing_started_at = None
    job.completed_at = timezone.now()
    job.last_error = ""
    if created_count == 0 and (failed_count > 0 or skipped_count > 0):
        job.status = ImportJob.Status.FAILED
    elif failed_count > 0 or skipped_count > 0:
        job.status = ImportJob.Status.PARTIAL
    else:
        job.status = ImportJob.Status.COMPLETED
    job.save()

    # If importing into an already ACTIVE batch that uses a problem pool, generate assignments for new students only.
    if (
        created_count > 0
        and target_batch.lifecycle_status == Batch.LifecycleStatus.ACTIVE
        and target_batch.end_date
        and target_batch.problem_pool.exists()
    ):
        from apps.coding.pool_services import generate_student_assignments_for_batch
        from rest_framework.exceptions import ValidationError as DRFValidationError

        newly_created_students = [
            r.created_student
            for r in job.rows.filter(status=ImportRow.Status.CREATED, created_student__isnull=False).select_related(
                "created_student"
            )
        ]
        if newly_created_students:
            try:
                generate_student_assignments_for_batch(target_batch, students=newly_created_students)
            except DRFValidationError:
                pass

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
        headers = ["full_name", "registration_number", "email", "mobile_number", "department"]
        ws.append(headers)
        rows = [
            ["Arun Kumar", "26CS1048", "", "", "Computer Science"],
            ["Maria Joseph", "23CSEABX", "maria.joseph@example.com", "9876500002", "Information Technology"],
            ["Karthik Rajan", "26CSE0003", "", "0987650003", ""],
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
