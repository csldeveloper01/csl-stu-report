import csv
import io
from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Prefetch, Q
from django.db.models.functions import TruncDate
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, generics
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import IsCollegeAdminRole, IsSuperuserRole
from apps.audit.models import AuditLog
from apps.audit.serializers import AuditLogSerializer
from apps.coding.models import CodingSubmission
from apps.coding.services import get_batch_local_today, get_student_day_detail, get_student_lifetime_coding_stats
from apps.courses.models import BatchCourseAssignment, StudentTopicProgress
from apps.courses.views import build_student_courses_summary
from apps.imports.models import ImportJob
from apps.imports.serializers import ImportJobSerializer
from apps.organisations.models import Batch, College, CollegeAdminProfile, Department
from apps.projects.models import ProjectAssignment
from apps.students.models import StudentProfile
from apps.students.services import build_student_full_profile_payload, extract_assigned_courses_for_student


class SuperuserOverviewView(APIView):
    """Real organisational, batch lifecycle, attendance, assessment & account metrics for Superuser Dashboard."""

    permission_classes = [IsSuperuserRole]

    def get(self, request):
        from apps.assessments.models import Assessment
        from apps.attendance.models import AttendanceSession, StudentAttendance
        from apps.coding.models import BatchProblem
        from apps.coding.pool_services import compute_working_dates
        from apps.organisations.lifecycle import complete_expired_batches, get_batch_today

        now_utc = timezone.now()
        complete_expired_batches(now_utc=now_utc)

        all_batches = list(Batch.objects.select_related("college").prefetch_related("departments").all())
        inactive_batches = [b for b in all_batches if b.lifecycle_status in (Batch.LifecycleStatus.DRAFT, Batch.LifecycleStatus.INACTIVE)]
        active_batches = [b for b in all_batches if b.lifecycle_status == Batch.LifecycleStatus.ACTIVE]
        completed_batches = [b for b in all_batches if b.lifecycle_status == Batch.LifecycleStatus.COMPLETED]

        inactive_ids = [b.id for b in inactive_batches if b.planned_start_date and b.end_date]
        pool_counts = {}
        if inactive_ids:
            for row in (
                BatchProblem.objects.filter(batch_id__in=inactive_ids, is_validated=True)
                .values("batch_id", "platform")
                .annotate(c=Count("id"))
            ):
                pool_counts[(str(row["batch_id"]), row["platform"])] = row["c"]

        awaiting_problems = 0
        ready_for_activation = 0
        lc_per_day = settings.CODING_DAILY_LEETCODE_TARGET
        hr_per_day = settings.CODING_DAILY_HACKERRANK_TARGET
        for b in inactive_batches:
            if b.planned_start_date and b.end_date:
                wd = len(compute_working_dates(b))
                imp_lc = pool_counts.get((str(b.id), CodingSubmission.Platform.LEETCODE), 0)
                imp_hr = pool_counts.get((str(b.id), CodingSubmission.Platform.HACKERRANK), 0)
                if wd > 0 and imp_lc >= wd * lc_per_day and imp_hr >= wd * hr_per_day:
                    ready_for_activation += 1
                else:
                    awaiting_problems += 1

        nearing_completion = sum(
            1
            for b in active_batches
            if b.end_date and 0 <= (b.end_date - get_batch_today(b, now_utc)).days <= 7
        )

        att_agg = StudentAttendance.objects.aggregate(
            total=Count("id"),
            present=Count("id", filter=Q(is_present=True)),
        )
        total_att_records = att_agg["total"] or 0
        present_att_records = att_agg["present"] or 0
        overall_att_pct = round((present_att_records / total_att_records) * 100, 1) if total_att_records > 0 else 0.0

        college_agg = College.objects.aggregate(
            total=Count("id"),
            active=Count("id", filter=Q(is_active=True)),
        )
        student_agg = StudentProfile.objects.aggregate(
            total=Count("id"),
            active=Count("id", filter=Q(user__is_active=True)),
        )
        tutor_agg = User.objects.filter(role=User.Role.TUTOR).aggregate(
            total=Count("id"),
            active=Count("id", filter=Q(is_active=True)),
        )

        recent_imports = ImportJob.objects.select_related("uploaded_by", "college", "department", "batch").order_by("-created_at")[:5]
        recent_audit = AuditLog.objects.order_by("-created_at")[:8]
        return Response(
            {
                "metrics": {
                    "colleges_total": college_agg["total"] or 0,
                    "colleges_active": college_agg["active"] or 0,
                    "departments_total": Department.objects.count(),
                    "batches_total": len(all_batches),
                    "batches_active": len(active_batches),
                    "batches_inactive": len(inactive_batches),
                    "batches_completed": len(completed_batches),
                    "batches_awaiting_problems": awaiting_problems,
                    "batches_ready_for_activation": ready_for_activation,
                    "batches_nearing_completion": nearing_completion,
                    "students_total": student_agg["total"] or 0,
                    "students_active": student_agg["active"] or 0,
                    "tutors_total": tutor_agg["total"] or 0,
                    "tutors_active": tutor_agg["active"] or 0,
                    "college_admins_total": CollegeAdminProfile.objects.count(),
                    "attendance_sessions_total": AttendanceSession.objects.count(),
                    "overall_attendance_percentage": overall_att_pct,
                    "assessments_total": Assessment.objects.count(),
                },
                "recent_imports": ImportJobSerializer(recent_imports, many=True).data,
                "recent_audit_logs": AuditLogSerializer(recent_audit, many=True).data,
            }
        )


