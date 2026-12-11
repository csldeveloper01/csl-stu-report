from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Max, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, generics, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsStudentRole, IsTutorRole
from apps.audit.services import log_audit
from apps.coding.views import validate_active_review_lock
from apps.organisations.models import Batch
from apps.projects.models import (
    Project,
    ProjectAssignment,
    ProjectBatchAssignment,
    ProjectReviewHistory,
    ProjectSubmission,
)
from apps.projects.serializers import (
    ProjectAssignmentSerializer,
    ProjectReviewDecisionSerializer,
    ProjectSerializer,
    ProjectSubmissionCreateSerializer,
    ProjectSubmissionSerializer,
)
from apps.students.models import StudentProfile
from apps.tutors.utils import get_tutor_active_batch_ids


class TutorProjectViewSet(viewsets.ModelViewSet):
    """Tutor CRUD and shared batch-scoped access for individual projects."""

    permission_classes = [IsTutorRole]
    serializer_class = ProjectSerializer
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["title", "description"]
    ordering_fields = ["created_at", "due_date", "title"]

    def get_queryset(self):
        tutor_batches = get_tutor_active_batch_ids(self.request.user)
        return (
            Project.objects.filter(
                Q(assignments__batch_id__in=tutor_batches)
                | (Q(created_by=self.request.user) & Q(assignments__isnull=True))
            )
            .distinct()
            .select_related("created_by")
            .order_by("-created_at")
        )

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        assignment_scope = serializer.validated_data.pop("assignment_scope", ProjectAssignment.Scope.INDIVIDUAL)
        student_id = serializer.validated_data.pop("student_id", None)
        batch_id = serializer.validated_data.pop("batch_id", None)
        if assignment_scope == ProjectAssignment.Scope.BATCH and not batch_id:
            raise ValidationError({"batch_id": "Select an assigned batch when assigning to an entire batch."})

        project = serializer.save(created_by=request.user)

        log_audit(
            action="PROJECT_CREATED",
            target_type="Project",
            target_id=project.id,
            after_data={"title": project.title, "assignment_scope": assignment_scope},
            request=request,
        )

        if assignment_scope == ProjectAssignment.Scope.BATCH and batch_id:
            self._assign_to_batch(project, batch_id, request, due_date=project.due_date)
        elif student_id:
            self._assign_to_student(project, student_id, request)

        return Response(ProjectSerializer(project).data, status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        before = {"title": serializer.instance.title, "due_date": str(serializer.instance.due_date)}
        project = serializer.save()
        log_audit(
            action="PROJECT_UPDATED",
            target_type="Project",
            target_id=project.id,
            before_data=before,
            after_data={"title": project.title, "due_date": str(project.due_date)},
            request=self.request,
        )

    def destroy(self, request, *args, **kwargs):
        project = self.get_object()
        if project.assignments.exists():
            return Response(
                {"error": {"code": "delete_forbidden", "message": "Projects with existing student assignments cannot be deleted.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if project.created_by_id != request.user.id:
            raise PermissionDenied("Only the project creator can delete an unassigned project.")
        project.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    def _assign_to_student(self, project: Project, student_id, request) -> ProjectAssignment:
        tutor_batches = set(str(b) for b in get_tutor_active_batch_ids(request.user))
        student = get_object_or_404(
            StudentProfile.objects.select_related("batch__college", "user"),
            id=student_id,
            user__is_active=True,
        )
        if str(student.batch_id) not in tutor_batches:
            raise PermissionDenied("You can only assign projects to students in your assigned batches.")
        assignment, created = ProjectAssignment.objects.get_or_create(
            project=project,
            student=student,
            defaults={
                "batch": student.batch,
                "assignment_scope": ProjectAssignment.Scope.INDIVIDUAL,
                "due_date": project.due_date,
                "assigned_by": request.user,
                "status": ProjectAssignment.Status.ASSIGNED,
            },
        )
        if created:
            from apps.accounts.notifications import notify_students_project_assigned

            notify_students_project_assigned([assignment], tutor=request.user)
            log_audit(
                action="PROJECT_ASSIGNED_TO_STUDENT",
                target_type="ProjectAssignment",
                target_id=assignment.id,
                college_id=student.batch.college_id,
                batch_id=student.batch_id,
                after_data={"project_id": str(project.id), "student_id": str(student.id)},
                request=request,
            )
        return assignment

    def _assign_to_batch(self, project: Project, batch_id, request, *, due_date=None) -> dict:
        tutor_batches = set(str(b) for b in get_tutor_active_batch_ids(request.user))
        batch = get_object_or_404(Batch.objects.select_related("college"), id=batch_id, is_active=True)
        if str(batch.id) not in tutor_batches:
            raise PermissionDenied("You can only assign projects to batches assigned to you.")

        active_students = list(
            StudentProfile.objects.filter(batch=batch, user__is_active=True).select_related("user")
        )
        if not active_students:
            raise ValidationError({"batch_id": "Selected batch has no active eligible students."})

        effective_due = due_date if due_date is not None else project.due_date
        batch_assign, _ = ProjectBatchAssignment.objects.select_for_update().get_or_create(
            project=project,
            batch=batch,
            defaults={"assigned_by": request.user, "due_date": effective_due},
        )
        if effective_due is not None and batch_assign.due_date != effective_due:
            batch_assign.due_date = effective_due
            batch_assign.save(update_fields=["due_date"])

        existing_ids = set(
            ProjectAssignment.objects.filter(project=project, student__in=active_students).values_list("student_id", flat=True)
        )
        new_assignments = [
            ProjectAssignment(
                project=project,
                student=st,
                batch=batch,
                assignment_scope=ProjectAssignment.Scope.BATCH,
                batch_assignment=batch_assign,
                due_date=effective_due,
                assigned_by=request.user,
                status=ProjectAssignment.Status.ASSIGNED,
            )
            for st in active_students
            if st.id not in existing_ids
        ]
        if new_assignments:
            ProjectAssignment.objects.bulk_create(new_assignments)
            from apps.accounts.notifications import notify_students_project_assigned

            created_with_rel = list(
                ProjectAssignment.objects.filter(
                    project=project,
                    student_id__in=[a.student_id for a in new_assignments],
                ).select_related("project", "student__user")
            )
            notify_students_project_assigned(created_with_rel, tutor=request.user)

        log_audit(
            action="PROJECT_ASSIGNED_TO_BATCH",
            target_type="ProjectBatchAssignment",
            target_id=batch_assign.id,
            college_id=batch.college_id,
            batch_id=batch.id,
            after_data={
                "project_id": str(project.id),
                "batch_id": str(batch.id),
                "created_count": len(new_assignments),
                "existing_count": len(existing_ids),
                "total_students": len(active_students),
            },
            request=request,
        )
        return {
            "batch_assignment_id": str(batch_assign.id),
            "project_id": str(project.id),
            "project_title": project.title,
            "batch_id": str(batch.id),
            "batch_name": batch.name,
            "batch_code": batch.code,
            "assignment_scope": ProjectAssignment.Scope.BATCH,
            "deadline": effective_due,
            "created_count": len(new_assignments),
            "existing_count": len(existing_ids),
            "total_students": len(active_students),
        }

    @action(detail=True, methods=["post"], url_path="assign-student")
    @transaction.atomic
    def assign_student(self, request, pk=None):
        project = self.get_object()
        student_id = request.data.get("student_id")
        if not student_id:
            return Response(
                {"error": {"code": "missing_student", "message": "student_id is required.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if ProjectAssignment.objects.filter(project=project, student_id=student_id).exists():
            return Response(
                {"error": {"code": "duplicate_assignment", "message": "This project is already assigned to the student.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )
        assignment = self._assign_to_student(project, student_id, request)
        return Response(ProjectAssignmentSerializer(assignment).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="assign-batch")
    @transaction.atomic
    def assign_batch(self, request, pk=None):
        project = self.get_object()
        batch_id = request.data.get("batch_id")
        if not batch_id:
            return Response(
                {"error": {"code": "missing_batch", "message": "batch_id is required.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        raw_due = request.data.get("due_date")
        due_date = None
        if raw_due:
            dt_field = serializers.DateTimeField()
            due_date = dt_field.run_validation(raw_due)

        summary = self._assign_to_batch(project, batch_id, request, due_date=due_date)
        return Response(
            summary,
            status=status.HTTP_201_CREATED if summary["created_count"] > 0 else status.HTTP_200_OK,
        )


class TutorProjectAssignmentListView(generics.ListAPIView):
    permission_classes = [IsTutorRole]
    serializer_class = ProjectAssignmentSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["status", "batch", "student", "project", "assignment_scope"]
    search_fields = ["project__title", "student__user__full_name", "student__registration_number", "batch__name"]
    ordering_fields = ["assigned_at", "status"]

    def get_queryset(self):
        batch_ids = get_tutor_active_batch_ids(self.request.user)
        return (
            ProjectAssignment.objects.filter(batch_id__in=batch_ids)
            .select_related("project", "student__user", "batch", "assigned_by")
            .prefetch_related("submissions__reviewed_by", "submissions__locked_by", "submissions__review_history__actor")
            .order_by("-assigned_at")
        )


class TutorProjectAssignmentHistoryView(APIView):
    """Unified assignment history & progress summary across batch and individual project assignments."""

    permission_classes = [IsTutorRole]

    def get(self, request):
        batch_ids = get_tutor_active_batch_ids(request.user)
        history_rows = []

        batch_assignments = list(
            ProjectBatchAssignment.objects.filter(batch_id__in=batch_ids)
            .select_related("project", "batch", "assigned_by")
            .order_by("-assigned_at")
        )
        batch_agg = {
            row["batch_assignment_id"]: row
            for row in ProjectAssignment.objects.filter(batch_assignment__in=batch_assignments)
            .values("batch_assignment_id")
            .annotate(
                assigned_students_count=Count("id"),
                submissions_received_count=Count("id", filter=~Q(status=ProjectAssignment.Status.ASSIGNED)),
                pending_submissions_count=Count(
                    "id",
                    filter=Q(
                        status__in=[
                            ProjectAssignment.Status.SUBMITTED,
                            ProjectAssignment.Status.UNDER_REVIEW,
                            ProjectAssignment.Status.RESUBMITTED,
                        ]
                    ),
                ),
                reviewed_submissions_count=Count(
                    "id",
                    filter=Q(
                        status__in=[
                            ProjectAssignment.Status.APPROVED,
                            ProjectAssignment.Status.CHANGES_REQUESTED,
                        ]
                    ),
                ),
                approved_submissions_count=Count("id", filter=Q(status=ProjectAssignment.Status.APPROVED)),
            )
        }
        for ba in batch_assignments:
            counts = batch_agg.get(ba.id, {})
            history_rows.append(
                {
                    "id": str(ba.id),
                    "project_id": str(ba.project_id),
                    "project_title": ba.project.title,
                    "assignment_scope": ProjectAssignment.Scope.BATCH,
                    "batch_id": str(ba.batch_id),
                    "batch_name": ba.batch.name,
                    "batch_code": ba.batch.code,
                    "student_id": None,
                    "target_name": f"{ba.batch.name} ({ba.batch.code})",
                    "assigned_by_name": ba.assigned_by.full_name,
                    "assigned_at": ba.assigned_at,
                    "deadline": ba.due_date or ba.project.due_date,
                    "assigned_students_count": counts.get("assigned_students_count", 0),
                    "submissions_received_count": counts.get("submissions_received_count", 0),
                    "pending_submissions_count": counts.get("pending_submissions_count", 0),
                    "reviewed_submissions_count": counts.get("reviewed_submissions_count", 0),
                    "approved_submissions_count": counts.get("approved_submissions_count", 0),
                }
            )

        indiv_assignments = (
            ProjectAssignment.objects.filter(
                batch_id__in=batch_ids,
                assignment_scope=ProjectAssignment.Scope.INDIVIDUAL,
            )
            .select_related("project", "batch", "student__user", "assigned_by")
            .order_by("-assigned_at")
        )
        for ia in indiv_assignments:
            received = 1 if ia.status != ProjectAssignment.Status.ASSIGNED else 0
            pending = 1 if ia.status in (
                ProjectAssignment.Status.SUBMITTED,
                ProjectAssignment.Status.UNDER_REVIEW,
                ProjectAssignment.Status.RESUBMITTED,
            ) else 0
            reviewed = 1 if ia.status in (
                ProjectAssignment.Status.APPROVED,
                ProjectAssignment.Status.CHANGES_REQUESTED,
            ) else 0
            history_rows.append(
                {
                    "id": str(ia.id),
                    "project_id": str(ia.project_id),
                    "project_title": ia.project.title,
                    "assignment_scope": ProjectAssignment.Scope.INDIVIDUAL,
                    "batch_id": str(ia.batch_id),
                    "batch_name": ia.batch.name,
                    "batch_code": ia.batch.code,
                    "student_id": str(ia.student_id),
                    "target_name": f"{ia.student.user.full_name} ({ia.student.registration_number})",
                    "assigned_by_name": ia.assigned_by.full_name,
                    "assigned_at": ia.assigned_at,
                    "deadline": ia.due_date or ia.project.due_date,
                    "assigned_students_count": 1,
                    "submissions_received_count": received,
                    "pending_submissions_count": pending,
                    "reviewed_submissions_count": reviewed,
                    "approved_submissions_count": 1 if ia.status == ProjectAssignment.Status.APPROVED else 0,
                }
            )

        history_rows.sort(key=lambda r: r["assigned_at"], reverse=True)
        return Response(history_rows)


class TutorProjectAcquireLockView(APIView):
    permission_classes = [IsTutorRole]

    @transaction.atomic
    def post(self, request, pk):
        batch_ids = get_tutor_active_batch_ids(request.user)
        submission = get_object_or_404(
            ProjectSubmission.objects.select_for_update().select_related("assignment"),
            id=pk,
            assignment__batch_id__in=batch_ids,
        )
        if submission.status not in (ProjectSubmission.Status.SUBMITTED, ProjectSubmission.Status.UNDER_REVIEW):
            return Response(
                {"error": {"code": "not_reviewable", "message": f"Submission is already in {submission.status} state.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )
        now_utc = timezone.now()
        if (
            submission.locked_by_id
            and submission.locked_by_id != request.user.id
            and submission.lock_expires_at
            and submission.lock_expires_at > now_utc
        ):
            return Response(
                {"error": {"code": "review_locked", "message": f"Currently under review by {submission.locked_by.full_name}.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )

        submission.locked_by = request.user
        submission.locked_at = now_utc
        submission.lock_expires_at = now_utc + timedelta(minutes=settings.REVIEW_LOCK_MINUTES)
        if submission.status == ProjectSubmission.Status.SUBMITTED:
            submission.status = ProjectSubmission.Status.UNDER_REVIEW
            submission.assignment.status = ProjectAssignment.Status.UNDER_REVIEW
            submission.assignment.save(update_fields=["status"])
            ProjectReviewHistory.objects.create(
                submission=submission,
                event_type=ProjectReviewHistory.EventType.UNDER_REVIEW,
                actor=request.user,
            )
        submission.save()
        return Response(ProjectSubmissionSerializer(submission).data)


class TutorProjectReleaseLockView(APIView):
    permission_classes = [IsTutorRole]

    @transaction.atomic
    def post(self, request, pk):
        batch_ids = get_tutor_active_batch_ids(request.user)
        submission = get_object_or_404(
            ProjectSubmission.objects.select_for_update(),
            id=pk,
            assignment__batch_id__in=batch_ids,
        )
        if submission.locked_by_id == request.user.id:
            submission.locked_by = None
            submission.locked_at = None
            submission.lock_expires_at = None
            submission.save(update_fields=["locked_by", "locked_at", "lock_expires_at"])
        return Response(ProjectSubmissionSerializer(submission).data)


class TutorProjectReviewView(APIView):
    permission_classes = [IsTutorRole]

    @transaction.atomic
    def post(self, request, pk):
        batch_ids = get_tutor_active_batch_ids(request.user)
        submission = get_object_or_404(
            ProjectSubmission.objects.select_for_update().select_related("assignment__batch__college"),
            id=pk,
            assignment__batch_id__in=batch_ids,
        )
        serializer = ProjectReviewDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        decision = serializer.validated_data["decision"]
        feedback = serializer.validated_data.get("feedback", "").strip()

        if submission.status not in (ProjectSubmission.Status.SUBMITTED, ProjectSubmission.Status.UNDER_REVIEW):
            return Response(
                {"error": {"code": "already_reviewed", "message": f"Cannot review submission with status {submission.status}.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )
        now_utc = timezone.now()
        lock_err = validate_active_review_lock(submission, request.user, now_utc)
        if lock_err is not None:
            return lock_err

        before_status = submission.status
        submission.status = decision
        submission.reviewed_by = request.user
        submission.reviewed_at = now_utc
        submission.tutor_feedback = feedback
        submission.locked_by = None
        submission.locked_at = None
        submission.lock_expires_at = None
        submission.save()

        assignment = submission.assignment
        assignment.status = (
            ProjectAssignment.Status.APPROVED
            if decision == ProjectSubmission.Status.APPROVED
            else ProjectAssignment.Status.CHANGES_REQUESTED
        )
        assignment.save(update_fields=["status"])

        ProjectReviewHistory.objects.create(
            submission=submission,
            event_type=(
                ProjectReviewHistory.EventType.APPROVED
                if decision == ProjectSubmission.Status.APPROVED
                else ProjectReviewHistory.EventType.CHANGES_REQUESTED
            ),
            actor=request.user,
            feedback=feedback,
        )
        log_audit(
            action=f"PROJECT_SUBMISSION_{decision}",
            target_type="ProjectSubmission",
            target_id=submission.id,
            college_id=assignment.batch.college_id,
            batch_id=assignment.batch_id,
            before_data={"status": before_status},
            after_data={"status": decision, "attempt_number": submission.attempt_number, "feedback": feedback},
            request=request,
        )
        return Response(ProjectSubmissionSerializer(submission).data)


class StudentProjectListView(generics.ListAPIView):
    permission_classes = [IsStudentRole]
    serializer_class = ProjectAssignmentSerializer

    def get_queryset(self):
        return (
            ProjectAssignment.objects.filter(student=self.request.user.student_profile)
            .select_related("project", "student__user", "batch", "assigned_by")
            .prefetch_related("submissions__reviewed_by", "submissions__review_history__actor")
            .order_by("-assigned_at")
        )


class StudentProjectSubmitView(APIView):
    permission_classes = [IsStudentRole]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    @transaction.atomic
    def post(self, request, assignment_id):
        student = request.user.student_profile
        assignment = get_object_or_404(
            ProjectAssignment.objects.select_for_update().select_related("batch__college", "project"),
            id=assignment_id,
            student=student,
        )

        if assignment.status not in (
            ProjectAssignment.Status.ASSIGNED,
            ProjectAssignment.Status.CHANGES_REQUESTED,
        ):
            return Response(
                {
                    "error": {
                        "code": "invalid_state",
                        "message": f"Cannot submit project while status is {assignment.status}.",
                        "details": None,
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = ProjectSubmissionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        max_attempt = assignment.submissions.aggregate(m=Max("attempt_number"))["m"] or 0
        next_attempt = max_attempt + 1
        is_resubmission = assignment.status == ProjectAssignment.Status.CHANGES_REQUESTED

        submission = ProjectSubmission.objects.create(
            assignment=assignment,
            attempt_number=next_attempt,
            github_url=serializer.validated_data.get("github_url", ""),
            live_url=serializer.validated_data.get("live_url", ""),
            description=serializer.validated_data["description"],
            attachment=serializer.validated_data.get("attachment"),
            status=ProjectSubmission.Status.SUBMITTED,
        )
        assignment.status = (
            ProjectAssignment.Status.RESUBMITTED if is_resubmission else ProjectAssignment.Status.SUBMITTED
        )
        assignment.save(update_fields=["status"])

        ProjectReviewHistory.objects.create(
            submission=submission,
            event_type=(
                ProjectReviewHistory.EventType.RESUBMITTED
                if is_resubmission
                else ProjectReviewHistory.EventType.SUBMITTED
            ),
            actor=request.user,
            feedback=submission.description[:500],
        )
        log_audit(
            action="PROJECT_SUBMITTED",
            target_type="ProjectSubmission",
            target_id=submission.id,
            college_id=assignment.batch.college_id,
            batch_id=assignment.batch_id,
            after_data={"assignment_id": str(assignment.id), "attempt_number": next_attempt},
            request=request,
        )
        return Response(ProjectAssignmentSerializer(assignment).data, status=status.HTTP_201_CREATED)
