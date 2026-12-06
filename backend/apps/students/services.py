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
    """Assemble full Personal, Academic, Coding, Project, and Account details from real DB records."""
    from apps.courses.views import build_student_courses_summary

    now_utc = now_utc or timezone.now()
    today_local = get_batch_local_today(student.batch, now_utc)
    today_coding = get_student_day_detail(student, today_local, now_utc=now_utc)
    coding_stats = get_student_lifetime_coding_stats(student, now_utc=now_utc)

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
            "mobile_number": student.mobile_number,
            "is_active": student.user.is_active,
            "onboarding_status": student.user.onboarding_status,
            "created_at": student.user.created_at,
            "batch_id": str(student.batch_id),
            "batch_name": student.batch.name,
            "batch_code": student.batch.code,
            "department_id": str(student.batch.department_id),
            "department_name": student.batch.department.name,
            "college_id": str(student.batch.department.college_id),
            "college_name": student.batch.department.college.name,
        },
        "today_coding": today_coding,
        "coding_stats": coding_stats,
        "coding_platform_breakdown": platform_breakdown,
        "recent_coding_submissions": CodingSubmissionSerializer(
            recent_submissions, many=True, context={"now_utc": now_utc}
        ).data,
        "courses": courses,
        "projects": serialized_projects,
    }
