from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import InvitationOutbox, User
from apps.accounts.permissions import IsActiveAndPasswordReady, IsStudentRole, IsSuperuserRole
from apps.accounts.serializers import AdminSetPasswordSerializer, UserContextSerializer
from apps.accounts.utils import (
    admin_set_user_password,
    blacklist_user_refresh_tokens,
    toggle_user_account_status,
)
from apps.audit.services import log_audit
from apps.coding.models import CodingSubmission
from apps.coding.services import get_batch_local_today, get_student_day_detail, get_student_lifetime_coding_stats
from apps.courses.models import BatchCourseAssignment
from apps.courses.views import build_student_courses_summary
from apps.projects.models import ProjectAssignment
from apps.students.models import StudentProfile
from apps.students.serializers import ControlledBatchCorrectionSerializer, StudentAdminSerializer
from apps.students.services import build_student_full_profile_payload


class StudentManagementViewSet(viewsets.ModelViewSet):
    """Superuser CRUD and controlled administrative actions for Student accounts."""

    permission_classes = [IsSuperuserRole]
    serializer_class = StudentAdminSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["batch", "department", "batch__college", "user__is_active"]
    search_fields = ["user__full_name", "user__email", "registration_number", "mobile_number", "batch__code", "batch__name"]
    ordering_fields = ["registration_number", "created_at", "user__full_name"]

    def get_queryset(self):
        qs = (
            StudentProfile.objects.select_related("user", "batch__college", "department")
            .prefetch_related(
                Prefetch("user__invitation_outbox_entries", queryset=InvitationOutbox.objects.order_by("-created_at")),
                Prefetch(
                    "batch__course_assignments",
                    queryset=BatchCourseAssignment.objects.filter(is_active=True).select_related("course"),
                ),
            )
            .order_by("-created_at")
        )
        dept_legacy = self.request.query_params.get("batch__department")
        if dept_legacy:
            qs = qs.filter(department_id=dept_legacy)
        col_legacy = self.request.query_params.get("batch__department__college")
        if col_legacy:
            qs = qs.filter(batch__college_id=col_legacy)
        return qs

    @action(detail=True, methods=["get"], url_path="profile-details")
    def profile_details(self, request, pk=None):
        """Return full Personal, Academic, Coding, Project, and Account details for a student."""
        student = self.get_object()
        return Response(build_student_full_profile_payload(student))

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        student = serializer.instance
        payload = dict(serializer.data)
        generated_pw = getattr(student, "_generated_initial_password", None)
        if generated_pw:
            # One-time presentation strictly in immediate Super Admin creation response; never persisted/logged
            payload["generated_initial_password"] = generated_pw
            delattr(student, "_generated_initial_password")
        headers = self.get_success_headers(serializer.data)
        return Response(payload, status=status.HTTP_201_CREATED, headers=headers)

    def perform_create(self, serializer):
        student = serializer.save()
        log_audit(
            action="STUDENT_CREATED",
            target_type="StudentProfile",
            target_id=student.id,
            college_id=student.batch.college_id,
            batch_id=student.batch_id,
            after_data={
                "email": student.user.email or "",
                "full_name": student.user.full_name,
                "registration_number": student.registration_number,
                "batch_code": student.batch.code,
                "must_change_password": student.user.must_change_password,
            },
            request=self.request,
        )

    def perform_update(self, serializer):
        before = {
            "email": serializer.instance.user.email,
            "full_name": serializer.instance.user.full_name,
            "registration_number": serializer.instance.registration_number,
            "is_active": serializer.instance.user.is_active,
            "onboarding_status": serializer.instance.user.onboarding_status,
        }
        student = serializer.save()
        if not student.user.is_active and student.user.onboarding_status == User.OnboardingStatus.ACTIVE:
            student.user.onboarding_status = User.OnboardingStatus.SUSPENDED
            student.user.save(update_fields=["onboarding_status", "updated_at"])
        if not student.user.is_active:
            blacklist_user_refresh_tokens(student.user)
        log_audit(
            action="STUDENT_UPDATED",
            target_type="StudentProfile",
            target_id=student.id,
            college_id=student.batch.college_id,
            batch_id=student.batch_id,
            before_data=before,
            after_data={
                "email": student.user.email,
                "full_name": student.user.full_name,
                "registration_number": student.registration_number,
                "is_active": student.user.is_active,
                "onboarding_status": student.user.onboarding_status,
            },
            request=self.request,
        )

    def destroy(self, request, *args, **kwargs):
        from apps.organisations.deletion_services import delete_students_atomic, validate_delete_confirmation

        student = self.get_object()
        validate_delete_confirmation(request.data, require_phrase=False, entity_names=[student.user.full_name])
        result = delete_students_atomic([student.id], actor=request.user, request=request)
        return Response(result, status=status.HTTP_200_OK)

    @action(detail=False, methods=["post"], url_path="delete-preview")
    def delete_preview(self, request):
        from apps.organisations.deletion_services import parse_id_list, preview_student_deletion

        ids = parse_id_list(request.data.get("ids"))
        return Response(preview_student_deletion(ids), status=status.HTTP_200_OK)

    @action(detail=False, methods=["post"], url_path="bulk-delete")
    def bulk_delete(self, request):
        from apps.organisations.deletion_services import (
            delete_students_atomic,
            parse_id_list,
            validate_delete_confirmation,
        )

        ids = parse_id_list(request.data.get("ids"))
        names = list(StudentProfile.objects.filter(id__in=ids).select_related("user").values_list("user__full_name", flat=True))
        validate_delete_confirmation(request.data, require_phrase=len(ids) > 1, entity_names=names)
        result = delete_students_atomic(ids, actor=request.user, request=request)
        return Response(result, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"], url_path="toggle-active")
    def toggle_active(self, request, pk=None):
        student = self.get_object()
        toggle_user_account_status(
            student.user,
            request=request,
            college_id=student.batch.college_id,
            batch_id=student.batch_id,
        )
        return Response(StudentAdminSerializer(self.get_queryset().get(id=student.id)).data)

    @action(detail=True, methods=["post"], url_path="reset-password")
    def reset_password(self, request, pk=None):
        student = self.get_object()
        serializer = AdminSetPasswordSerializer(data=request.data, context={"target_user": student.user})
        serializer.is_valid(raise_exception=True)
        admin_set_user_password(
            student.user,
            new_password=serializer.validated_data["new_password"],
            request=request,
            college_id=student.batch.college_id,
            batch_id=student.batch_id,
        )
        refreshed = self.get_queryset().get(id=student.id)
        return Response(
            {"detail": "Student password updated successfully.", "student": StudentAdminSerializer(refreshed).data},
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

    @action(detail=True, methods=["post"], url_path="correct-batch")
    @transaction.atomic
    def correct_batch(self, request, pk=None):
        """Controlled administrative correction of an erroneous initial batch allocation."""
        student = self.get_object()
        serializer = ControlledBatchCorrectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_batch = serializer.validated_data["batch_id"]
        reason = serializer.validated_data["reason"].strip()

        if new_batch.id == student.batch_id:
            return Response(
                {"error": {"code": "same_batch", "message": "Student is already allocated to this batch.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        from apps.organisations.models import BatchDepartment

        if not BatchDepartment.objects.filter(batch=new_batch, department_id=student.department_id).exists():
            return Response(
                {
                    "error": {
                        "code": "department_mismatch",
                        "message": "Student's department is not associated with the target batch.",
                        "details": None,
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        old_batch = student.batch
        student.batch = new_batch
        student._allow_controlled_batch_correction = True
        student.save(update_fields=["batch", "updated_at"])

        log_audit(
            action="STUDENT_BATCH_CORRECTED",
            target_type="StudentProfile",
            target_id=student.id,
            college_id=new_batch.college_id,
            batch_id=new_batch.id,
            before_data={"batch_id": str(old_batch.id), "batch_code": old_batch.code, "batch_name": old_batch.name},
            after_data={"batch_id": str(new_batch.id), "batch_code": new_batch.code, "batch_name": new_batch.name, "reason": reason},
            request=request,
        )
        return Response(StudentAdminSerializer(student).data)

    @action(detail=True, methods=["post"], url_path="update-registration-number")
    @transaction.atomic
    def update_registration_number(self, request, pk=None):
        """Super Admin registration number update (supports admin override after student one-time edit)."""
        from apps.students.credentials import normalize_registration_number

        student = (
            StudentProfile.objects.select_for_update()
            .select_related("user", "batch__college", "department", "registration_number_changed_by")
            .filter(id=pk)
            .first()
        )
        if student is None:
            return Response(
                {"error": {"code": "not_found", "message": "Student not found.", "details": None}},
                status=status.HTTP_404_NOT_FOUND,
            )

        raw_reg = request.data.get("registration_number")
        new_reg_no = normalize_registration_number(str(raw_reg or ""))
        if not new_reg_no:
            return Response(
                {"error": {"code": "invalid_registration_number", "message": "Registration number is required.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(new_reg_no) < 4:
            return Response(
                {"error": {"code": "invalid_registration_number", "message": "Registration number must contain at least 4 characters.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if new_reg_no == student.registration_number:
            return Response(
                {"error": {"code": "unchanged_registration_number", "message": "New registration number matches the current registration number.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if StudentProfile.objects.filter(registration_number=new_reg_no).exclude(id=student.id).exists():
            return Response(
                {"error": {"code": "duplicate_registration_number", "message": "A student with this registration number already exists.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        old_reg_no = student.registration_number
        reason = str(request.data.get("reason") or "").strip()[:500]
        if not student.original_registration_number:
            student.original_registration_number = old_reg_no
        student.registration_number = new_reg_no
        student.registration_number_changed_at = timezone.now()
        student.registration_number_changed_by = request.user
        student._allow_admin_reg_no_override = True
        student.save(
            update_fields=[
                "original_registration_number",
                "registration_number",
                "registration_number_changed_at",
                "registration_number_changed_by",
                "updated_at",
            ]
        )

        log_audit(
            action="STUDENT_REGISTRATION_NUMBER_UPDATED",
            target_type="StudentProfile",
            target_id=student.id,
            college_id=student.batch.college_id,
            batch_id=student.batch_id,
            before_data={"registration_number": old_reg_no},
            after_data={
                "registration_number": new_reg_no,
                "original_registration_number": student.original_registration_number,
                "reason": reason,
                "admin_override": True,
            },
            request=request,
        )
        return Response(StudentAdminSerializer(student).data)


class StudentDashboardView(APIView):
    """Real database-backed student dashboard aggregating coding, courses, and projects."""

    permission_classes = [IsStudentRole]

    def get(self, request):
        student = StudentProfile.objects.select_related("user", "batch__college", "department").get(user=request.user)
        request.user.student_profile = student
        now_utc = timezone.now()
        today_local = get_batch_local_today(student.batch, now_utc)
        today_detail = get_student_day_detail(student, today_local, now_utc=now_utc)
        lifetime_coding = get_student_lifetime_coding_stats(student, now_utc=now_utc)

        # Courses summary (batch-loaded, zero N+1)
        courses_list = build_student_courses_summary(student)
        total_topics = sum(c["total_topics"] for c in courses_list)
        approved_topics = sum(c["approved_topics"] for c in courses_list)
        pending_topics = sum(c["pending_approvals"] for c in courses_list)
        changes_topics = sum(c["changes_requested"] for c in courses_list)

        # Projects summary (single aggregated query)
        project_summary = ProjectAssignment.objects.filter(student=student).aggregate(
            total=Count("id"),
            assigned=Count("id", filter=Q(status=ProjectAssignment.Status.ASSIGNED)),
            pending_review=Count(
                "id",
                filter=Q(
                    status__in=[
                        ProjectAssignment.Status.SUBMITTED,
                        ProjectAssignment.Status.UNDER_REVIEW,
                        ProjectAssignment.Status.RESUBMITTED,
                    ]
                ),
            ),
            changes_requested=Count("id", filter=Q(status=ProjectAssignment.Status.CHANGES_REQUESTED)),
            approved=Count("id", filter=Q(status=ProjectAssignment.Status.APPROVED)),
        )

        recent_coding = list(
            CodingSubmission.objects.filter(student=student)
            .order_by("-submitted_at")[:5]
            .values("id", "date", "platform", "slot_number", "status", "tutor_feedback", "submitted_at")
        )

        from apps.assessments.models import AssessmentResult
        from apps.attendance.models import TutorAttendanceSubmission
        from apps.attendance.services import get_student_attendance_summary
        from apps.organisations.lifecycle import ensure_batch_current_lifecycle, get_batch_today

        batch = ensure_batch_current_lifecycle(student.batch, now_utc=now_utc)
        batch_today = get_batch_today(batch, now_utc=now_utc)
        today_plan = (
            TutorAttendanceSubmission.objects.filter(batch=batch, date=batch_today)
            .select_related("course", "tutor")
            .order_by("-submitted_at")
            .first()
        )
        attendance_summary = get_student_attendance_summary(student, now_utc=now_utc)
        assessment_results = [
            {
                "id": str(ar.id),
                "assessment_id": str(ar.assessment_id),
                "title": ar.assessment.title,
                "assessment_date": ar.assessment.assessment_date.isoformat(),
                "marks_obtained": float(ar.marks_obtained),
                "maximum_marks": float(ar.assessment.maximum_marks),
                "percentage": round((float(ar.marks_obtained) / float(ar.assessment.maximum_marks)) * 100, 1)
                if ar.assessment.maximum_marks > 0
                else 0.0,
            }
            for ar in AssessmentResult.objects.filter(student=student)
            .select_related("assessment")
            .order_by("-assessment__assessment_date")[:10]
        ]

        return Response(
            {
                "student": UserContextSerializer(request.user).data,
                "batch_timeline": {
                    "lifecycle_status": batch.lifecycle_status,
                    "planned_start_date": batch.planned_start_date.isoformat() if batch.planned_start_date else None,
                    "actual_start_date": batch.actual_start_date.isoformat() if batch.actual_start_date else None,
                    "end_date": batch.end_date.isoformat() if batch.end_date else None,
                },
                "today_coding": today_detail,
                "coding_stats": lifetime_coding,
                "attendance": attendance_summary,
                "assessments": assessment_results,
                "course_summary": {
                    "assigned_courses": len(courses_list),
                    "total_topics": total_topics,
                    "approved_topics": approved_topics,
                    "pending_approvals": pending_topics,
                    "changes_requested": changes_topics,
                    "overall_completion_percentage": round((approved_topics / total_topics) * 100, 1) if total_topics > 0 else 0.0,
                    "courses": courses_list,
                },
                "project_summary": project_summary,
                "recent_coding_submissions": recent_coding,
                "todays_topics": (
                    {
                        "date": today_plan.date.isoformat(),
                        "batch_name": batch.name,
                        "batch_code": batch.code,
                        "tutor_name": today_plan.tutor.full_name,
                        "course_id": str(today_plan.course_id) if today_plan.course_id else None,
                        "course_name": today_plan.course_title_snapshot or (today_plan.course.title if today_plan.course else None),
                        "subtopics": today_plan.subtopic_snapshots or [],
                        "assessment_work": today_plan.assessment_work,
                        "project_work": today_plan.project_work,
                        "activity_description": today_plan.activity_description,
                    }
                    if today_plan
                    else None
                ),
            }
        )


class StudentRegistrationNumberUpdateView(APIView):
    """Allow an authenticated student (regardless of batch activation status) to update their registration number strictly once."""

    permission_classes = [IsActiveAndPasswordReady]

    @transaction.atomic
    def post(self, request):
        from apps.students.credentials import normalize_registration_number

        if request.user.role != User.Role.STUDENT:
            return Response(
                {"error": {"code": "forbidden", "message": "Only students can access this endpoint.", "details": None}},
                status=status.HTTP_403_FORBIDDEN,
            )

        student = (
            StudentProfile.objects.select_for_update()
            .select_related("user", "batch__college", "department")
            .filter(user=request.user)
            .first()
        )
        if student is None:
            return Response(
                {"error": {"code": "not_found", "message": "Student profile not found.", "details": None}},
                status=status.HTTP_404_NOT_FOUND,
            )
        if student.student_reg_no_updated:
            return Response(
                {
                    "error": {
                        "code": "registration_number_already_updated",
                        "message": "Your one-time registration number update has already been used.",
                        "details": {
                            "original_registration_number": student.original_registration_number,
                            "changed_at": (
                                student.registration_number_changed_at.isoformat()
                                if student.registration_number_changed_at
                                else None
                            ),
                        },
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )

        raw_reg = request.data.get("registration_number")
        new_reg_no = normalize_registration_number(str(raw_reg or ""))
        if not new_reg_no:
            return Response(
                {"error": {"code": "invalid_registration_number", "message": "Registration number is required.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(new_reg_no) < 4:
            return Response(
                {"error": {"code": "invalid_registration_number", "message": "Registration number must contain at least 4 characters.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if new_reg_no == student.registration_number:
            return Response(
                {"error": {"code": "unchanged_registration_number", "message": "New registration number matches your current registration number.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if StudentProfile.objects.filter(registration_number=new_reg_no).exclude(id=student.id).exists():
            return Response(
                {"error": {"code": "duplicate_registration_number", "message": "A student with this registration number already exists.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        old_reg_no = student.registration_number
        if not student.original_registration_number:
            student.original_registration_number = old_reg_no
        student.registration_number = new_reg_no
        student.student_reg_no_updated = True
        student.registration_number_changed_at = timezone.now()
        student.registration_number_changed_by = request.user
        student._allow_one_time_reg_no_update = True
        student.save(
            update_fields=[
                "original_registration_number",
                "registration_number",
                "student_reg_no_updated",
                "registration_number_changed_at",
                "registration_number_changed_by",
                "updated_at",
            ]
        )

        log_audit(
            actor=request.user,
            action="STUDENT_SELF_REGISTRATION_NUMBER_UPDATED",
            target_type="StudentProfile",
            target_id=student.id,
            college_id=student.batch.college_id,
            batch_id=student.batch_id,
            before_data={"registration_number": old_reg_no},
            after_data={
                "registration_number": new_reg_no,
                "original_registration_number": student.original_registration_number,
            },
            request=request,
        )
        request.user.refresh_from_db()
        return Response(
            {
                "registration_number": student.registration_number,
                "student_reg_no_updated": student.student_reg_no_updated,
                "user": UserContextSerializer(request.user).data,
            },
            status=status.HTTP_200_OK,
        )