def _get_admin_college(request) -> College:
    return request.user.college_admin_profile.college


def _coding_stats_for_qs(qs, now_utc):
    decay_cutoff = now_utc - timedelta(days=settings.CODING_DECAY_DAYS)
    agg = qs.aggregate(
        total=Count("id"),
        verified=Count("id", filter=Q(status=CodingSubmission.Status.VERIFIED)),
        active_verified=Count("id", filter=Q(status=CodingSubmission.Status.VERIFIED, verified_at__gt=decay_cutoff)),
        decayed=Count("id", filter=Q(status=CodingSubmission.Status.VERIFIED, verified_at__lte=decay_cutoff)),
        pending=Count("id", filter=Q(status=CodingSubmission.Status.PENDING_REVIEW)),
        changes_requested=Count("id", filter=Q(status=CodingSubmission.Status.CHANGES_REQUESTED)),
    )
    total = agg["total"] or 0
    verified = agg["verified"] or 0
    return {
        **agg,
        "verification_rate": round((verified / total) * 100, 1) if total > 0 else 0.0,
    }


def _course_completion_for_college(college: College, department_id=None, batch_id=None) -> dict:
    assignments = BatchCourseAssignment.objects.filter(
        batch__college=college, is_active=True
    ).select_related("batch", "course")
    if department_id:
        assignments = assignments.filter(batch__departments__id=department_id).distinct()
    if batch_id:
        assignments = assignments.filter(batch_id=batch_id)

    assignments = assignments.annotate(
        topic_count=Count("course__topics", distinct=True),
        batch_student_count=Count("batch__students", filter=Q(batch__students__user__is_active=True), distinct=True),
        approved_topic_count=Count(
            "student_progress",
            filter=Q(student_progress__status=StudentTopicProgress.Status.COMPLETED),
            distinct=True,
        ),
        pending_topic_count=Count(
            "student_progress",
            filter=Q(student_progress__status=StudentTopicProgress.Status.PENDING_APPROVAL),
            distinct=True,
        ),
    )

    expected_completions = 0
    approved = 0
    pending = 0
    for a in assignments:
        expected_completions += (a.topic_count or 0) * (a.batch_student_count or 0)
        approved += a.approved_topic_count or 0
        pending += a.pending_topic_count or 0

    return {
        "assigned_course_batches": assignments.count(),
        "expected_topic_completions": expected_completions,
        "approved_topics": approved,
        "pending_approvals": pending,
        "completion_rate": round((approved / expected_completions) * 100, 1) if expected_completions > 0 else 0.0,
    }


