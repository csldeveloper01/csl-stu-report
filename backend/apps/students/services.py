from django.db.models import Count, Q
from django.utils import timezone

from apps.coding.models import CodingSubmission
from apps.coding.serializers import CodingSubmissionSerializer
from apps.coding.services import get_batch_local_today, get_student_day_detail, get_student_lifetime_coding_stats
from apps.courses.models import BatchCourseAssignment
from apps.projects.models import ProjectAssignment
from apps.projects.serializers import ProjectAssignmentSerializer
from apps.students.models import StudentProfile


def extract_assigned_courses_for_student(student: StudentProfile) -> list[dict]:
    """Return active courses assigned to the student's batch without N+1 queries when prefetched."""
    prefetched = getattr(student.batch, "_prefetched_objects_cache", {})
    if "course_assignments" in prefetched:
        assignments = [a for a in student.batch.course_assignments.all() if a.is_active]
    else:
        assignments = list(
            BatchCourseAssignment.objects.filter(batch=student.batch, is_active=True).select_related("course")
        )
    return [
        {
            "assignment_id": str(a.id),
            "course_id": str(a.course_id),
            "title": a.course.title,
        }
        for a in assignments
    ]


def build_student_full_profile_payload(student: StudentProfile, *, now_utc=None) -> dict:
    """Assemble full Personal, Academic, Coding, Attendance, Assessment, Project, and Account details from real DB records."""
    from apps.assessments.models import AssessmentResult
    from apps.attendance.services import get_student_attendance_summary
    from apps.courses.views import build_student_courses_summary
    from apps.organisations.lifecycle import ensure_batch_current_lifecycle

    now_utc = now_utc or timezone.now()
    batch = ensure_batch_current_lifecycle(student.batch, now_utc=now_utc)
    today_local = get_batch_local_today(batch, now_utc)
    today_coding = get_student_day_detail(student, today_local, now_utc=now_utc)
    coding_stats = get_student_lifetime_coding_stats(student, now_utc=now_utc)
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
        .order_by("-assessment__assessment_date")
    ]

    platform_rows = (
        CodingSubmission.objects.filter(student=student)
        .values("platform")
        .annotate(
            total=Count("id"),
            verified=Count("id", filter=Q(status=CodingSubmission.Status.VERIFIED)),
            pending=Count("id", filter=Q(status=CodingSubmission.Status.PENDING_REVIEW)),
            rejected=Count("id", filter=Q(status=CodingSubmission.Status.CHANGES_REQUESTED)),
        )
    )
    platform_breakdown = {
        "LEETCODE": {"total": 0, "verified": 0, "pending": 0, "rejected": 0},
        "HACKERRANK": {"total": 0, "verified": 0, "pending": 0, "rejected": 0},
    }
    for row in platform_rows:
        key = row["platform"]
        if key in platform_breakdown:
            platform_breakdown[key] = {
                "total": row["total"],
                "verified": row["verified"],
                "pending": row["pending"],
                "rejected": row["rejected"],
            }

    recent_submissions = (
        CodingSubmission.objects.filter(student=student)
        .select_related("student__user", "batch", "verified_by", "reviewed_by", "locked_by")
        .prefetch_related("review_history__actor")
        .order_by("-date", "-submitted_at")[:30]
    )

    courses = build_student_courses_summary(student)

    projects_qs = (
        ProjectAssignment.objects.filter(student=student)
        .select_related("project", "student__user", "batch", "assigned_by")
        .prefetch_related("submissions__reviewed_by", "submissions__locked_by", "submissions__review_history__actor")
    )
    serialized_projects = ProjectAssignmentSerializer(projects_qs, many=True).data
    for proj in serialized_projects:
        proj["attempts"] = len(proj.get("submissions", []))

    return {
        "student": {
            "id": str(student.id),
            "user_id": str(student.user_id),
            "full_name": student.user.full_name,
            "email": student.user.email,
            "registration_number": student.registration_number,
            "original_registration_number": student.original_registration_number,
            "registration_number_updated": student.registration_number_changed_at is not None,
            "student_reg_no_updated": student.student_reg_no_updated,
            "registration_number_changed_at": student.registration_number_changed_at,
            "registration_number_changed_by": (
                str(student.registration_number_changed_by_id) if student.registration_number_changed_by_id else None
            ),
            "registration_number_changed_by_name": (
                student.registration_number_changed_by.full_name
                if student.registration_number_changed_by_id
                else None
            ),
            "mobile_number": student.mobile_number,
            "is_active": student.user.is_active,
            "onboarding_status": student.user.onboarding_status,
            "created_at": student.user.created_at,
            "batch_id": str(student.batch_id),
            "batch_name": student.batch.name,
            "batch_code": student.batch.code,
            "department_id": str(student.department_id),
            "department_name": student.department.name,
            "college_id": str(student.batch.college_id),
            "college_name": student.batch.college.name,
        },
        "batch_timeline": {
            "lifecycle_status": batch.lifecycle_status,
            "timeline_mode": batch.timeline_mode,
            "planned_start_date": batch.planned_start_date.isoformat() if batch.planned_start_date else None,
            "actual_start_date": batch.actual_start_date.isoformat() if batch.actual_start_date else None,
            "end_date": batch.end_date.isoformat() if batch.end_date else None,
            "remaining_days": max(0, (batch.end_date - today_local).days + 1)
            if batch.end_date and batch.lifecycle_status == "ACTIVE" and batch.end_date >= today_local
            else None,
        },
        "today_coding": today_coding,
        "coding_stats": coding_stats,
        "coding_platform_breakdown": platform_breakdown,
        "recent_coding_submissions": CodingSubmissionSerializer(
            recent_submissions, many=True, context={"now_utc": now_utc}
        ).data,
        "attendance": attendance_summary,
        "assessments": assessment_results,
        "courses": courses,
        "projects": serialized_projects,
    }
