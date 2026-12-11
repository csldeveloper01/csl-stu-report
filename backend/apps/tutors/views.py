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
from apps.accounts.serializers import AdminSetPasswordSerializer
from apps.accounts.utils import (
    admin_set_user_password,
    blacklist_user_refresh_tokens,
    toggle_user_account_status,
)
from apps.audit.services import log_audit
from apps.coding.models import CodingSubmission
from apps.coding.serializers import CodingSubmissionSerializer
from apps.courses.models import BatchCourseAssignment, StudentCourseCompletion, StudentTopicProgress
from apps.courses.serializers import StudentCourseCompletionSerializer, StudentTopicProgressSerializer
from apps.organisations.models import Batch, TutorBatchAssignment
from apps.projects.models import ProjectAssignment, ProjectSubmission
from apps.projects.serializers import ProjectAssignmentSerializer
from apps.students.models import StudentProfile
from apps.students.services import build_student_full_profile_payload, extract_assigned_courses_for_student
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
                "tutor_batch_assignments__batch__college",
                "tutor_batch_assignments__batch__departments",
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
        before = {
            "email": serializer.instance.email,
            "full_name": serializer.instance.full_name,
            "is_active": serializer.instance.is_active,
            "onboarding_status": serializer.instance.onboarding_status,
        }
        tutor = serializer.save()
        if not tutor.is_active and tutor.onboarding_status == User.OnboardingStatus.ACTIVE:
            tutor.onboarding_status = User.OnboardingStatus.SUSPENDED
            tutor.save(update_fields=["onboarding_status", "updated_at"])
        if not tutor.is_active:
            blacklist_user_refresh_tokens(tutor)
        log_audit(
            action="TUTOR_UPDATED",
            target_type="User",
            target_id=tutor.id,
            before_data=before,
            after_data={
                "email": tutor.email,
                "full_name": tutor.full_name,
                "is_active": tutor.is_active,
                "onboarding_status": tutor.onboarding_status,
            },
            request=self.request,
        )

    def destroy(self, request, *args, **kwargs):
        from apps.organisations.deletion_services import delete_tutors_atomic, validate_delete_confirmation

        tutor = self.get_object()
        validate_delete_confirmation(request.data, require_phrase=False, entity_names=[tutor.full_name])
        result = delete_tutors_atomic([tutor.id], actor=request.user, request=request)
        return Response(result, status=status.HTTP_200_OK)

    @action(detail=False, methods=["post"], url_path="delete-preview")
    def delete_preview(self, request):
        from apps.organisations.deletion_services import parse_id_list, preview_tutor_deletion

        ids = parse_id_list(request.data.get("ids"))
        return Response(preview_tutor_deletion(ids), status=status.HTTP_200_OK)

    @action(detail=False, methods=["post"], url_path="bulk-delete")
    def bulk_delete(self, request):
        from apps.organisations.deletion_services import (
            delete_tutors_atomic,
            parse_id_list,
            validate_delete_confirmation,
        )

        ids = parse_id_list(request.data.get("ids"))
        names = list(User.objects.filter(id__in=ids, role=User.Role.TUTOR).values_list("full_name", flat=True))
        validate_delete_confirmation(request.data, require_phrase=len(ids) > 1, entity_names=names)
        result = delete_tutors_atomic(ids, actor=request.user, request=request)
        return Response(result, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"], url_path="toggle-active")
    def toggle_active(self, request, pk=None):
        tutor = toggle_user_account_status(self.get_object(), request=request)
        return Response(TutorAdminSerializer(self.get_queryset().get(id=tutor.id)).data)

    @action(detail=True, methods=["post"], url_path="reset-password")
    def reset_password(self, request, pk=None):
        tutor = self.get_object()
        serializer = AdminSetPasswordSerializer(data=request.data, context={"target_user": tutor})
        serializer.is_valid(raise_exception=True)
        updated = admin_set_user_password(
            tutor, new_password=serializer.validated_data["new_password"], request=request
        )
        return Response(
            {"detail": "Tutor password updated successfully.", "tutor": TutorAdminSerializer(updated).data},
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
        from datetime import time as dt_time
        from django.conf import settings
        from apps.assessments.models import Assessment
        from apps.attendance.models import AttendanceSession
        from apps.coding.models import BatchProblem
        from apps.coding.pool_services import compute_working_dates
        from apps.organisations.lifecycle import ensure_batch_current_lifecycle, get_batch_today, get_batch_zone

        now_utc = timezone.now()
        batch_ids = list(get_tutor_active_batch_ids(request.user))

        if not batch_ids:
            return Response(
                {
                    "assigned_batches": [],
                    "batch_readiness": [],
                    "action_needed": [],
                    "metrics": {
                        "assigned_batches_count": 0,
                        "total_students": 0,
                        "pending_coding_reviews": 0,
                        "pending_project_reviews": 0,
                        "pending_course_approvals": 0,
                        "pending_course_completions": 0,
                        "pending_problem_imports": 0,
                        "assessments_count": 0,
                        "coding_verification_rate": 0.0,
                        "project_approval_rate": 0.0,
                    },
                    "recent_activity": [],
                    "students_requiring_attention": [],
                }
            )

        all_assigned_batches = list(
            Batch.objects.filter(id__in=batch_ids)
            .exclude(lifecycle_status=Batch.LifecycleStatus.CANCELLED)
            .select_related("college")
            .prefetch_related("departments")
            .annotate(students_count=Count("students", filter=Q(students__user__is_active=True), distinct=True))
            .order_by("-created_at", "name")
        )
        total_students = sum(b.students_count for b in all_assigned_batches)

        # Single aggregate query for CodingSubmission metrics
        coding_qs = CodingSubmission.objects.filter(batch_id__in=batch_ids)
        coding_agg = coding_qs.aggregate(
            total=Count("id"),
            pending=Count("id", filter=Q(status=CodingSubmission.Status.PENDING_REVIEW)),
            verified=Count("id", filter=Q(status=CodingSubmission.Status.VERIFIED)),
            changes_requested=Count("id", filter=Q(status=CodingSubmission.Status.CHANGES_REQUESTED)),
        )
        pending_coding = coding_agg["pending"] or 0
        total_coding = coding_agg["total"] or 0
        verified_coding = coding_agg["verified"] or 0
        changes_requested_coding = coding_agg["changes_requested"] or 0

        # Single aggregate query for ProjectAssignment metrics
        proj_qs = ProjectAssignment.objects.filter(batch_id__in=batch_ids)
        proj_agg = proj_qs.aggregate(
            total=Count("id"),
            pending=Count(
                "id",
                filter=Q(
                    status__in=[
                        ProjectAssignment.Status.SUBMITTED,
                        ProjectAssignment.Status.UNDER_REVIEW,
                        ProjectAssignment.Status.RESUBMITTED,
                    ]
                ),
            ),
            approved=Count("id", filter=Q(status=ProjectAssignment.Status.APPROVED)),
        )
        pending_projects = proj_agg["pending"] or 0
        total_projects = proj_agg["total"] or 0
        approved_projects = proj_agg["approved"] or 0

        pending_topics = StudentTopicProgress.objects.filter(
            assignment__batch_id__in=batch_ids,
            status=StudentTopicProgress.Status.PENDING_APPROVAL,
        ).count()
        pending_course_completions = StudentCourseCompletion.objects.filter(
            assignment__batch_id__in=batch_ids,
            status=StudentCourseCompletion.Status.PENDING_TUTOR_APPROVAL,
        ).count()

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

        # Bulk-fetch problem pool counts by (batch_id, platform) -> 1 query
        pool_counts = {}
        for row in (
            BatchProblem.objects.filter(batch_id__in=batch_ids, is_validated=True)
            .values("batch_id", "platform")
            .annotate(c=Count("id"))
        ):
            pool_counts[(str(row["batch_id"]), row["platform"])] = row["c"]

        # Bulk-fetch today's submitted attendance sessions -> 1 query
        today_dates = {get_batch_today(b, now_utc) for b in all_assigned_batches}
        submitted_sessions = {
            (str(s.batch_id), s.date, s.session_type)
            for s in AttendanceSession.objects.filter(batch_id__in=batch_ids, date__in=today_dates)
        }

        # Bulk-fetch assessments and result counts -> 1 query
        assessments_rows = list(
            Assessment.objects.filter(batch_id__in=batch_ids)
            .select_related("batch")
            .annotate(res_cnt=Count("results", distinct=True))
            .order_by("-assessment_date")
        )
        assessments_count = len(assessments_rows)

        lc_per_day = settings.CODING_DAILY_LEETCODE_TARGET
        hr_per_day = settings.CODING_DAILY_HACKERRANK_TARGET
        batch_readiness = []
        action_needed = []
        pending_problem_imports = 0

        for b in all_assigned_batches:
            b = ensure_batch_current_lifecycle(b, now_utc=now_utc)
            working_days = len(compute_working_dates(b))
            req_lc = working_days * lc_per_day
            req_hr = working_days * hr_per_day
            imp_lc = pool_counts.get((str(b.id), CodingSubmission.Platform.LEETCODE), 0)
            imp_hr = pool_counts.get((str(b.id), CodingSubmission.Platform.HACKERRANK), 0)
            shortages = []
            if working_days == 0:
                shortages.append("Batch timeline has 0 eligible working days.")
            if imp_lc < req_lc:
                shortages.append(f"LeetCode shortage: {imp_lc}/{req_lc} imported (need {req_lc - imp_lc} more).")
            if imp_hr < req_hr:
                shortages.append(f"HackerRank shortage: {imp_hr}/{req_hr} imported (need {req_hr - imp_hr} more).")
            is_ready = working_days > 0 and imp_lc >= req_lc and imp_hr >= req_hr

            reqs = {
                "working_days": working_days,
                "daily_leetcode_target": lc_per_day,
                "daily_hackerrank_target": hr_per_day,
                "required_leetcode": req_lc,
                "required_hackerrank": req_hr,
                "total_required": req_lc + req_hr,
                "imported_leetcode": imp_lc,
                "imported_hackerrank": imp_hr,
                "total_imported": imp_lc + imp_hr,
                "is_ready": is_ready,
                "shortages": shortages,
            }

            if b.lifecycle_status in (Batch.LifecycleStatus.DRAFT, Batch.LifecycleStatus.INACTIVE):
                if not is_ready:
                    pending_problem_imports += 1
                    missing_total = max(0, req_lc - imp_lc) + max(0, req_hr - imp_hr)
                    action_needed.append(
                        {
                            "id": f"pool-{b.id}",
                            "category": "PROBLEM_POOL",
                            "priority": "HIGH",
                            "title": "Import Problem Pool",
                            "description": f"{b.name} requires {max(0, req_lc - imp_lc)} LeetCode and {max(0, req_hr - imp_hr)} HackerRank problems before activation.",
                            "batch_id": str(b.id),
                            "batch_name": b.name,
                            "count": missing_total,
                            "deadline_hint": f"Planned start: {b.planned_start_date.isoformat()}" if b.planned_start_date else None,
                            "action_url": "/tutor/problems",
                        }
                    )
                else:
                    action_needed.append(
                        {
                            "id": f"awaiting-act-{b.id}",
                            "category": "AWAITING_ACTIVATION",
                            "priority": "NORMAL",
                            "title": "Ready for Super Admin Activation",
                            "description": f"{b.name} has all {req_lc + req_hr} required problems imported and is awaiting activation.",
                            "batch_id": str(b.id),
                            "batch_name": b.name,
                            "count": 1,
                            "deadline_hint": f"Planned start: {b.planned_start_date.isoformat()}" if b.planned_start_date else None,
                            "action_url": "/tutor/batches",
                        }
                    )

            if b.lifecycle_status == Batch.LifecycleStatus.ACTIVE and b.students_count > 0:
                tz = get_batch_zone(b)
                now_local = now_utc.astimezone(tz)
                today_local = now_local.date()
                local_time = now_local.time()
                within_timeline = (not b.actual_start_date or today_local >= b.actual_start_date) and (
                    not b.end_date or today_local <= b.end_date
                )
                if within_timeline:
                    if local_time >= dt_time(8, 30) and (str(b.id), today_local, AttendanceSession.SessionType.MORNING) not in submitted_sessions:
                        action_needed.append(
                            {
                                "id": f"att-morning-{b.id}",
                                "category": "ATTENDANCE",
                                "priority": "HIGH",
                                "title": "Submit Morning Attendance",
                                "description": f"Today's Morning (08:30) attendance for {b.name} is open and not yet submitted.",
                                "batch_id": str(b.id),
                                "batch_name": b.name,
                                "count": b.students_count,
                                "deadline_hint": f"Today ({today_local.isoformat()})",
                                "action_url": "/tutor/attendance",
                            }
                        )
                    if local_time >= dt_time(12, 0) and (str(b.id), today_local, AttendanceSession.SessionType.AFTERNOON) not in submitted_sessions:
                        action_needed.append(
                            {
                                "id": f"att-afternoon-{b.id}",
                                "category": "ATTENDANCE",
                                "priority": "HIGH",
                                "title": "Submit Afternoon Attendance",
                                "description": f"Today's Afternoon (12:00) attendance for {b.name} is open and not yet submitted.",
                                "batch_id": str(b.id),
                                "batch_name": b.name,
                                "count": b.students_count,
                                "deadline_hint": f"Today ({today_local.isoformat()})",
                                "action_url": "/tutor/attendance",
                            }
                        )

            batch_readiness.append(
                {
                    "id": str(b.id),
                    "name": b.name,
                    "code": b.code,
                    "lifecycle_status": b.lifecycle_status,
                    "planned_start_date": b.planned_start_date.isoformat() if b.planned_start_date else None,
                    "actual_start_date": b.actual_start_date.isoformat() if b.actual_start_date else None,
                    "duration_days": b.duration_days,
                    "end_date": b.end_date.isoformat() if b.end_date else None,
                    "students_count": b.students_count,
                    "problem_requirements": reqs,
                }
            )

        if pending_coding > 0:
            action_needed.append(
                {
                    "id": "coding-pending",
                    "category": "CODING_REVIEW",
                    "priority": "HIGH",
                    "title": "Verify Pending Coding Submissions",
                    "description": f"{pending_coding} student coding submission(s) are awaiting tutor verification.",
                    "batch_id": None,
                    "batch_name": "Assigned Batches",
                    "count": pending_coding,
                    "deadline_hint": "Pending review",
                    "action_url": "/tutor/reviews",
                }
            )
        if changes_requested_coding > 0:
            action_needed.append(
                {
                    "id": "coding-changes",
                    "category": "CODING_FOLLOWUP",
                    "priority": "MEDIUM",
                    "title": "Follow Up on Requested Coding Changes",
                    "description": f"{changes_requested_coding} submission(s) marked Changes Requested await student resubmission.",
                    "batch_id": None,
                    "batch_name": "Assigned Batches",
                    "count": changes_requested_coding,
                    "deadline_hint": "Student follow-up",
                    "action_url": "/tutor/coding",
                }
            )
        if pending_projects > 0:
            action_needed.append(
                {
                    "id": "projects-pending",
                    "category": "PROJECT_REVIEW",
                    "priority": "MEDIUM",
                    "title": "Review Pending Project Submissions",
                    "description": f"{pending_projects} project submission(s) are awaiting evaluation.",
                    "batch_id": None,
                    "batch_name": "Assigned Batches",
                    "count": pending_projects,
                    "deadline_hint": "Pending review",
                    "action_url": "/tutor/projects",
                }
            )
        if pending_topics + pending_course_completions > 0:
            action_needed.append(
                {
                    "id": "courses-pending",
                    "category": "COURSE_APPROVAL",
                    "priority": "MEDIUM",
                    "title": "Approve Course Topic / Completion Requests",
                    "description": f"{pending_topics} topic(s) and {pending_course_completions} course completion request(s) await approval.",
                    "batch_id": None,
                    "batch_name": "Assigned Batches",
                    "count": pending_topics + pending_course_completions,
                    "deadline_hint": "Pending approval",
                    "action_url": "/tutor/dashboard",
                }
            )
        for assess in assessments_rows:
            if assess.res_cnt == 0:
                action_needed.append(
                    {
                        "id": f"assess-{assess.id}",
                        "category": "ASSESSMENT_MARKS",
                        "priority": "MEDIUM",
                        "title": f"Enter Marks: {assess.title}",
                        "description": f"Assessment '{assess.title}' for {assess.batch.name} has 0 recorded marks.",
                        "batch_id": str(assess.batch_id),
                        "batch_name": assess.batch.name,
                        "count": 1,
                        "deadline_hint": f"Date: {assess.assessment_date.isoformat()}",
                        "action_url": "/tutor/assessments",
                    }
                )

        priority_order = {"HIGH": 0, "MEDIUM": 1, "NORMAL": 2}
        action_needed.sort(key=lambda item: priority_order.get(item["priority"], 9))

        return Response(
            {
                "assigned_batches": [
                    {
                        "id": str(b.id),
                        "name": b.name,
                        "code": b.code,
                        "lifecycle_status": b.lifecycle_status,
                        "planned_start_date": b.planned_start_date.isoformat() if b.planned_start_date else None,
                        "actual_start_date": b.actual_start_date.isoformat() if b.actual_start_date else None,
                        "duration_days": b.duration_days,
                        "end_date": b.end_date.isoformat() if b.end_date else None,
                        "departments": [{"id": str(d.id), "name": d.name, "code": d.code} for d in b.departments.all()],
                        "department_name": ", ".join(d.name for d in b.departments.all()),
                        "college_name": b.college.name,
                        "students_count": b.students_count,
                    }
                    for b in all_assigned_batches
                ],
                "batch_readiness": batch_readiness,
                "action_needed": action_needed,
                "metrics": {
                    "assigned_batches_count": len(all_assigned_batches),
                    "total_students": total_students,
                    "pending_coding_reviews": pending_coding,
                    "pending_project_reviews": pending_projects,
                    "pending_course_approvals": pending_topics,
                    "pending_course_completions": pending_course_completions,
                    "pending_problem_imports": pending_problem_imports,
                    "assessments_count": assessments_count,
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
        from apps.coding.pool_services import calculate_batch_problem_requirements
        from apps.organisations.lifecycle import ensure_batch_current_lifecycle

        batch_ids = get_tutor_active_batch_ids(request.user)
        batches = (
            Batch.objects.filter(id__in=batch_ids)
            .select_related("college")
            .prefetch_related("departments", "tutor_assignments__tutor", "working_schedules")
            .annotate(students_count=Count("students", filter=Q(students__user__is_active=True), distinct=True))
            .order_by("name")
        )
        result = []
        for b in batches:
            b = ensure_batch_current_lifecycle(b)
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
                    "lifecycle_status": b.lifecycle_status,
                    "planned_start_date": b.planned_start_date.isoformat() if b.planned_start_date else None,
                    "actual_start_date": b.actual_start_date.isoformat() if b.actual_start_date else None,
                    "end_date": b.end_date.isoformat() if b.end_date else None,
                    "departments": [{"id": str(d.id), "name": d.name, "code": d.code} for d in b.departments.all()],
                    "department_name": ", ".join(d.name for d in b.departments.all()),
                    "college_name": b.college.name,
                    "students_count": b.students_count,
                    "co_tutors": co_tutors,
                    "problem_requirements": calculate_batch_problem_requirements(b),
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
    filterset_fields = ["batch", "department", "user__is_active"]
    search_fields = ["user__full_name", "registration_number", "user__email", "mobile_number"]
    ordering_fields = ["registration_number", "user__full_name"]

    def get_queryset(self):
        batch_ids = get_tutor_active_batch_ids(self.request.user)
        return (
            StudentProfile.objects.filter(batch_id__in=batch_ids)
            .select_related("user", "batch__college", "department")
            .prefetch_related(
                Prefetch(
                    "batch__course_assignments",
                    queryset=BatchCourseAssignment.objects.filter(is_active=True).select_related("course"),
                )
            )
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
                "mobile_number": s.mobile_number,
                "is_active": s.user.is_active,
                "onboarding_status": s.user.onboarding_status,
                "created_at": s.user.created_at,
                "batch_id": str(s.batch_id),
                "batch_name": s.batch.name,
                "batch_code": s.batch.code,
                "department_id": str(s.department_id),
                "department_name": s.department.name,
                "department_code": s.department.code,
                "college_name": s.batch.college.name,
                "assigned_courses": extract_assigned_courses_for_student(s),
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
            StudentProfile.objects.select_related("user", "batch__college", "department"),
            id=student_id,
            batch_id__in=batch_ids,
        )
        return Response(build_student_full_profile_payload(student))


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
        pending_completions = (
            StudentCourseCompletion.objects.filter(
                assignment__batch_id__in=batch_ids,
                status=StudentCourseCompletion.Status.PENDING_TUTOR_APPROVAL,
            )
            .select_related(
                "student__user",
                "assignment__batch",
                "assignment__course",
                "reviewed_by",
                "approved_by",
                "locked_by",
            )
            .prefetch_related("assignment__course__topics", "history__actor")
            .order_by("submitted_at")[:50]
        )
        now_utc = timezone.now()
        return Response(
            {
                "coding": CodingSubmissionSerializer(pending_coding, many=True, context={"now_utc": now_utc}).data,
                "topics": StudentTopicProgressSerializer(pending_topics, many=True).data,
                "course_completions": StudentCourseCompletionSerializer(pending_completions, many=True).data,
                "projects": ProjectAssignmentSerializer(pending_projects, many=True).data,
            }
        )