class CollegeAdminOverviewView(APIView):
    permission_classes = [IsCollegeAdminRole]

    def get(self, request):
        college = _get_admin_college(request)
        now_utc = timezone.now()

        total_departments = Department.objects.filter(college=college).count()
        total_batches = Batch.objects.filter(college=college).count()
        students_qs = StudentProfile.objects.filter(batch__college=college)
        total_students = students_qs.count()
        active_students = students_qs.filter(user__is_active=True).count()

        coding_qs = CodingSubmission.objects.filter(batch__college=college)
        coding_progress = _coding_stats_for_qs(coding_qs, now_utc)
        course_progress = _course_completion_for_college(college)

        proj_qs = ProjectAssignment.objects.filter(batch__college=college)
        proj_agg = proj_qs.aggregate(
            total=Count("id"),
            approved=Count("id", filter=Q(status=ProjectAssignment.Status.APPROVED)),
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
            changes_requested=Count("id", filter=Q(status=ProjectAssignment.Status.CHANGES_REQUESTED)),
        )
        proj_total = proj_agg["total"] or 0
        proj_agg["approval_rate"] = round(((proj_agg["approved"] or 0) / proj_total) * 100, 1) if proj_total > 0 else 0.0

        attention = []
        att_students = (
            students_qs.filter(user__is_active=True)
            .select_related("user", "batch", "department")
            .annotate(
                coding_changes=Count("coding_submissions", filter=Q(coding_submissions__status=CodingSubmission.Status.CHANGES_REQUESTED), distinct=True),
                project_changes=Count("project_assignments", filter=Q(project_assignments__status=ProjectAssignment.Status.CHANGES_REQUESTED), distinct=True),
                verified_coding=Count("coding_submissions", filter=Q(coding_submissions__status=CodingSubmission.Status.VERIFIED), distinct=True),
            )
            .order_by("-coding_changes", "-project_changes", "verified_coding")[:10]
        )
        for s in att_students:
            reasons = []
            if s.coding_changes:
                reasons.append(f"{s.coding_changes} coding changes requested")
            if s.project_changes:
                reasons.append(f"{s.project_changes} project changes requested")
            if s.verified_coding == 0:
                reasons.append("0 verified coding submissions")
            if reasons:
                attention.append(
                    {
                        "student_id": str(s.id),
                        "full_name": s.user.full_name,
                        "registration_number": s.registration_number,
                        "department_name": s.department.name,
                        "batch_name": s.batch.name,
                        "reasons": reasons,
                    }
                )

        from apps.assessments.models import Assessment, AssessmentResult
        from apps.attendance.models import AttendanceSession, StudentAttendance

        att_qs = StudentAttendance.objects.filter(session__batch__college=college)
        att_total = att_qs.count()
        att_present = att_qs.filter(is_present=True).count()
        att_sessions = AttendanceSession.objects.filter(batch__college=college).count()

        assess_qs = Assessment.objects.filter(batch__college=college)
        assess_results = list(
            AssessmentResult.objects.filter(assessment__batch__college=college).select_related("assessment")
        )
        avg_assess_pct = (
            round(
                sum(
                    (float(r.marks_obtained) / float(r.assessment.maximum_marks)) * 100
                    for r in assess_results
                    if r.assessment.maximum_marks > 0
                )
                / len(assess_results),
                1,
            )
            if assess_results
            else 0.0
        )

        batches_qs = Batch.objects.filter(college=college)

        return Response(
            {
                "college": {"id": str(college.id), "name": college.name, "code": college.code},
                "metrics": {
                    "total_students": total_students,
                    "active_students": active_students,
                    "total_departments": total_departments,
                    "total_batches": total_batches,
                    "active_batches": batches_qs.filter(lifecycle_status=Batch.LifecycleStatus.ACTIVE).count(),
                    "inactive_batches": batches_qs.filter(lifecycle_status__in=[Batch.LifecycleStatus.DRAFT, Batch.LifecycleStatus.INACTIVE]).count(),
                    "completed_batches": batches_qs.filter(lifecycle_status=Batch.LifecycleStatus.COMPLETED).count(),
                },
                "attendance_progress": {
                    "total_sessions": att_sessions,
                    "total_records": att_total,
                    "present_records": att_present,
                    "attendance_percentage": round((att_present / att_total) * 100, 1) if att_total > 0 else 0.0,
                },
                "assessment_progress": {
                    "total_assessments": assess_qs.count(),
                    "total_results": len(assess_results),
                    "average_percentage": avg_assess_pct,
                },
                "coding_progress": coding_progress,
                "course_progress": course_progress,
                "project_progress": proj_agg,
                "students_requiring_attention": attention,
            }
        )


