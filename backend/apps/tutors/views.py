from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, generics, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import InvitationOutbox, User
from apps.accounts.permissions import IsSuperuserRole, IsTutorRole
from apps.accounts.utils import (
    blacklist_user_refresh_tokens,
    issue_password_reset_invitation,
    resend_user_invitation,
)
from apps.audit.services import log_audit
from apps.coding.models import CodingSubmission
from apps.coding.serializers import CodingSubmissionSerializer
from apps.coding.services import get_batch_local_today, get_student_day_detail, get_student_lifetime_coding_stats
from apps.courses.models import StudentTopicProgress
from apps.courses.serializers import StudentTopicProgressSerializer
from apps.courses.views import build_student_courses_summary
from apps.organisations.models import Batch, TutorBatchAssignment
from apps.projects.models import ProjectAssignment, ProjectSubmission
from apps.projects.serializers import ProjectAssignmentSerializer
from apps.students.models import StudentProfile
from apps.tutors.serializers import TutorAdminSerializer
from apps.tutors.utils import get_tutor_active_batch_ids, release_tutor_batch_review_locks


class TutorManagementViewSet(viewsets.ModelViewSet):
    """Superuser CRUD and batch allocation management for Tutors."""

    permission_classes = [IsSuperuserRole]
    serializer_class = TutorAdminSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["is_active"]
    search_fields = ["full_name", "email"]
    ordering_fields = ["full_name", "created_at"]

    def get_queryset(self):
        return (
            User.objects.filter(role=User.Role.TUTOR)
            .prefetch_related(
                "tutor_batch_assignments__batch__department__college",
                Prefetch("invitation_outbox_entries", queryset=InvitationOutbox.objects.order_by("-created_at")),
            )
            .order_by("-created_at")
        )

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        tutor = serializer.save()
        log_audit(
            action="TUTOR_CREATED",
            target_type="User",
            target_id=tutor.id,
            after_data={"email": tutor.email, "full_name": tutor.full_name},
            request=self.request,
        )

    def perform_update(self, serializer):
        before = {"email": serializer.instance.email, "full_name": serializer.instance.full_name, "is_active": serializer.instance.is_active}
        tutor = serializer.save()
        if not tutor.is_active:
            blacklist_user_refresh_tokens(tutor)
        log_audit(
            action="TUTOR_UPDATED",
            target_type="User",
            target_id=tutor.id,
            before_data=before,
            after_data={"email": tutor.email, "full_name": tutor.full_name, "is_active": tutor.is_active},
            request=self.request,
        )

    def destroy(self, request, *args, **kwargs):
        return Response(
            {"error": {"code": "delete_forbidden", "message": "Tutor accounts cannot be deleted. Deactivate instead.", "details": None}},
            status=status.HTTP_400_BAD_REQUEST,
        )

    @action(detail=True, methods=["post"], url_path="toggle-active")
    def toggle_active(self, request, pk=None):
        tutor = self.get_object()
        before = {"is_active": tutor.is_active}
        tutor.is_active = not tutor.is_active
        tutor.save(update_fields=["is_active", "updated_at"])
        if not tutor.is_active:
            blacklist_user_refresh_tokens(tutor)
        log_audit(
            action="ACCOUNT_STATUS_TOGGLED",
            target_type="User",
            target_id=tutor.id,
            before_data=before,
            after_data={"is_active": tutor.is_active},
            request=request,
        )
        return Response(TutorAdminSerializer(tutor).data)

    @action(detail=True, methods=["post"], url_path="reset-password")
    def reset_password(self, request, pk=None):
        tutor = self.get_object()
        delivered = issue_password_reset_invitation(tutor, request=request)
        if not delivered:
            return Response(
                {
                    "error": {
                        "code": "email_delivery_failed",
                        "message": "Password was reset, but the invitation email could not be delivered. Check email server configuration.",
                        "details": None,
                    }
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response({"detail": "Password reset invitation email sent."})

    @action(detail=True, methods=["post"], url_path="resend-invitation")
    def resend_invitation(self, request, pk=None):
        tutor = self.get_object()
        outbox = resend_user_invitation(
            tutor,
            subject="CSL Platform — Tutor Account Invitation",
            body_prefix=f"Hello {tutor.full_name},\n\nYour CSL Tutor account has been created.",
            request=request,
        )
        tutor._latest_outbox = outbox
        return Response(TutorAdminSerializer(tutor).data, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=["post"], url_path="assign-batches")
    @transaction.atomic
    def assign_batches(self, request, pk=None):
        tutor = self.get_object()
        batch_ids = request.data.get("batch_ids")
        if not isinstance(batch_ids, list) or not batch_ids:
            return Response(
                {"error": {"code": "invalid_payload", "message": "Provide a non-empty list of batch_ids.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        batches = list(Batch.objects.filter(id__in=batch_ids, is_active=True))
        if len(batches) != len(set(str(x) for x in batch_ids)):
            return Response(
                {"error": {"code": "invalid_batch", "message": "One or more batch IDs are invalid or inactive.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        now = timezone.now()
        for b in batches:
            obj, created = TutorBatchAssignment.objects.get_or_create(
                tutor=tutor,
                batch=b,
                defaults={"is_active": True, "assigned_by": request.user, "assigned_at": now},
            )
            if not created and not obj.is_active:
                obj.is_active = True
                obj.assigned_by = request.user
                obj.assigned_at = now
                obj.removed_at = None
                obj.save(update_fields=["is_active", "assigned_by", "assigned_at", "removed_at"])
        log_audit(
            action="TUTOR_BATCHES_ASSIGNED",
            target_type="User",
            target_id=tutor.id,
            after_data={"batch_ids": [str(b.id) for b in batches]},
            request=request,
        )
        return Response(TutorAdminSerializer(self.get_queryset().get(id=tutor.id)).data)

    @action(detail=True, methods=["post"], url_path="remove-batch")
    @transaction.atomic
    def remove_batch(self, request, pk=None):
        tutor = self.get_object()
        batch_id = request.data.get("batch_id")
        assignment = TutorBatchAssignment.objects.filter(tutor=tutor, batch_id=batch_id, is_active=True).first()
        if not assignment:
            return Response(
                {"error": {"code": "not_found", "message": "Active batch assignment not found.", "details": None}},
                status=status.HTTP_404_NOT_FOUND,
            )
        assignment.is_active = False
        assignment.removed_at = timezone.now()
        assignment.save(update_fields=["is_active", "removed_at"])
        release_tutor_batch_review_locks(tutor, batch_id)
        log_audit(
            action="TUTOR_REMOVED_FROM_BATCH",
            target_type="User",
            target_id=tutor.id,
            batch_id=batch_id,
            before_data={"is_active": True},
            after_data={"is_active": False},
            request=request,
        )
        return Response(TutorAdminSerializer(self.get_queryset().get(id=tutor.id)).data)


class TutorDashboardView(APIView):
    """Real DB-backed dashboard for Tutors across all currently assigned batches."""

    permission_classes = [IsTutorRole]

    def get(self, request):
        batch_ids = list(get_tutor_active_batch_ids(request.user))
        batches = (
            Batch.objects.filter(id__in=batch_ids, is_active=True)
            .select_related("department__college")
            .annotate(
                students_count=Count("students", filter=Q(students__user__is_active=True), distinct=True)
            )
        )
        total_students = StudentProfile.objects.filter(batch_id__in=batch_ids, user__is_active=True).count()

        coding_qs = CodingSubmission.objects.filter(batch_id__in=batch_ids)
        pending_coding = coding_qs.filter(status=CodingSubmission.Status.PENDING_REVIEW).count()
        total_coding = coding_qs.count()
        verified_coding = coding_qs.filter(status=CodingSubmission.Status.VERIFIED).count()

        proj_qs = ProjectAssignment.objects.filter(batch_id__in=batch_ids)
        pending_projects = proj_qs.filter(
            status__in=[ProjectAssignment.Status.SUBMITTED, ProjectAssignment.Status.UNDER_REVIEW, ProjectAssignment.Status.RESUBMITTED]
        ).count()
        total_projects = proj_qs.count()
        approved_projects = proj_qs.filter(status=ProjectAssignment.Status.APPROVED).count()

        topic_qs = StudentTopicProgress.objects.filter(assignment__batch_id__in=batch_ids)
        pending_topics = topic_qs.filter(status=StudentTopicProgress.Status.PENDING_APPROVAL).count()

        # Recent academic activity
        recent_coding = [
            {
                "type": "CODING",
                "id": str(c.id),
                "student_name": c.student.user.full_name,
                "registration_number": c.student.registration_number,
                "batch_name": c.batch.name,
                "summary": f"{c.platform} Slot #{c.slot_number} ({c.date})",
                "status": c.status,
                "timestamp": c.submitted_at,
            }
            for c in coding_qs.select_related("student__user", "batch").order_by("-submitted_at")[:6]
        ]

        # Students requiring attention (changes requested or pending coding/project/topic backlog)
        attention_students = []
        students = (
            StudentProfile.objects.filter(batch_id__in=batch_ids, user__is_active=True)
            .select_related("user", "batch")
            .annotate(
                coding_changes=Count("coding_submissions", filter=Q(coding_submissions__status=CodingSubmission.Status.CHANGES_REQUESTED), distinct=True),
                project_changes=Count("project_assignments", filter=Q(project_assignments__status=ProjectAssignment.Status.CHANGES_REQUESTED), distinct=True),
                topic_changes=Count("topic_progress", filter=Q(topic_progress__status=StudentTopicProgress.Status.CHANGES_REQUESTED), distinct=True),
                coding_verified=Count("coding_submissions", filter=Q(coding_submissions__status=CodingSubmission.Status.VERIFIED), distinct=True),
            )
            .order_by("-coding_changes", "-project_changes", "coding_verified")[:10]
        )
        for s in students:
            flags = []
            if s.coding_changes > 0:
                flags.append(f"{s.coding_changes} coding changes requested")
            if s.project_changes > 0:
                flags.append(f"{s.project_changes} project changes requested")
            if s.topic_changes > 0:
                flags.append(f"{s.topic_changes} topic changes requested")
            if s.coding_verified == 0:
                flags.append("No verified coding submissions yet")
            if flags:
                attention_students.append(
                    {
                        "student_id": str(s.id),
                        "full_name": s.user.full_name,
                        "registration_number": s.registration_number,
                        "batch_name": s.batch.name,
                        "reasons": flags,
                    }
                )

        return Response(
            {
                "assigned_batches": [
                    {
                        "id": str(b.id),
                        "name": b.name,
                        "code": b.code,
                        "department_name": b.department.name,
                        "college_name": b.department.college.name,
                        "students_count": b.students_count,
                    }
                    for b in batches
                ],
                "metrics": {
                    "assigned_batches_count": len(batch_ids),
                    "total_students": total_students,
                    "pending_coding_reviews": pending_coding,
                    "pending_project_reviews": pending_projects,
                    "pending_course_approvals": pending_topics,
                    "coding_verification_rate": round((verified_coding / total_coding) * 100, 1) if total_coding > 0 else 0.0,
                    "project_approval_rate": round((approved_projects / total_projects) * 100, 1) if total_projects > 0 else 0.0,
                },
                "recent_activity": recent_coding,
                "students_requiring_attention": attention_students,
            }
        )


class TutorBatchListView(APIView):
    permission_classes = [IsTutorRole]

    def get(self, request):
        batch_ids = get_tutor_active_batch_ids(request.user)
        batches = (
            Batch.objects.filter(id__in=batch_ids)
            .select_related("department__college")
            .prefetch_related("tutor_assignments__tutor", "working_schedules")
            .annotate(students_count=Count("students", filter=Q(students__user__is_active=True), distinct=True))
            .order_by("name")
        )
        result = []
        for b in batches:
            co_tutors = [
                {"id": str(a.tutor_id), "full_name": a.tutor.full_name, "email": a.tutor.email}
                for a in b.tutor_assignments.all()
                if a.is_active
            ]
            # Sort prefetched schedules in memory to avoid invalidating prefetch_related cache
            schedules = sorted(b.working_schedules.all(), key=lambda s: s.effective_from, reverse=True)
            latest_sched = schedules[0] if schedules else None
            result.append(
                {
                    "id": str(b.id),
                    "name": b.name,
                    "code": b.code,
                    "timezone": b.timezone,
                    "is_active": b.is_active,
                    "department_name": b.department.name,
                    "college_name": b.department.college.name,
                    "students_count": b.students_count,
                    "co_tutors": co_tutors,
                    "current_schedule": {
                        "effective_from": latest_sched.effective_from.isoformat() if latest_sched else None,
                        "saturday_working": latest_sched.saturday_working if latest_sched else False,
                        "sunday_working": latest_sched.sunday_working if latest_sched else False,
                    },
                }
            )
        return Response(result)


class TutorStudentListView(generics.ListAPIView):
    permission_classes = [IsTutorRole]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["batch", "user__is_active"]
    search_fields = ["user__full_name", "registration_number", "user__email"]
    ordering_fields = ["registration_number", "user__full_name"]

    def get_queryset(self):
        batch_ids = get_tutor_active_batch_ids(self.request.user)
        return (
            StudentProfile.objects.filter(batch_id__in=batch_ids)
            .select_related("user", "batch__department__college")
            .annotate(
                verified_coding=Count("coding_submissions", filter=Q(coding_submissions__status=CodingSubmission.Status.VERIFIED), distinct=True),
                pending_coding=Count("coding_submissions", filter=Q(coding_submissions__status=CodingSubmission.Status.PENDING_REVIEW), distinct=True),
                approved_topics=Count("topic_progress", filter=Q(topic_progress__status=StudentTopicProgress.Status.COMPLETED), distinct=True),
                approved_projects=Count("project_assignments", filter=Q(project_assignments__status=ProjectAssignment.Status.APPROVED), distinct=True),
            )
            .order_by("registration_number")
        )

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        items = page if page is not None else queryset
        data = [
            {
                "id": str(s.id),
                "full_name": s.user.full_name,
                "email": s.user.email,
                "registration_number": s.registration_number,
                "is_active": s.user.is_active,
                "batch_id": str(s.batch_id),
                "batch_name": s.batch.name,
                "batch_code": s.batch.code,
                "department_name": s.batch.department.name,
                "college_name": s.batch.department.college.name,
                "verified_coding": s.verified_coding,
                "pending_coding": s.pending_coding,
                "approved_topics": s.approved_topics,
                "approved_projects": s.approved_projects,
            }
            for s in items
        ]
        if page is not None:
            return self.get_paginated_response(data)
        return Response(data)


class TutorStudentDetailView(APIView):
    permission_classes = [IsTutorRole]

    def get(self, request, student_id):
        batch_ids = get_tutor_active_batch_ids(request.user)
        student = get_object_or_404(
            StudentProfile.objects.select_related("user", "batch__department__college"),
            id=student_id,
            batch_id__in=batch_ids,
        )
        now_utc = timezone.now()
        today_local = get_batch_local_today(student.batch, now_utc)
        today_coding = get_student_day_detail(student, today_local, now_utc=now_utc)
        coding_stats = get_student_lifetime_coding_stats(student, now_utc=now_utc)
        recent_submissions = CodingSubmission.objects.filter(student=student).select_related(
            "student__user", "batch", "verified_by", "locked_by"
        ).prefetch_related("review_history__actor")[:15]

        courses = build_student_courses_summary(student)

        projects = ProjectAssignment.objects.filter(student=student).select_related(
            "project", "student__user", "batch", "assigned_by"
        ).prefetch_related("submissions__reviewed_by", "submissions__review_history__actor")

        return Response(
            {
                "student": {
                    "id": str(student.id),
                    "full_name": student.user.full_name,
                    "email": student.user.email,
                    "registration_number": student.registration_number,
                    "is_active": student.user.is_active,
                    "batch_id": str(student.batch_id),
                    "batch_name": student.batch.name,
                    "batch_code": student.batch.code,
                    "department_name": student.batch.department.name,
                    "college_name": student.batch.department.college.name,
                },
                "today_coding": today_coding,
                "coding_stats": coding_stats,
                "recent_coding_submissions": CodingSubmissionSerializer(
                    recent_submissions, many=True, context={"now_utc": now_utc}
                ).data,
                "courses": courses,
                "projects": ProjectAssignmentSerializer(projects, many=True).data,
            }
        )


class TutorReviewsHubView(APIView):
    """Aggregated pending review queues across coding, projects, and course topics."""

    permission_classes = [IsTutorRole]

    def get(self, request):
        batch_ids = get_tutor_active_batch_ids(request.user)
        pending_coding = (
            CodingSubmission.objects.filter(batch_id__in=batch_ids, status=CodingSubmission.Status.PENDING_REVIEW)
            .select_related("student__user", "batch", "verified_by", "locked_by")
            .prefetch_related("review_history__actor")
            .order_by("submitted_at")[:50]
        )
        pending_topics = (
            StudentTopicProgress.objects.filter(
                assignment__batch_id__in=batch_ids, status=StudentTopicProgress.Status.PENDING_APPROVAL
            )
            .select_related("student__user", "assignment__batch", "assignment__course", "topic", "reviewed_by", "locked_by")
            .prefetch_related("review_history__actor")
            .order_by("submitted_at")[:50]
        )
        pending_projects = (
            ProjectAssignment.objects.filter(
                batch_id__in=batch_ids,
                status__in=[
                    ProjectAssignment.Status.SUBMITTED,
                    ProjectAssignment.Status.UNDER_REVIEW,
                    ProjectAssignment.Status.RESUBMITTED,
                ],
            )
            .select_related("project", "student__user", "batch", "assigned_by")
            .prefetch_related("submissions__reviewed_by", "submissions__locked_by", "submissions__review_history__actor")
            .order_by("assigned_at")[:50]
        )
        now_utc = timezone.now()
        return Response(
            {
                "coding": CodingSubmissionSerializer(pending_coding, many=True, context={"now_utc": now_utc}).data,
                "topics": StudentTopicProgressSerializer(pending_topics, many=True).data,
                "projects": ProjectAssignmentSerializer(pending_projects, many=True).data,
            }
        )
