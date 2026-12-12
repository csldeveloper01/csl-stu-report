from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import InvitationOutbox, User
from apps.accounts.permissions import IsSuperuserRole
from apps.accounts.serializers import AdminSetPasswordSerializer
from apps.accounts.utils import (
    admin_set_user_password,
    blacklist_user_refresh_tokens,
    toggle_user_account_status,
)
from apps.audit.services import log_audit
from apps.organisations.deletion_services import (
    delete_batches_atomic,
    delete_colleges_atomic,
    delete_departments_atomic,
    execute_global_academic_reset,
    parse_id_list,
    preview_batch_deletion,
    preview_college_deletion,
    preview_department_deletion,
    preview_global_academic_reset,
    validate_delete_confirmation,
)
from apps.organisations.models import (
    Batch,
    BatchDepartment,
    College,
    CollegeAdminProfile,
    Department,
    TutorBatchAssignment,
    generate_unique_batch_code,
)
from apps.organisations.serializers import (
    BatchSerializer,
    CollegeAdminAccountSerializer,
    CollegeSerializer,
    DepartmentSerializer,
    TutorSummarySerializer,
)
from apps.tutors.utils import release_tutor_batch_review_locks


class CollegeViewSet(viewsets.ModelViewSet):
    """Superuser CRUD for Colleges with safe deactivation instead of destructive deletion."""

    permission_classes = [IsSuperuserRole]
    serializer_class = CollegeSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["is_active"]
    search_fields = ["name", "code"]
    ordering_fields = ["name", "code", "created_at"]

    def get_queryset(self):
        return College.objects.annotate(
            departments_count=Count("departments", distinct=True),
            batches_count=Count("batches", distinct=True),
            students_count=Count("batches__students", distinct=True),
        ).order_by("name")

    def perform_create(self, serializer):
        college = serializer.save()
        log_audit(
            action="COLLEGE_CREATED",
            target_type="College",
            target_id=college.id,
            college_id=college.id,
            after_data={"name": college.name, "code": college.code},
            request=self.request,
        )

    def perform_update(self, serializer):
        before = {"name": serializer.instance.name, "code": serializer.instance.code, "is_active": serializer.instance.is_active}
        college = serializer.save()
        log_audit(
            action="COLLEGE_UPDATED",
            target_type="College",
            target_id=college.id,
            college_id=college.id,
            before_data=before,
            after_data={"name": college.name, "code": college.code, "is_active": college.is_active},
            request=self.request,
        )

    def destroy(self, request, *args, **kwargs):
        college = self.get_object()
        validate_delete_confirmation(request.data, require_phrase=True, entity_names=[college.name])
        result = delete_colleges_atomic([college.id], actor=request.user, request=request)
        return Response(result, status=status.HTTP_200_OK)

    @action(detail=False, methods=["post"], url_path="delete-preview")
    def delete_preview(self, request):
        ids = parse_id_list(request.data.get("ids"))
        return Response(preview_college_deletion(ids), status=status.HTTP_200_OK)

    @action(detail=False, methods=["post"], url_path="bulk-delete")
    def bulk_delete(self, request):
        ids = parse_id_list(request.data.get("ids"))
        names = list(College.objects.filter(id__in=ids).values_list("name", flat=True))
        validate_delete_confirmation(request.data, require_phrase=True, entity_names=names)
        result = delete_colleges_atomic(ids, actor=request.user, request=request)
        return Response(result, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"], url_path="toggle-active")
    def toggle_active(self, request, pk=None):
        college = self.get_object()
        before = {"is_active": college.is_active}
        college.is_active = not college.is_active
        college.save(update_fields=["is_active", "updated_at"])
        log_audit(
            action="COLLEGE_STATUS_TOGGLED",
            target_type="College",
            target_id=college.id,
            college_id=college.id,
            before_data=before,
            after_data={"is_active": college.is_active},
            request=request,
        )
        return Response(CollegeSerializer(self.get_queryset().get(id=college.id)).data)

    @action(detail=True, methods=["get"])
    def details(self, request, pk=None):
        college = self.get_queryset().get(id=self.get_object().id)
        departments = Department.objects.filter(college=college).annotate(
            batches_count=Count("batches", distinct=True),
            students_count=Count("batches__students", distinct=True),
        )
        admins = CollegeAdminProfile.objects.filter(college=college).select_related("user")
        return Response(
            {
                "college": CollegeSerializer(college).data,
                "departments": DepartmentSerializer(departments, many=True).data,
                "college_admins": CollegeAdminAccountSerializer(admins, many=True).data,
            }
        )


class DepartmentViewSet(viewsets.ModelViewSet):
    """Superuser CRUD for Departments within Colleges."""

    permission_classes = [IsSuperuserRole]
    serializer_class = DepartmentSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["college", "is_active"]
    search_fields = ["name", "code", "college__name", "college__code"]
    ordering_fields = ["name", "code", "created_at"]

    def get_queryset(self):
        return (
            Department.objects.select_related("college")
            .annotate(
                batches_count=Count("batches", distinct=True),
                students_count=Count("students", distinct=True),
            )
            .order_by("college__name", "name")
        )

    def perform_create(self, serializer):
        dept = serializer.save()
        log_audit(
            action="DEPARTMENT_CREATED",
            target_type="Department",
            target_id=dept.id,
            college_id=dept.college_id,
            after_data={"name": dept.name, "code": dept.code, "college_id": str(dept.college_id)},
            request=self.request,
        )

    def perform_update(self, serializer):
        before = {"name": serializer.instance.name, "code": serializer.instance.code, "is_active": serializer.instance.is_active}
        dept = serializer.save()
        log_audit(
            action="DEPARTMENT_UPDATED",
            target_type="Department",
            target_id=dept.id,
            college_id=dept.college_id,
            before_data=before,
            after_data={"name": dept.name, "code": dept.code, "is_active": dept.is_active},
            request=self.request,
        )

    def destroy(self, request, *args, **kwargs):
        department = self.get_object()
        validate_delete_confirmation(request.data, require_phrase=True, entity_names=[department.name])
        result = delete_departments_atomic([department.id], actor=request.user, request=request)
        return Response(result, status=status.HTTP_200_OK)

    @action(detail=False, methods=["post"], url_path="delete-preview")
    def delete_preview(self, request):
        ids = parse_id_list(request.data.get("ids"))
        return Response(preview_department_deletion(ids), status=status.HTTP_200_OK)

    @action(detail=False, methods=["post"], url_path="bulk-delete")
    def bulk_delete(self, request):
        ids = parse_id_list(request.data.get("ids"))
        names = list(Department.objects.filter(id__in=ids).values_list("name", flat=True))
        validate_delete_confirmation(request.data, require_phrase=True, entity_names=names)
        result = delete_departments_atomic(ids, actor=request.user, request=request)
        return Response(result, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"], url_path="toggle-active")
    def toggle_active(self, request, pk=None):
        dept = self.get_object()
        before = {"is_active": dept.is_active}
        dept.is_active = not dept.is_active
        dept.save(update_fields=["is_active", "updated_at"])
        log_audit(
            action="DEPARTMENT_STATUS_TOGGLED",
            target_type="Department",
            target_id=dept.id,
            college_id=dept.college_id,
            before_data=before,
            after_data={"is_active": dept.is_active},
            request=request,
        )
        return Response(DepartmentSerializer(self.get_queryset().get(id=dept.id)).data)


class BatchViewSet(viewsets.ModelViewSet):
    """Superuser CRUD for Batches and tutor-to-batch assignments."""

    permission_classes = [IsSuperuserRole]
    serializer_class = BatchSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["college", "departments", "is_active", "lifecycle_status", "timeline_mode"]
    search_fields = ["name", "code", "departments__name", "college__name"]
    ordering_fields = ["created_at", "name", "code"]

    def get_queryset(self):
        qs = (
            Batch.objects.select_related("college")
            .prefetch_related("departments")
            .annotate(
                students_count=Count("students", distinct=True),
                tutors_count=Count("tutor_assignments", filter=Q(tutor_assignments__is_active=True), distinct=True),
            )
            .distinct()
            .order_by("-created_at", "name")
        )
        dept_param = self.request.query_params.get("department")
        if dept_param:
            qs = qs.filter(departments__id=dept_param)
        college_param = self.request.query_params.get("department__college")
        if college_param:
            qs = qs.filter(college_id=college_param)
        return qs

    def perform_create(self, serializer):
        batch = serializer.save()
        log_audit(
            action="BATCH_CREATED",
            target_type="Batch",
            target_id=batch.id,
            college_id=batch.college_id,
            batch_id=batch.id,
            after_data={
                "name": batch.name,
                "code": batch.code,
                "department_ids": [str(d.id) for d in batch.departments.all()],
            },
            request=self.request,
        )

    def update(self, request, *args, **kwargs):
        batch = self.get_object()
        is_locked = (
            batch.lifecycle_status in (Batch.LifecycleStatus.COMPLETED, Batch.LifecycleStatus.CANCELLED)
            or batch.activated_at is not None
            or batch.activated_by_id is not None
            or (
                batch.lifecycle_status == Batch.LifecycleStatus.ACTIVE
                and (
                    batch.actual_start_date is not None
                    or batch.planned_start_date is not None
                    or batch.duration_days is not None
                )
            )
        )
        if is_locked:
            return Response(
                {
                    "error": {
                        "code": "batch_locked",
                        "message": f"Batch '{batch.name}' has status {batch.lifecycle_status} and its details are locked.",
                        "details": {"lifecycle_status": batch.lifecycle_status},
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )
        return super().update(request, *args, **kwargs)

    def perform_update(self, serializer):
        before = {
            "name": serializer.instance.name,
            "department_ids": [str(d.id) for d in serializer.instance.departments.all()],
            "timezone": serializer.instance.timezone,
            "duration_days": serializer.instance.duration_days,
            "planned_start_date": serializer.instance.planned_start_date.isoformat()
            if serializer.instance.planned_start_date
            else None,
            "end_date": serializer.instance.end_date.isoformat() if serializer.instance.end_date else None,
        }
        batch = serializer.save()
        log_audit(
            action="BATCH_UPDATED",
            target_type="Batch",
            target_id=batch.id,
            college_id=batch.college_id,
            batch_id=batch.id,
            before_data=before,
            after_data={
                "name": batch.name,
                "department_ids": [str(d.id) for d in batch.departments.all()],
                "timezone": batch.timezone,
                "duration_days": batch.duration_days,
                "planned_start_date": batch.planned_start_date.isoformat() if batch.planned_start_date else None,
                "end_date": batch.end_date.isoformat() if batch.end_date else None,
            },
            request=self.request,
        )

    @staticmethod
    def _safe_delete_batch(batch_id, request) -> tuple[bool, str, str]:
        """Safely delete an unactivated, dependency-free batch inside an atomic row lock."""
        from apps.assessments.models import Assessment
        from apps.attendance.models import AttendanceSession
        from apps.coding.models import (
            BatchHolidayOverride,
            BatchProblem,
            BatchWorkingSchedule,
            CodingSubmission,
            DailyCodingProgress,
            ProblemPoolImportJob,
            StudentProblemAssignment,
        )
        from apps.imports.models import ImportJob
        from apps.projects.models import ProjectAssignment
        from apps.students.models import StudentProfile

        with transaction.atomic():
            batch = (
                Batch.objects.select_for_update()
                .select_related("department")
                .filter(id=batch_id)
                .first()
            )
            if batch is None:
                return False, "", "Batch not found."

            batch_name = batch.name
            if (
                batch.lifecycle_status not in (Batch.LifecycleStatus.DRAFT, Batch.LifecycleStatus.INACTIVE)
                or batch.activated_at is not None
                or batch.activated_by_id is not None
            ):
                return (
                    False,
                    batch_name,
                    f"Batch '{batch_name}' cannot be deleted because its status is {batch.lifecycle_status}.",
                )

            checks = [
                (StudentProfile.objects.filter(batch=batch).exists(), "Batch has enrolled students."),
                (batch.course_assignments.exists(), "Batch has course assignments."),
                (
                    batch.project_batch_assignments.exists() or ProjectAssignment.objects.filter(batch=batch).exists(),
                    "Batch has project assignments.",
                ),
                (
                    CodingSubmission.objects.filter(batch=batch).exists()
                    or DailyCodingProgress.objects.filter(batch=batch).exists(),
                    "Batch has coding submissions or progress records.",
                ),
                (
                    StudentProblemAssignment.objects.filter(batch=batch).exists()
                    or BatchProblem.objects.filter(batch=batch).exists()
                    or ProblemPoolImportJob.objects.filter(batch=batch).exists(),
                    "Batch has imported problems or problem pool import jobs.",
                ),
                (AttendanceSession.objects.filter(batch=batch).exists(), "Batch has attendance records."),
                (Assessment.objects.filter(batch=batch).exists(), "Batch has assessment records."),
                (ImportJob.objects.filter(batch=batch).exists(), "Batch is referenced by student import jobs."),
            ]
            for has_dep, reason in checks:
                if has_dep:
                    return False, batch_name, f"Cannot delete '{batch_name}': {reason} Cancel instead."

            college_id = batch.college_id
            code = batch.code
            TutorBatchAssignment.objects.filter(batch=batch).delete()
            BatchWorkingSchedule.objects.filter(batch=batch).delete()
            BatchHolidayOverride.objects.filter(batch=batch).delete()
            batch.delete()

            log_audit(
                action="BATCH_DELETED",
                target_type="Batch",
                target_id=batch_id,
                college_id=college_id,
                after_data={"name": batch_name, "code": code},
                request=request,
            )
            return True, batch_name, "Batch permanently deleted."

    def destroy(self, request, *args, **kwargs):
        batch = self.get_object()
        validate_delete_confirmation(request.data, require_phrase=True, entity_names=[batch.name])
        result = delete_batches_atomic([batch.id], actor=request.user, request=request)
        return Response(result, status=status.HTTP_200_OK)

    @action(detail=False, methods=["post"], url_path="delete-preview")
    def delete_preview(self, request):
        ids = parse_id_list(request.data.get("ids"))
        return Response(preview_batch_deletion(ids), status=status.HTTP_200_OK)

    @action(detail=False, methods=["post"], url_path="bulk-delete")
    def bulk_delete(self, request):
        ids = parse_id_list(request.data.get("ids"))
        names = list(Batch.objects.filter(id__in=ids).values_list("name", flat=True))
        validate_delete_confirmation(request.data, require_phrase=True, entity_names=names)
        result = delete_batches_atomic(ids, actor=request.user, request=request)
        return Response(result, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"], url_path="toggle-active")
    def toggle_active(self, request, pk=None):
        batch = self.get_object()
        before = {"is_active": batch.is_active}
        batch.is_active = not batch.is_active
        batch.save(update_fields=["is_active", "updated_at"])
        log_audit(
            action="BATCH_STATUS_TOGGLED",
            target_type="Batch",
            target_id=batch.id,
            college_id=batch.college_id,
            batch_id=batch.id,
            before_data=before,
            after_data={"is_active": batch.is_active},
            request=request,
        )
        return Response(BatchSerializer(self.get_queryset().get(id=batch.id)).data)

    @action(detail=True, methods=["get"])
    def tutors(self, request, pk=None):
        batch = self.get_object()
        assignments = TutorBatchAssignment.objects.filter(batch=batch, is_active=True).select_related("tutor")
        return Response(TutorSummarySerializer(assignments, many=True).data)

    @action(detail=True, methods=["post"], url_path="assign-tutors")
    @transaction.atomic
    def assign_tutors(self, request, pk=None):
        batch = self.get_object()
        tutor_ids = request.data.get("tutor_ids")
        if not isinstance(tutor_ids, list) or not tutor_ids:
            return Response(
                {"error": {"code": "invalid_payload", "message": "Provide a non-empty list of tutor_ids.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        tutors = list(User.objects.filter(id__in=tutor_ids, role=User.Role.TUTOR))
        if len(tutors) != len(set(str(x) for x in tutor_ids)):
            return Response(
                {"error": {"code": "invalid_tutor", "message": "One or more tutor IDs are invalid or do not belong to Tutor accounts.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        assigned = []
        now = timezone.now()
        for tutor in tutors:
            obj, created = TutorBatchAssignment.objects.get_or_create(
                tutor=tutor,
                batch=batch,
                defaults={"is_active": True, "assigned_by": request.user, "assigned_at": now},
            )
            if not created and not obj.is_active:
                obj.is_active = True
                obj.assigned_by = request.user
                obj.assigned_at = now
                obj.removed_at = None
                obj.save(update_fields=["is_active", "assigned_by", "assigned_at", "removed_at"])
            assigned.append(str(tutor.id))

        log_audit(
            action="TUTORS_ASSIGNED_TO_BATCH",
            target_type="Batch",
            target_id=batch.id,
            college_id=batch.college_id,
            batch_id=batch.id,
            after_data={"tutor_ids": assigned},
            request=request,
        )
        from apps.accounts.notifications import notify_tutors_problem_import_required

        notify_tutors_problem_import_required(batch, tutors)
        assignments = TutorBatchAssignment.objects.filter(batch=batch, is_active=True).select_related("tutor")
        return Response(TutorSummarySerializer(assignments, many=True).data)

    @action(detail=False, methods=["post"], url_path="wizard")
    @transaction.atomic
    def create_wizard(self, request):
        from datetime import date as dt_date, timedelta
        from apps.accounts.notifications import notify_tutors_problem_import_required
        from apps.coding.pool_services import calculate_batch_problem_requirements

        college_id = request.data.get("college_id")
        raw_dept_ids = request.data.get("department_ids")
        if not raw_dept_ids:
            single_dept = request.data.get("department_id") or request.data.get("department")
            raw_dept_ids = [single_dept] if single_dept else []
        if not isinstance(raw_dept_ids, list):
            raw_dept_ids = [raw_dept_ids]
        dept_ids = list(dict.fromkeys(str(d) for d in raw_dept_ids if d))

        name = (request.data.get("name") or "").strip()
        tz_name = (request.data.get("timezone") or settings.DEFAULT_ORG_TIMEZONE).strip()
        timeline_mode = (request.data.get("timeline_mode") or Batch.TimelineMode.TIMELINE_BASED).strip()
        if timeline_mode not in (Batch.TimelineMode.TIMELINE_BASED, Batch.TimelineMode.MANUAL_CLOSING):
            return Response(
                {"error": {"code": "invalid_timeline_mode", "message": "Invalid batch timeline mode.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        planned_start_raw = request.data.get("planned_start_date")
        duration_raw = request.data.get("duration_days")
        end_date_raw = request.data.get("end_date")
        tutor_ids = request.data.get("tutor_ids") or []

        if not dept_ids or not name:
            return Response(
                {"error": {"code": "invalid_payload", "message": "At least one department and batch name are required.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        departments = list(Department.objects.select_related("college").filter(id__in=dept_ids, is_active=True))
        if len(departments) != len(dept_ids):
            return Response(
                {"error": {"code": "invalid_department", "message": "One or more selected departments are invalid or inactive.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        target_college = departments[0].college
        if college_id and str(target_college.id) != str(college_id):
            return Response(
                {"error": {"code": "college_mismatch", "message": "Selected departments do not belong to the selected college.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if any(d.college_id != target_college.id for d in departments):
            return Response(
                {"error": {"code": "college_mismatch", "message": "All selected departments must belong to the same college.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        planned_start = None
        if planned_start_raw not in (None, ""):
            try:
                planned_start = dt_date.fromisoformat(str(planned_start_raw))
            except (TypeError, ValueError):
                return Response(
                    {"error": {"code": "invalid_dates", "message": "Valid planned_start_date (YYYY-MM-DD) is required.", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        duration_days = None
        end_date = None
        if timeline_mode == Batch.TimelineMode.TIMELINE_BASED:
            if duration_raw not in (None, ""):
                try:
                    duration_days = int(duration_raw)
                except (TypeError, ValueError):
                    return Response(
                        {"error": {"code": "invalid_duration", "message": "Duration must be a positive integer number of days.", "details": None}},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if duration_days < 1 or duration_days > 3650:
                    return Response(
                        {"error": {"code": "invalid_duration", "message": "Duration must be between 1 and 3650 days.", "details": None}},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                end_date = planned_start + timedelta(days=duration_days - 1) if planned_start is not None else None
            elif planned_start is not None and end_date_raw not in (None, ""):
                try:
                    end_date = dt_date.fromisoformat(str(end_date_raw))
                except (TypeError, ValueError):
                    return Response(
                        {"error": {"code": "invalid_timeline", "message": "Either duration_days or a valid end_date is required.", "details": None}},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if end_date < planned_start:
                    return Response(
                        {"error": {"code": "invalid_timeline", "message": "End date must be on or after planned start date.", "details": None}},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                duration_days = (end_date - planned_start).days + 1
            else:
                return Response(
                    {"error": {"code": "invalid_duration", "message": "Duration in days (positive integer) is required.", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        tutors = []
        if tutor_ids:
            tutors = list(User.objects.filter(id__in=tutor_ids, role=User.Role.TUTOR, is_active=True))
            if len(tutors) != len(set(str(t) for t in tutor_ids)):
                return Response(
                    {"error": {"code": "invalid_tutor", "message": "One or more selected tutors are invalid or inactive.", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        batch = Batch.objects.create(
            college=target_college,
            code=generate_unique_batch_code(target_college, departments[0] if len(departments) == 1 else None),
            name=name,
            timezone=tz_name,
            lifecycle_status=Batch.LifecycleStatus.INACTIVE,
            timeline_mode=timeline_mode,
            is_active=False,
            planned_start_date=planned_start,
            duration_days=duration_days,
            end_date=end_date,
        )
        for dept in departments:
            BatchDepartment.objects.get_or_create(batch=batch, department=dept)

        now = timezone.now()
        for tutor in tutors:
            TutorBatchAssignment.objects.create(
                tutor=tutor,
                batch=batch,
                is_active=True,
                assigned_by=request.user,
                assigned_at=now,
            )

        notify_tutors_problem_import_required(batch, tutors)
        reqs = calculate_batch_problem_requirements(batch)
        log_audit(
            action="BATCH_CREATED_WIZARD",
            target_type="Batch",
            target_id=batch.id,
            college_id=target_college.id,
            batch_id=batch.id,
            after_data={
                "name": batch.name,
                "code": batch.code,
                "department_ids": [str(d.id) for d in departments],
                "lifecycle_status": batch.lifecycle_status,
                "duration_days": duration_days,
                "planned_start_date": planned_start.isoformat() if planned_start else None,
                "end_date": end_date.isoformat() if end_date else None,
                "tutor_ids": [str(t.id) for t in tutors],
            },
            request=request,
        )
        return Response(
            {
                "batch": BatchSerializer(self.get_queryset().get(id=batch.id)).data,
                "requirements": reqs,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["get"], url_path="preparation")
    def preparation(self, request, pk=None):
        from datetime import date as dt_date
        from apps.coding.models import ProblemPoolImportJob
        from apps.coding.pool_services import calculate_batch_problem_requirements
        from apps.organisations.lifecycle import ensure_batch_current_lifecycle

        batch = ensure_batch_current_lifecycle(self.get_object())
        start_date_param = request.query_params.get("start_date")
        start_date_override = None
        if start_date_param:
            try:
                start_date_override = dt_date.fromisoformat(str(start_date_param))
            except ValueError:
                return Response(
                    {"error": {"code": "invalid_date", "message": "Invalid start_date (YYYY-MM-DD).", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        reqs = calculate_batch_problem_requirements(batch, start_date=start_date_override)
        tutors = TutorBatchAssignment.objects.filter(batch=batch, is_active=True).select_related("tutor")
        imports = ProblemPoolImportJob.objects.filter(batch=batch).select_related("uploaded_by").order_by("-created_at")[:10]
        return Response(
            {
                "batch": BatchSerializer(self.get_queryset().get(id=batch.id)).data,
                "assigned_tutors": TutorSummarySerializer(tutors, many=True).data,
                "requirements": reqs,
                "import_jobs": [
                    {
                        "id": str(j.id),
                        "original_filename": j.original_filename,
                        "status": j.status,
                        "created_count": j.created_count,
                        "duplicate_count": j.duplicate_count,
                        "invalid_count": j.invalid_count,
                        "uploaded_by_name": j.uploaded_by.full_name,
                        "created_at": j.created_at,
                    }
                    for j in imports
                ],
            }
        )

    @action(detail=True, methods=["post"], url_path="activate")
    @transaction.atomic
    def activate(self, request, pk=None):
        from datetime import date as dt_date, timedelta
        from apps.coding.pool_services import calculate_batch_problem_requirements, generate_student_assignments_for_batch
        from apps.organisations.lifecycle import get_batch_today

        batch = Batch.objects.select_for_update().select_related("college").get(id=pk)
        if batch.lifecycle_status not in (Batch.LifecycleStatus.DRAFT, Batch.LifecycleStatus.INACTIVE):
            return Response(
                {"error": {"code": "invalid_transition", "message": f"Batch cannot be activated from status {batch.lifecycle_status}.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )

        actual_start_raw = request.data.get("actual_start_date") or (
            batch.planned_start_date.isoformat() if batch.planned_start_date else get_batch_today(batch).isoformat()
        )
        try:
            actual_start = dt_date.fromisoformat(str(actual_start_raw))
        except (TypeError, ValueError):
            return Response(
                {"error": {"code": "invalid_date", "message": "Valid actual_start_date (YYYY-MM-DD) is required.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if batch.timeline_mode == Batch.TimelineMode.MANUAL_CLOSING:
            calculated_end_date = None
        else:
            calculated_end_date = (
                actual_start + timedelta(days=batch.duration_days - 1)
                if batch.duration_days and batch.duration_days >= 1
                else batch.end_date
            )
        if calculated_end_date and actual_start > calculated_end_date:
            return Response(
                {"error": {"code": "invalid_timeline", "message": "Actual activation date cannot exceed the declared end date.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        reqs = calculate_batch_problem_requirements(batch, start_date=actual_start, end_date=calculated_end_date)
        if not reqs["is_ready"]:
            return Response(
                {
                    "error": {
                        "code": "insufficient_problem_pool",
                        "message": "Batch cannot be activated until required LeetCode and HackerRank problem pools are imported.",
                        "details": reqs,
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        batch.actual_start_date = actual_start
        batch.end_date = calculated_end_date
        batch.lifecycle_status = Batch.LifecycleStatus.ACTIVE
        batch.is_active = True
        batch.activated_by = request.user
        batch.activated_at = timezone.now()
        batch.save()

        assignments_created = generate_student_assignments_for_batch(
            batch, start_date=actual_start, end_date=calculated_end_date
        )
        log_audit(
            action="BATCH_ACTIVATED",
            target_type="Batch",
            target_id=batch.id,
            college_id=batch.college_id,
            batch_id=batch.id,
            after_data={
                "actual_start_date": actual_start.isoformat(),
                "assignments_created": assignments_created,
            },
            request=request,
        )
        return Response(
            {
                "batch": BatchSerializer(self.get_queryset().get(id=batch.id)).data,
                "requirements": reqs,
                "assignments_created": assignments_created,
            }
        )

    @action(detail=True, methods=["post"], url_path="cancel")
    @transaction.atomic
    def cancel(self, request, pk=None):
        batch = Batch.objects.select_for_update().select_related("college").get(id=pk)
        if batch.lifecycle_status not in (Batch.LifecycleStatus.DRAFT, Batch.LifecycleStatus.INACTIVE):
            return Response(
                {"error": {"code": "invalid_transition", "message": "Only unactivated batches can be cancelled.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        batch.lifecycle_status = Batch.LifecycleStatus.CANCELLED
        batch.is_active = False
        batch.cancelled_at = timezone.now()
        batch.save()
        log_audit(
            action="BATCH_CANCELLED",
            target_type="Batch",
            target_id=batch.id,
            college_id=batch.college_id,
            batch_id=batch.id,
            request=request,
        )
        return Response(BatchSerializer(self.get_queryset().get(id=batch.id)).data)

    @action(detail=True, methods=["post"], url_path="close")
    @transaction.atomic
    def close(self, request, pk=None):
        """Explicitly close an ACTIVE manual-closing batch and transition it to COMPLETED."""
        batch = Batch.objects.select_for_update().select_related("college").get(id=pk)
        if batch.lifecycle_status != Batch.LifecycleStatus.ACTIVE:
            return Response(
                {
                    "error": {
                        "code": "invalid_transition",
                        "message": f"Only ACTIVE batches can be closed (current status: {batch.lifecycle_status}).",
                        "details": None,
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )
        if batch.timeline_mode != Batch.TimelineMode.MANUAL_CLOSING:
            return Response(
                {
                    "error": {
                        "code": "invalid_timeline_mode",
                        "message": "Timeline-based batches complete automatically on their completion date and cannot be manually closed.",
                        "details": None,
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        if request.data.get("confirmed") is not True:
            return Response(
                {
                    "error": {
                        "code": "confirmation_required",
                        "message": "Explicit confirmation (confirmed=true) is required to close a batch.",
                        "details": None,
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        now = timezone.now()
        batch.lifecycle_status = Batch.LifecycleStatus.COMPLETED
        batch.is_active = False
        batch.completed_at = now
        batch.save(update_fields=["lifecycle_status", "is_active", "completed_at", "updated_at"])
        log_audit(
            action="BATCH_MANUALLY_CLOSED",
            target_type="Batch",
            target_id=batch.id,
            college_id=batch.college_id,
            batch_id=batch.id,
            after_data={"completed_at": now.isoformat(), "closed_by": request.user.email},
            request=request,
        )
        return Response(BatchSerializer(self.get_queryset().get(id=batch.id)).data)

    @action(detail=False, methods=["post"], url_path="complete-expired")
    def complete_expired(self, request):
        from apps.organisations.lifecycle import complete_expired_batches

        completed_count = complete_expired_batches()
        return Response({"completed_count": completed_count})

    @action(detail=True, methods=["post"], url_path="remove-tutor")
    @transaction.atomic
    def remove_tutor(self, request, pk=None):
        batch = self.get_object()
        tutor_id = request.data.get("tutor_id")
        assignment = TutorBatchAssignment.objects.filter(batch=batch, tutor_id=tutor_id, is_active=True).first()
        if not assignment:
            return Response(
                {"error": {"code": "not_found", "message": "Active tutor assignment not found for this batch.", "details": None}},
                status=status.HTTP_404_NOT_FOUND,
            )
        assignment.is_active = False
        assignment.removed_at = timezone.now()
        assignment.save(update_fields=["is_active", "removed_at"])
        release_tutor_batch_review_locks(assignment.tutor, batch.id)
        log_audit(
            action="TUTOR_REMOVED_FROM_BATCH",
            target_type="Batch",
            target_id=batch.id,
            college_id=batch.college_id,
            batch_id=batch.id,
            before_data={"tutor_id": str(tutor_id), "is_active": True},
            after_data={"tutor_id": str(tutor_id), "is_active": False},
            request=request,
        )
        assignments = TutorBatchAssignment.objects.filter(batch=batch, is_active=True).select_related("tutor")
        return Response(TutorSummarySerializer(assignments, many=True).data)

    @action(detail=True, methods=["get"], url_path="details")
    def details(self, request, pk=None):
        from apps.students.models import StudentProfile

        batch = self.get_queryset().get(id=self.get_object().id)
        students = list(
            StudentProfile.objects.filter(batch=batch)
            .select_related("user", "department")
            .order_by("department__name", "registration_number")
        )
        dept_counts: dict[str, int] = {}
        for s in students:
            did = str(s.department_id)
            dept_counts[did] = dept_counts.get(did, 0) + 1

        departments_summary = [
            {
                "id": str(d.id),
                "name": d.name,
                "code": d.code,
                "students_count": dept_counts.get(str(d.id), 0),
            }
            for d in batch.departments.all()
        ]
        assignments = TutorBatchAssignment.objects.filter(batch=batch, is_active=True).select_related("tutor")
        return Response(
            {
                "batch": BatchSerializer(batch).data,
                "departments": departments_summary,
                "tutors": TutorSummarySerializer(assignments, many=True).data,
                "students": [
                    {
                        "id": str(s.id),
                        "full_name": s.user.full_name,
                        "registration_number": s.registration_number,
                        "department_id": str(s.department_id),
                        "department_name": s.department.name,
                        "department_code": s.department.code,
                        "is_active": s.user.is_active,
                    }
                    for s in students
                ],
            }
        )

    @action(detail=True, methods=["post"], url_path="add-department")
    @transaction.atomic
    def add_department(self, request, pk=None):
        batch = Batch.objects.select_for_update().select_related("college").get(id=pk)
        dept_id = request.data.get("department_id")
        if not dept_id:
            return Response(
                {"error": {"code": "invalid_payload", "message": "department_id is required.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        dept = get_object_or_404(Department, id=dept_id, is_active=True)
        if dept.college_id != batch.college_id:
            return Response(
                {"error": {"code": "college_mismatch", "message": "Department must belong to the same college as the batch.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        _, created = BatchDepartment.objects.get_or_create(batch=batch, department=dept)
        if not created:
            return Response(
                {"error": {"code": "duplicate_department", "message": "Department is already associated with this batch.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        log_audit(
            action="BATCH_DEPARTMENT_ADDED",
            target_type="Batch",
            target_id=batch.id,
            college_id=batch.college_id,
            batch_id=batch.id,
            after_data={"department_id": str(dept.id), "department_name": dept.name},
            request=request,
        )
        return Response(BatchSerializer(self.get_queryset().get(id=batch.id)).data)

    @action(detail=True, methods=["post"], url_path="remove-department")
    @transaction.atomic
    def remove_department(self, request, pk=None):
        from apps.students.models import StudentProfile

        batch = Batch.objects.select_for_update().select_related("college").get(id=pk)
        dept_id = request.data.get("department_id")
        if not dept_id:
            return Response(
                {"error": {"code": "invalid_payload", "message": "department_id is required.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        link = BatchDepartment.objects.filter(batch=batch, department_id=dept_id).select_related("department").first()
        if not link:
            return Response(
                {"error": {"code": "not_found", "message": "Department is not associated with this batch.", "details": None}},
                status=status.HTTP_404_NOT_FOUND,
            )
        if BatchDepartment.objects.filter(batch=batch).count() <= 1:
            return Response(
                {"error": {"code": "last_department", "message": "A batch must retain at least one department.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        affected_count = StudentProfile.objects.filter(batch=batch, department_id=dept_id).count()
        if affected_count > 0:
            return Response(
                {
                    "error": {
                        "code": "department_has_students",
                        "message": f"Cannot remove '{link.department.name}': {affected_count} student(s) from this department are currently assigned to the batch. Reassign or remove them first.",
                        "details": {"affected_students_count": affected_count},
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )
        dept_name = link.department.name
        link.delete()
        log_audit(
            action="BATCH_DEPARTMENT_REMOVED",
            target_type="Batch",
            target_id=batch.id,
            college_id=batch.college_id,
            batch_id=batch.id,
            before_data={"department_id": str(dept_id), "department_name": dept_name},
            request=request,
        )
        return Response(BatchSerializer(self.get_queryset().get(id=batch.id)).data)


class CollegeAdminManagementViewSet(viewsets.ModelViewSet):
    """Superuser CRUD for College Admin accounts."""

    permission_classes = [IsSuperuserRole]
    serializer_class = CollegeAdminAccountSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["college", "user__is_active"]
    search_fields = ["user__full_name", "user__email", "college__name", "college__code"]
    ordering_fields = ["created_at", "user__full_name"]

    def get_queryset(self):
        return (
            CollegeAdminProfile.objects.select_related("user", "college")
            .prefetch_related(
                Prefetch("user__invitation_outbox_entries", queryset=InvitationOutbox.objects.order_by("-created_at"))
            )
            .order_by("-created_at")
        )

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        profile = serializer.save()
        log_audit(
            action="COLLEGE_ADMIN_CREATED",
            target_type="CollegeAdminProfile",
            target_id=profile.id,
            college_id=profile.college_id,
            after_data={"email": profile.user.email, "full_name": profile.user.full_name, "college_id": str(profile.college_id)},
            request=self.request,
        )

    def perform_update(self, serializer):
        before = {
            "full_name": serializer.instance.user.full_name,
            "college_id": str(serializer.instance.college_id),
            "is_active": serializer.instance.user.is_active,
            "onboarding_status": serializer.instance.user.onboarding_status,
        }
        profile = serializer.save()
        if not profile.user.is_active and profile.user.onboarding_status == User.OnboardingStatus.ACTIVE:
            profile.user.onboarding_status = User.OnboardingStatus.SUSPENDED
            profile.user.save(update_fields=["onboarding_status", "updated_at"])
        if not profile.user.is_active:
            blacklist_user_refresh_tokens(profile.user)
        log_audit(
            action="COLLEGE_ADMIN_UPDATED",
            target_type="CollegeAdminProfile",
            target_id=profile.id,
            college_id=profile.college_id,
            before_data=before,
            after_data={
                "full_name": profile.user.full_name,
                "college_id": str(profile.college_id),
                "is_active": profile.user.is_active,
                "onboarding_status": profile.user.onboarding_status,
            },
            request=self.request,
        )

    def destroy(self, request, *args, **kwargs):
        return Response(
            {"error": {"code": "delete_forbidden", "message": "Accounts cannot be deleted. Deactivate the account instead.", "details": None}},
            status=status.HTTP_400_BAD_REQUEST,
        )

    @action(detail=True, methods=["post"], url_path="toggle-active")
    def toggle_active(self, request, pk=None):
        profile = self.get_object()
        toggle_user_account_status(profile.user, request=request, college_id=profile.college_id)
        return Response(CollegeAdminAccountSerializer(self.get_queryset().get(id=profile.id)).data)

    @action(detail=True, methods=["post"], url_path="reset-password")
    def reset_password(self, request, pk=None):
        profile = self.get_object()
        serializer = AdminSetPasswordSerializer(data=request.data, context={"target_user": profile.user})
        serializer.is_valid(raise_exception=True)
        admin_set_user_password(
            profile.user,
            new_password=serializer.validated_data["new_password"],
            request=request,
            college_id=profile.college_id,
        )
        refreshed = self.get_queryset().get(id=profile.id)
        return Response(
            {"detail": "College Admin password updated successfully.", "college_admin": CollegeAdminAccountSerializer(refreshed).data},
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], url_path="resend-invitation")
    def resend_invitation(self, request, pk=None):
        return Response(
            {
                "error": {
                    "code": "email_workflow_disabled",
                    "message": "Email invitations are disabled. Manage passwords directly through Super Admin actions.",
                    "details": None,
                }
            },
            status=status.HTTP_400_BAD_REQUEST,
        )


class AdminDangerZoneResetPreviewView(APIView):
    """Super Admin only: preview counts of records affected by Global Academic Data Reset."""

    permission_classes = [IsSuperuserRole]

    def get(self, request):
        return Response(preview_global_academic_reset(), status=status.HTTP_200_OK)


class AdminDangerZoneResetExecuteView(APIView):
    """Super Admin only: execute Global Academic Data Reset with strict confirmation phrase."""

    permission_classes = [IsSuperuserRole]

    def post(self, request):
        confirm = request.data.get("confirm")
        phrase = str(request.data.get("confirmation_phrase") or "").strip()
        if confirm not in (True, "true", "True", "1", 1) or phrase != "RESET ALL ACADEMIC DATA":
            return Response(
                {
                    "error": {
                        "code": "confirmation_required",
                        "message": "Type 'RESET ALL ACADEMIC DATA' and set confirm=true to execute global academic reset.",
                        "details": None,
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        result = execute_global_academic_reset(actor=request.user, request=request)
        return Response(result, status=status.HTTP_200_OK)