class CollegeAdminDepartmentListView(APIView):
    permission_classes = [IsCollegeAdminRole]

    def get(self, request):
        college = _get_admin_college(request)
        departments = (
            Department.objects.filter(college=college)
            .annotate(
                batches_count=Count("batches", distinct=True),
                students_count=Count("students", distinct=True),
                active_students_count=Count("students", filter=Q(students__user__is_active=True), distinct=True),
                verified_coding=Count(
                    "students__coding_submissions",
                    filter=Q(students__coding_submissions__status=CodingSubmission.Status.VERIFIED),
                    distinct=True,
                ),
                pending_coding=Count(
                    "students__coding_submissions",
                    filter=Q(students__coding_submissions__status=CodingSubmission.Status.PENDING_REVIEW),
                    distinct=True,
                ),
                approved_projects=Count(
                    "students__project_assignments",
                    filter=Q(students__project_assignments__status=ProjectAssignment.Status.APPROVED),
                    distinct=True,
                ),
            )
            .order_by("name")
        )
        return Response(
            [
                {
                    "id": str(d.id),
                    "name": d.name,
                    "code": d.code,
                    "is_active": d.is_active,
                    "batches_count": d.batches_count,
                    "students_count": d.students_count,
                    "active_students_count": d.active_students_count,
                    "verified_coding": d.verified_coding,
                    "pending_coding": d.pending_coding,
                    "approved_projects": d.approved_projects,
                }
                for d in departments
            ]
        )


class CollegeAdminBatchListView(generics.ListAPIView):
    permission_classes = [IsCollegeAdminRole]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["departments", "is_active"]
    search_fields = ["name", "code", "departments__name"]
    ordering_fields = ["name", "created_at"]

    def get_queryset(self):
        college = _get_admin_college(self.request)
        qs = (
            Batch.objects.filter(college=college)
            .prefetch_related("departments")
            .annotate(
                students_count=Count("students", distinct=True),
                verified_coding=Count("coding_submissions", filter=Q(coding_submissions__status=CodingSubmission.Status.VERIFIED), distinct=True),
                pending_coding=Count("coding_submissions", filter=Q(coding_submissions__status=CodingSubmission.Status.PENDING_REVIEW), distinct=True),
                approved_projects=Count("project_assignments", filter=Q(project_assignments__status=ProjectAssignment.Status.APPROVED), distinct=True),
                total_projects=Count("project_assignments", distinct=True),
            )
            .distinct()
            .order_by("name")
        )
        dept_param = self.request.query_params.get("department")
        if dept_param:
            qs = qs.filter(departments__id=dept_param)
        return qs

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        items = page if page is not None else queryset
        data = [
            {
                "id": str(b.id),
                "name": b.name,
                "code": b.code,
                "is_active": b.is_active,
                "departments": [{"id": str(d.id), "name": d.name, "code": d.code} for d in b.departments.all()],
                "department_name": ", ".join(d.name for d in b.departments.all()),
                "students_count": b.students_count,
                "verified_coding": b.verified_coding,
                "pending_coding": b.pending_coding,
                "approved_projects": b.approved_projects,
                "total_projects": b.total_projects,
            }
            for b in items
        ]
        if page is not None:
            return self.get_paginated_response(data)
        return Response(data)


class CollegeAdminStudentListView(generics.ListAPIView):
    permission_classes = [IsCollegeAdminRole]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["batch", "department", "user__is_active"]
    search_fields = ["user__full_name", "registration_number", "user__email", "mobile_number", "batch__name"]
    ordering_fields = ["registration_number", "user__full_name"]

    def get_queryset(self):
        college = _get_admin_college(self.request)
        qs = (
            StudentProfile.objects.filter(batch__college=college)
            .select_related("user", "batch", "department")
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
        dept_legacy = self.request.query_params.get("batch__department")
        if dept_legacy:
            qs = qs.filter(department_id=dept_legacy)
        return qs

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


class CollegeAdminStudentDetailView(APIView):
    permission_classes = [IsCollegeAdminRole]

    def get(self, request, student_id):
        college = _get_admin_college(request)
        student = get_object_or_404(
            StudentProfile.objects.select_related("user", "batch__college", "department"),
            id=student_id,
            batch__college=college,
        )
        return Response(build_student_full_profile_payload(student))


class CollegeAdminCodingAnalyticsView(APIView):
    permission_classes = [IsCollegeAdminRole]

    def get(self, request):
        college = _get_admin_college(request)
        now_utc = timezone.now()
        qs = CodingSubmission.objects.filter(batch__college=college)

        dept_id = request.query_params.get("department")
        batch_id = request.query_params.get("batch")
        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")
        if dept_id:
            qs = qs.filter(student__department_id=dept_id)
        if batch_id:
            qs = qs.filter(batch_id=batch_id)
        if date_from:
            qs = qs.filter(date__gte=date_from)
        if date_to:
            qs = qs.filter(date__lte=date_to)

        summary = _coding_stats_for_qs(qs, now_utc)
        platform_breakdown = list(
            qs.values("platform").annotate(
                total=Count("id"),
                verified=Count("id", filter=Q(status=CodingSubmission.Status.VERIFIED)),
                pending=Count("id", filter=Q(status=CodingSubmission.Status.PENDING_REVIEW)),
                changes_requested=Count("id", filter=Q(status=CodingSubmission.Status.CHANGES_REQUESTED)),
            )
        )
        daily_trend = list(
            qs.values("date")
            .annotate(
                submitted=Count("id"),
                verified=Count("id", filter=Q(status=CodingSubmission.Status.VERIFIED)),
                pending=Count("id", filter=Q(status=CodingSubmission.Status.PENDING_REVIEW)),
            )
            .order_by("date")[:60]
        )
        by_department = list(
            Department.objects.filter(college=college)
            .annotate(
                total=Count("students__coding_submissions", distinct=True),
                verified=Count(
                    "students__coding_submissions",
                    filter=Q(students__coding_submissions__status=CodingSubmission.Status.VERIFIED),
                    distinct=True,
                ),
            )
            .values("id", "name", "code", "total", "verified")
            .order_by("name")
        )
        by_batch_qs = (
            Batch.objects.filter(college=college)
            .prefetch_related("departments")
            .annotate(
                total=Count("coding_submissions", distinct=True),
                verified=Count("coding_submissions", filter=Q(coding_submissions__status=CodingSubmission.Status.VERIFIED), distinct=True),
            )
            .order_by("name")
        )
        by_batch = [
            {
                "id": str(b.id),
                "name": b.name,
                "code": b.code,
                "department__name": ", ".join(d.name for d in b.departments.all()),
                "total": b.total,
                "verified": b.verified,
            }
            for b in by_batch_qs
        ]
        return Response(
            {
                "summary": summary,
                "platform_breakdown": platform_breakdown,
                "daily_trend": daily_trend,
                "department_comparison": by_department,
                "batch_comparison": by_batch,
            }
        )


class CollegeAdminCourseAnalyticsView(APIView):
    permission_classes = [IsCollegeAdminRole]

    def get(self, request):
        college = _get_admin_college(request)
        dept_id = request.query_params.get("department")
        batch_id = request.query_params.get("batch")
        summary = _course_completion_for_college(college, department_id=dept_id, batch_id=batch_id)

        assignments = BatchCourseAssignment.objects.filter(
            batch__college=college, is_active=True
        ).select_related("course", "batch").prefetch_related("batch__departments")
        if dept_id:
            assignments = assignments.filter(batch__departments__id=dept_id).distinct()
        if batch_id:
            assignments = assignments.filter(batch_id=batch_id)

        assignments = assignments.annotate(
            total_topics=Count("course__topics", distinct=True),
            students_count=Count("batch__students", filter=Q(batch__students__user__is_active=True), distinct=True),
            approved_topics=Count("student_progress", filter=Q(student_progress__status=StudentTopicProgress.Status.COMPLETED), distinct=True),
            pending_approvals=Count("student_progress", filter=Q(student_progress__status=StudentTopicProgress.Status.PENDING_APPROVAL), distinct=True),
            changes_requested=Count("student_progress", filter=Q(student_progress__status=StudentTopicProgress.Status.CHANGES_REQUESTED), distinct=True),
        )

        rows = []
        for a in assignments:
            expected = (a.total_topics or 0) * (a.students_count or 0)
            pct = round(((a.approved_topics or 0) / expected) * 100, 1) if expected > 0 else 0.0
            rows.append(
                {
                    "assignment_id": str(a.id),
                    "course_title": a.course.title,
                    "batch_name": a.batch.name,
                    "batch_code": a.batch.code,
                    "department_name": ", ".join(d.name for d in a.batch.departments.all()),
                    "total_topics": a.total_topics,
                    "students_count": a.students_count,
                    "approved_topics": a.approved_topics,
                    "pending_approvals": a.pending_approvals,
                    "changes_requested": a.changes_requested,
                    "completion_rate": pct,
                }
            )
        return Response({"summary": summary, "assignments": rows})


class CollegeAdminProjectAnalyticsView(APIView):
    permission_classes = [IsCollegeAdminRole]

    def get(self, request):
        college = _get_admin_college(request)
        dept_id = request.query_params.get("department")
        batch_id = request.query_params.get("batch")
        qs = ProjectAssignment.objects.filter(batch__college=college)
        if dept_id:
            qs = qs.filter(student__department_id=dept_id)
        if batch_id:
            qs = qs.filter(batch_id=batch_id)

        summary = qs.aggregate(
            total=Count("id"),
            assigned=Count("id", filter=Q(status=ProjectAssignment.Status.ASSIGNED)),
            submitted=Count("id", filter=Q(status=ProjectAssignment.Status.SUBMITTED)),
            under_review=Count("id", filter=Q(status=ProjectAssignment.Status.UNDER_REVIEW)),
            resubmitted=Count("id", filter=Q(status=ProjectAssignment.Status.RESUBMITTED)),
            changes_requested=Count("id", filter=Q(status=ProjectAssignment.Status.CHANGES_REQUESTED)),
            approved=Count("id", filter=Q(status=ProjectAssignment.Status.APPROVED)),
        )
        total = summary["total"] or 0
        summary["approval_rate"] = round(((summary["approved"] or 0) / total) * 100, 1) if total > 0 else 0.0

        by_batch_qs = (
            Batch.objects.filter(college=college)
            .prefetch_related("departments")
            .annotate(
                total=Count("project_assignments"),
                approved=Count("project_assignments", filter=Q(project_assignments__status=ProjectAssignment.Status.APPROVED)),
                pending=Count(
                    "project_assignments",
                    filter=Q(
                        project_assignments__status__in=[
                            ProjectAssignment.Status.SUBMITTED,
                            ProjectAssignment.Status.UNDER_REVIEW,
                            ProjectAssignment.Status.RESUBMITTED,
                        ]
                    ),
                ),
            )
            .order_by("name")
        )
        by_batch = [
            {
                "id": str(b.id),
                "name": b.name,
                "code": b.code,
                "department__name": ", ".join(d.name for d in b.departments.all()),
                "total": b.total,
                "approved": b.approved,
                "pending": b.pending,
            }
            for b in by_batch_qs
        ]
        return Response({"summary": summary, "batch_comparison": by_batch})


class CollegeAdminReportsView(APIView):
    permission_classes = [IsCollegeAdminRole]

    def get(self, request):
        college = _get_admin_college(request)
        dept_id = request.query_params.get("department")
        batch_id = request.query_params.get("batch")
        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")
        search = request.query_params.get("search", "").strip()

        students = StudentProfile.objects.filter(batch__college=college).select_related(
            "user", "batch", "department"
        )
        if dept_id:
            students = students.filter(department_id=dept_id)
        if batch_id:
            students = students.filter(batch_id=batch_id)
        if search:
            students = students.filter(
                Q(user__full_name__icontains=search) | Q(registration_number__icontains=search)
            )

        coding_filter = Q()
        if date_from:
            coding_filter &= Q(coding_submissions__date__gte=date_from)
        if date_to:
            coding_filter &= Q(coding_submissions__date__lte=date_to)

        students = students.annotate(
            coding_submitted=Count("coding_submissions", filter=coding_filter, distinct=True),
            coding_verified=Count(
                "coding_submissions",
                filter=coding_filter & Q(coding_submissions__status=CodingSubmission.Status.VERIFIED),
                distinct=True,
            ),
            coding_pending=Count(
                "coding_submissions",
                filter=coding_filter & Q(coding_submissions__status=CodingSubmission.Status.PENDING_REVIEW),
                distinct=True,
            ),
            topics_approved=Count(
                "topic_progress",
                filter=Q(topic_progress__status=StudentTopicProgress.Status.COMPLETED),
                distinct=True,
            ),
            projects_total=Count("project_assignments", distinct=True),
            projects_approved=Count(
                "project_assignments",
                filter=Q(project_assignments__status=ProjectAssignment.Status.APPROVED),
                distinct=True,
            ),
        ).order_by("department__name", "batch__name", "registration_number")

        rows = [
            {
                "student_id": str(s.id),
                "registration_number": s.registration_number,
                "full_name": s.user.full_name,
                "email": s.user.email,
                "is_active": s.user.is_active,
                "department_name": s.department.name,
                "batch_name": s.batch.name,
                "batch_code": s.batch.code,
                "coding_submitted": s.coding_submitted,
                "coding_verified": s.coding_verified,
                "coding_pending": s.coding_pending,
                "topics_approved": s.topics_approved,
                "projects_total": s.projects_total,
                "projects_approved": s.projects_approved,
            }
            for s in students
        ]

        if request.query_params.get("export") == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(
                [
                    "Registration Number",
                    "Full Name",
                    "Email",
                    "Status",
                    "Department",
                    "Batch",
                    "Batch Code",
                    "Coding Submitted",
                    "Coding Verified",
                    "Coding Pending",
                    "Approved Course Topics",
                    "Projects Assigned",
                    "Projects Approved",
                ]
            )
            for r in rows:
                writer.writerow(
                    [
                        r["registration_number"],
                        r["full_name"],
                        r["email"],
                        "Active" if r["is_active"] else "Inactive",
                        r["department_name"],
                        r["batch_name"],
                        r["batch_code"],
                        r["coding_submitted"],
                        r["coding_verified"],
                        r["coding_pending"],
                        r["topics_approved"],
                        r["projects_total"],
                        r["projects_approved"],
                    ]
                )
            resp = HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")
            resp["Content-Disposition"] = f'attachment; filename="csl_college_report_{college.code}.csv"'
            return resp

        return Response({"college": {"name": college.name, "code": college.code}, "count": len(rows), "results": rows})
