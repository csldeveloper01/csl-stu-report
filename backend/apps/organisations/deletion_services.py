from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.accounts.models import InvitationOutbox, Notification, PasswordSetupToken, User
from apps.assessments.models import Assessment, AssessmentResult, AssessmentResultHistory
from apps.attendance.models import AttendanceSession, StudentAttendance
from apps.audit.models import AuditLog
from apps.audit.services import log_audit
from apps.coding.models import (
    BatchHolidayOverride,
    BatchProblem,
    BatchWorkingSchedule,
    CodingReviewHistory,
    CodingSubmission,
    CodingTargetPolicy,
    DailyCodingProgress,
    ProblemPoolImportJob,
    StudentProblemAssignment,
)
from apps.courses.models import (
    BatchCourseAssignment,
    BatchTopicCompletion,
    BatchTopicCompletionHistory,
    Course,
    CourseCompletionHistory,
    StudentCourseCompletion,
    StudentTopicProgress,
    TopicReviewHistory,
)
from apps.imports.models import ImportJob, ImportRow
from apps.organisations.models import (
    Batch,
    BatchDepartment,
    College,
    CollegeAdminProfile,
    Department,
    TutorBatchAssignment,
)
from apps.projects.models import (
    Project,
    ProjectAssignment,
    ProjectBatchAssignment,
    ProjectReviewHistory,
    ProjectSubmission,
)
from apps.students.models import StudentProfile


def _cleanup_deleted_users(user_ids: list, *, allowed_roles: tuple[str, ...]) -> int:
    """Delete token/outbox/notification rows, null audit actor_id, and delete users of allowed roles."""
    if not user_ids:
        return 0
    target_user_ids = list(
        User.objects.filter(id__in=user_ids, role__in=allowed_roles).values_list("id", flat=True)
    )
    if not target_user_ids:
        return 0

    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

    BlacklistedToken.objects.filter(token__user_id__in=target_user_ids).delete()
    OutstandingToken.objects.filter(user_id__in=target_user_ids).delete()
    InvitationOutbox.objects.filter(user_id__in=target_user_ids).delete()
    PasswordSetupToken.objects.filter(user_id__in=target_user_ids).delete()
    Notification.objects.filter(recipient_id__in=target_user_ids).delete()
    # Preserve audit log rows for security retention; detach actor FK
    AuditLog.objects.filter(actor_id__in=target_user_ids).update(actor=None)
    deleted_count, _ = User.objects.filter(id__in=target_user_ids, role__in=allowed_roles).delete()
    return deleted_count


def _delete_students_qs(student_ids: list) -> dict:
    """Delete students and all exclusively student-owned academic records (must run inside transaction)."""
    if not student_ids:
        return {"students": 0, "coding_submissions": 0, "attendance_records": 0, "assessment_results": 0}

    user_ids = list(StudentProfile.objects.filter(id__in=student_ids).values_list("user_id", flat=True))

    AssessmentResultHistory.objects.filter(student_id__in=student_ids).delete()
    assess_res_cnt, _ = AssessmentResult.objects.filter(student_id__in=student_ids).delete()
    att_cnt, _ = StudentAttendance.objects.filter(student_id__in=student_ids).delete()

    CodingReviewHistory.objects.filter(submission__student_id__in=student_ids).delete()
    coding_cnt, _ = CodingSubmission.objects.filter(student_id__in=student_ids).delete()
    DailyCodingProgress.objects.filter(student_id__in=student_ids).delete()
    StudentProblemAssignment.objects.filter(student_id__in=student_ids).delete()

    TopicReviewHistory.objects.filter(progress__student_id__in=student_ids).delete()
    StudentTopicProgress.objects.filter(student_id__in=student_ids).delete()
    CourseCompletionHistory.objects.filter(completion__student_id__in=student_ids).delete()
    StudentCourseCompletion.objects.filter(student_id__in=student_ids).delete()

    ProjectReviewHistory.objects.filter(submission__assignment__student_id__in=student_ids).delete()
    ProjectSubmission.objects.filter(assignment__student_id__in=student_ids).delete()
    ProjectAssignment.objects.filter(student_id__in=student_ids).delete()

    ImportRow.objects.filter(created_student_id__in=student_ids).update(created_student=None)
    stu_cnt, _ = StudentProfile.objects.filter(id__in=student_ids).delete()
    _cleanup_deleted_users(user_ids, allowed_roles=(User.Role.STUDENT,))
    return {
        "students": stu_cnt,
        "coding_submissions": coding_cnt,
        "attendance_records": att_cnt,
        "assessment_results": assess_res_cnt,
    }


def _delete_batches_qs(batch_ids: list) -> dict:
    """Delete batches and all batch-scoped + student-scoped academic records (must run inside transaction)."""
    if not batch_ids:
        return {
            "batches": 0,
            "students": 0,
            "coding_submissions": 0,
            "attendance_sessions": 0,
            "assessments": 0,
            "course_assignments": 0,
            "project_assignments": 0,
        }

    student_ids = list(StudentProfile.objects.filter(batch_id__in=batch_ids).values_list("id", flat=True))
    stu_summary = _delete_students_qs(student_ids)

    AssessmentResultHistory.objects.filter(assessment__batch_id__in=batch_ids).delete()
    AssessmentResult.objects.filter(assessment__batch_id__in=batch_ids).delete()
    assess_cnt, _ = Assessment.objects.filter(batch_id__in=batch_ids).delete()

    StudentAttendance.objects.filter(session__batch_id__in=batch_ids).delete()
    att_sess_cnt, _ = AttendanceSession.objects.filter(batch_id__in=batch_ids).delete()

    CodingReviewHistory.objects.filter(submission__batch_id__in=batch_ids).delete()
    coding_extra_cnt, _ = CodingSubmission.objects.filter(batch_id__in=batch_ids).delete()
    DailyCodingProgress.objects.filter(batch_id__in=batch_ids).delete()
    StudentProblemAssignment.objects.filter(batch_id__in=batch_ids).delete()
    BatchProblem.objects.filter(batch_id__in=batch_ids).delete()
    ProblemPoolImportJob.objects.filter(batch_id__in=batch_ids).delete()
    BatchHolidayOverride.objects.filter(batch_id__in=batch_ids).delete()
    BatchWorkingSchedule.objects.filter(batch_id__in=batch_ids).delete()

    TopicReviewHistory.objects.filter(progress__assignment__batch_id__in=batch_ids).delete()
    StudentTopicProgress.objects.filter(assignment__batch_id__in=batch_ids).delete()
    CourseCompletionHistory.objects.filter(completion__assignment__batch_id__in=batch_ids).delete()
    StudentCourseCompletion.objects.filter(assignment__batch_id__in=batch_ids).delete()
    BatchTopicCompletionHistory.objects.filter(batch_topic__batch_id__in=batch_ids).delete()
    BatchTopicCompletion.objects.filter(batch_id__in=batch_ids).delete()
    course_assign_cnt, _ = BatchCourseAssignment.objects.filter(batch_id__in=batch_ids).delete()

    ProjectReviewHistory.objects.filter(submission__assignment__batch_id__in=batch_ids).delete()
    ProjectSubmission.objects.filter(assignment__batch_id__in=batch_ids).delete()
    proj_assign_cnt, _ = ProjectAssignment.objects.filter(batch_id__in=batch_ids).delete()
    ProjectBatchAssignment.objects.filter(batch_id__in=batch_ids).delete()

    ImportRow.objects.filter(job__batch_id__in=batch_ids).delete()
    ImportJob.objects.filter(batch_id__in=batch_ids).delete()

    Notification.objects.filter(batch_id__in=batch_ids).delete()
    TutorBatchAssignment.objects.filter(batch_id__in=batch_ids).delete()

    _, batch_deleted_map = Batch.objects.filter(id__in=batch_ids).delete()
    batch_cnt = batch_deleted_map.get("organisations.Batch", 0)
    return {
        "batches": batch_cnt,
        "students": stu_summary["students"],
        "coding_submissions": stu_summary["coding_submissions"] + coding_extra_cnt,
        "attendance_sessions": att_sess_cnt,
        "assessments": assess_cnt,
        "course_assignments": course_assign_cnt,
        "project_assignments": proj_assign_cnt,
    }


def preview_student_deletion(student_ids: list) -> dict:
    students = list(StudentProfile.objects.filter(id__in=student_ids).select_related("user"))
    found_ids = [s.id for s in students]
    return {
        "entity_type": "STUDENT",
        "selected_count": len(found_ids),
        "entities": [{"id": str(s.id), "name": f"{s.user.full_name} ({s.registration_number})"} for s in students[:20]],
        "dependencies": {
            "students": len(found_ids),
            "coding_submissions": CodingSubmission.objects.filter(student_id__in=found_ids).count(),
            "problem_assignments": StudentProblemAssignment.objects.filter(student_id__in=found_ids).count(),
            "attendance_records": StudentAttendance.objects.filter(student_id__in=found_ids).count(),
            "assessment_results": AssessmentResult.objects.filter(student_id__in=found_ids).count(),
            "course_topic_progress": StudentTopicProgress.objects.filter(student_id__in=found_ids).count(),
            "project_assignments": ProjectAssignment.objects.filter(student_id__in=found_ids).count(),
        },
    }


def preview_batch_deletion(batch_ids: list) -> dict:
    batches = list(Batch.objects.filter(id__in=batch_ids))
    found_ids = [b.id for b in batches]
    student_ids = list(StudentProfile.objects.filter(batch_id__in=found_ids).values_list("id", flat=True))
    return {
        "entity_type": "BATCH",
        "selected_count": len(found_ids),
        "entities": [{"id": str(b.id), "name": f"{b.name} ({b.code})"} for b in batches[:20]],
        "dependencies": {
            "batches": len(found_ids),
            "students": len(student_ids),
            "tutor_assignments": TutorBatchAssignment.objects.filter(batch_id__in=found_ids).count(),
            "problem_pool_items": BatchProblem.objects.filter(batch_id__in=found_ids).count(),
            "coding_submissions": CodingSubmission.objects.filter(batch_id__in=found_ids).count(),
            "attendance_sessions": AttendanceSession.objects.filter(batch_id__in=found_ids).count(),
            "assessments": Assessment.objects.filter(batch_id__in=found_ids).count(),
            "course_assignments": BatchCourseAssignment.objects.filter(batch_id__in=found_ids).count(),
            "project_assignments": ProjectAssignment.objects.filter(batch_id__in=found_ids).count(),
        },
    }


def preview_department_deletion(department_ids: list) -> dict:
    depts = list(Department.objects.filter(id__in=department_ids).select_related("college"))
    found_ids = [d.id for d in depts]
    exclusive_batch_ids = list(
        Batch.objects.filter(batch_departments__department_id__in=found_ids)
        .exclude(batch_departments__department_id__in=Department.objects.exclude(id__in=found_ids).values("id"))
        .distinct()
        .values_list("id", flat=True)
    )
    batch_preview = preview_batch_deletion(exclusive_batch_ids)
    dept_students_cnt = StudentProfile.objects.filter(department_id__in=found_ids).count()
    return {
        "entity_type": "DEPARTMENT",
        "selected_count": len(found_ids),
        "entities": [{"id": str(d.id), "name": f"{d.name} ({d.college.code})"} for d in depts[:20]],
        "dependencies": {
            "departments": len(found_ids),
            **batch_preview["dependencies"],
            "students": max(batch_preview["dependencies"].get("students", 0), dept_students_cnt),
        },
    }


def preview_college_deletion(college_ids: list) -> dict:
    colleges = list(College.objects.filter(id__in=college_ids))
    found_ids = [c.id for c in colleges]
    dept_ids = list(Department.objects.filter(college_id__in=found_ids).values_list("id", flat=True))
    dept_preview = preview_department_deletion(dept_ids)
    return {
        "entity_type": "COLLEGE",
        "selected_count": len(found_ids),
        "entities": [{"id": str(c.id), "name": f"{c.name} ({c.code})"} for c in colleges[:20]],
        "dependencies": {
            "colleges": len(found_ids),
            "college_admins": CollegeAdminProfile.objects.filter(college_id__in=found_ids).count(),
            **dept_preview["dependencies"],
        },
    }


def preview_tutor_deletion(tutor_ids: list) -> dict:
    tutors = list(User.objects.filter(id__in=tutor_ids, role=User.Role.TUTOR))
    found_ids = [t.id for t in tutors]
    return {
        "entity_type": "TUTOR",
        "selected_count": len(found_ids),
        "entities": [{"id": str(t.id), "name": f"{t.full_name} ({t.email})"} for t in tutors[:20]],
        "dependencies": {
            "tutors": len(found_ids),
            "batch_assignments": TutorBatchAssignment.objects.filter(tutor_id__in=found_ids).count(),
            "courses_reassigned": Course.objects.filter(created_by_id__in=found_ids).count(),
            "projects_reassigned": Project.objects.filter(created_by_id__in=found_ids).count(),
        },
    }


@transaction.atomic
def delete_students_atomic(student_ids: list, *, actor, request=None) -> dict:
    locked = list(
        StudentProfile.objects.select_for_update()
        .select_related("user", "batch__college", "department")
        .filter(id__in=student_ids)
    )
    if not locked:
        raise ValidationError({"error": {"code": "not_found", "message": "No matching students found.", "details": None}})
    target_ids = [s.id for s in locked]
    names = [f"{s.user.full_name} ({s.registration_number})" for s in locked[:20]]
    summary = _delete_students_qs(target_ids)
    log_audit(
        actor=actor,
        action="STUDENTS_PERMANENTLY_DELETED",
        target_type="StudentProfile",
        target_id=target_ids[0] if len(target_ids) == 1 else None,
        after_data={"deleted_count": summary["students"], "students": names, **summary},
        request=request,
    )
    return {"deleted_count": summary["students"], "summary": summary}


@transaction.atomic
def delete_batches_atomic(batch_ids: list, *, actor, request=None) -> dict:
    locked = list(Batch.objects.select_for_update().select_related("college").filter(id__in=batch_ids))
    if not locked:
        raise ValidationError({"error": {"code": "not_found", "message": "No matching batches found.", "details": None}})
    target_ids = [b.id for b in locked]
    names = [f"{b.name} ({b.code})" for b in locked[:20]]
    summary = _delete_batches_qs(target_ids)
    log_audit(
        actor=actor,
        action="BATCHES_PERMANENTLY_DELETED",
        target_type="Batch",
        target_id=target_ids[0] if len(target_ids) == 1 else None,
        after_data={"deleted_count": summary["batches"], "batches": names, **summary},
        request=request,
    )
    return {"deleted_count": summary["batches"], "summary": summary}


@transaction.atomic
def delete_departments_atomic(department_ids: list, *, actor, request=None) -> dict:
    locked = list(Department.objects.select_for_update().select_related("college").filter(id__in=department_ids))
    if not locked:
        raise ValidationError({"error": {"code": "not_found", "message": "No matching departments found.", "details": None}})
    target_ids = [d.id for d in locked]
    names = [f"{d.name} ({d.college.code})" for d in locked[:20]]

    candidate_batch_ids = list(
        BatchDepartment.objects.filter(department_id__in=target_ids).values_list("batch_id", flat=True).distinct()
    )
    dept_student_ids = list(StudentProfile.objects.filter(department_id__in=target_ids).values_list("id", flat=True))
    stu_summary = _delete_students_qs(dept_student_ids) if dept_student_ids else {"students": 0}
    BatchDepartment.objects.filter(department_id__in=target_ids).delete()

    # Only delete batches that now have zero remaining departments
    orphaned_batch_ids = [
        bid
        for bid in candidate_batch_ids
        if not BatchDepartment.objects.filter(batch_id=bid).exists()
    ]
    batch_summary = _delete_batches_qs(orphaned_batch_ids)
    batch_summary["students"] = batch_summary.get("students", 0) + stu_summary.get("students", 0)

    ImportRow.objects.filter(job__department_id__in=target_ids).delete()
    ImportJob.objects.filter(department_id__in=target_ids).delete()
    _, dept_deleted_map = Department.objects.filter(id__in=target_ids).delete()
    dept_cnt = dept_deleted_map.get("organisations.Department", 0)
    summary = {"departments": dept_cnt, **batch_summary}
    log_audit(
        actor=actor,
        action="DEPARTMENTS_PERMANENTLY_DELETED",
        target_type="Department",
        target_id=target_ids[0] if len(target_ids) == 1 else None,
        after_data={"deleted_count": dept_cnt, "departments": names, **summary},
        request=request,
    )
    return {"deleted_count": dept_cnt, "summary": summary}


@transaction.atomic
def delete_colleges_atomic(college_ids: list, *, actor, request=None) -> dict:
    locked = list(College.objects.select_for_update().filter(id__in=college_ids))
    if not locked:
        raise ValidationError({"error": {"code": "not_found", "message": "No matching colleges found.", "details": None}})
    target_ids = [c.id for c in locked]
    names = [f"{c.name} ({c.code})" for c in locked[:20]]

    dept_ids = list(Department.objects.filter(college_id__in=target_ids).values_list("id", flat=True))
    batch_ids = list(Batch.objects.filter(college_id__in=target_ids).values_list("id", flat=True))
    batch_summary = _delete_batches_qs(batch_ids)

    ImportRow.objects.filter(job__college_id__in=target_ids).delete()
    ImportJob.objects.filter(college_id__in=target_ids).delete()
    _, dept_deleted_map = Department.objects.filter(id__in=dept_ids).delete() if dept_ids else (0, {})
    dept_cnt = dept_deleted_map.get("organisations.Department", 0)

    admin_user_ids = list(
        CollegeAdminProfile.objects.filter(college_id__in=target_ids).values_list("user_id", flat=True)
    )
    _, ca_deleted_map = CollegeAdminProfile.objects.filter(college_id__in=target_ids).delete()
    ca_cnt = ca_deleted_map.get("organisations.CollegeAdminProfile", 0)
    _cleanup_deleted_users(admin_user_ids, allowed_roles=(User.Role.COLLEGE_ADMIN,))

    _, col_deleted_map = College.objects.filter(id__in=target_ids).delete()
    col_cnt = col_deleted_map.get("organisations.College", 0)
    summary = {"colleges": col_cnt, "departments": dept_cnt, "college_admins": ca_cnt, **batch_summary}
    log_audit(
        actor=actor,
        action="COLLEGES_PERMANENTLY_DELETED",
        target_type="College",
        target_id=target_ids[0] if len(target_ids) == 1 else None,
        after_data={"deleted_count": col_cnt, "colleges": names, **summary},
        request=request,
    )
    return {"deleted_count": col_cnt, "summary": summary}


@transaction.atomic
def delete_tutors_atomic(tutor_ids: list, *, actor, request=None) -> dict:
    locked = list(User.objects.select_for_update().filter(id__in=tutor_ids, role=User.Role.TUTOR))
    if not locked:
        raise ValidationError({"error": {"code": "not_found", "message": "No matching tutors found.", "details": None}})
    target_ids = [t.id for t in locked]
    names = [f"{t.full_name} ({t.email})" for t in locked[:20]]

    # Reassign any surviving PROTECT creator/reviewer/approver references to the executing Superuser
    TutorBatchAssignment.objects.filter(tutor_id__in=target_ids).delete()
    TutorBatchAssignment.objects.filter(assigned_by_id__in=target_ids).update(assigned_by=actor)
    Batch.objects.filter(activated_by_id__in=target_ids).update(activated_by=actor)
    CodingTargetPolicy.objects.filter(created_by_id__in=target_ids).update(created_by=actor)
    BatchWorkingSchedule.objects.filter(created_by_id__in=target_ids).update(created_by=actor)
    BatchHolidayOverride.objects.filter(created_by_id__in=target_ids).update(created_by=actor)
    CodingSubmission.objects.filter(verified_by_id__in=target_ids).update(verified_by=actor)
    CodingSubmission.objects.filter(reviewed_by_id__in=target_ids).update(reviewed_by=actor)
    CodingSubmission.objects.filter(locked_by_id__in=target_ids).update(locked_by=None, lock_expires_at=None)
    CodingReviewHistory.objects.filter(actor_id__in=target_ids).update(actor=actor)
    ProblemPoolImportJob.objects.filter(uploaded_by_id__in=target_ids).update(uploaded_by=actor)
    BatchProblem.objects.filter(imported_by_id__in=target_ids).update(imported_by=actor)
    Course.objects.filter(created_by_id__in=target_ids).update(created_by=actor)
    BatchCourseAssignment.objects.filter(assigned_by_id__in=target_ids).update(assigned_by=actor)
    StudentTopicProgress.objects.filter(reviewed_by_id__in=target_ids).update(reviewed_by=actor)
    StudentTopicProgress.objects.filter(locked_by_id__in=target_ids).update(locked_by=None, lock_expires_at=None)
    TopicReviewHistory.objects.filter(actor_id__in=target_ids).update(actor=actor)
    StudentCourseCompletion.objects.filter(reviewed_by_id__in=target_ids).update(reviewed_by=actor)
    StudentCourseCompletion.objects.filter(approved_by_id__in=target_ids).update(approved_by=actor)
    StudentCourseCompletion.objects.filter(locked_by_id__in=target_ids).update(locked_by=None, lock_expires_at=None)
    CourseCompletionHistory.objects.filter(actor_id__in=target_ids).update(actor=actor)
    BatchTopicCompletion.objects.filter(approved_by_id__in=target_ids).update(approved_by=actor)
    BatchTopicCompletionHistory.objects.filter(actor_id__in=target_ids).update(actor=actor)
    Project.objects.filter(created_by_id__in=target_ids).update(created_by=actor)
    ProjectBatchAssignment.objects.filter(assigned_by_id__in=target_ids).update(assigned_by=actor)
    ProjectAssignment.objects.filter(assigned_by_id__in=target_ids).update(assigned_by=actor)
    ProjectSubmission.objects.filter(reviewed_by_id__in=target_ids).update(reviewed_by=actor)
    ProjectSubmission.objects.filter(locked_by_id__in=target_ids).update(locked_by=None, lock_expires_at=None)
    ProjectReviewHistory.objects.filter(actor_id__in=target_ids).update(actor=actor)
    ImportJob.objects.filter(uploaded_by_id__in=target_ids).update(uploaded_by=actor)
    AttendanceSession.objects.filter(submitted_by_id__in=target_ids).update(submitted_by=actor)
    Assessment.objects.filter(created_by_id__in=target_ids).update(created_by=actor)
    AssessmentResult.objects.filter(recorded_by_id__in=target_ids).update(recorded_by=actor)
    AssessmentResultHistory.objects.filter(modified_by_id__in=target_ids).update(modified_by=actor)

    deleted_cnt = _cleanup_deleted_users(target_ids, allowed_roles=(User.Role.TUTOR,))
    log_audit(
        actor=actor,
        action="TUTORS_PERMANENTLY_DELETED",
        target_type="User",
        target_id=target_ids[0] if len(target_ids) == 1 else None,
        after_data={"deleted_count": deleted_cnt, "tutors": names},
        request=request,
    )
    return {"deleted_count": deleted_cnt, "summary": {"tutors": deleted_cnt}}


def preview_global_academic_reset() -> dict:
    return {
        "entity_type": "GLOBAL_ACADEMIC_RESET",
        "confirmation_phrase": "RESET ALL ACADEMIC DATA",
        "dependencies": {
            "batches": Batch.objects.count(),
            "students": StudentProfile.objects.count(),
            "coding_submissions": CodingSubmission.objects.count(),
            "problem_pool_items": BatchProblem.objects.count(),
            "attendance_sessions": AttendanceSession.objects.count(),
            "assessments": Assessment.objects.count(),
            "course_assignments": BatchCourseAssignment.objects.count(),
            "project_assignments": ProjectAssignment.objects.count(),
            "import_jobs": ImportJob.objects.count(),
        },
        "preserved": [
            "Colleges & Departments",
            "Super Admin, Tutor & College Admin accounts",
            "Course & Project catalog definitions",
            "Security Audit Logs & Database Schema",
        ],
    }


@transaction.atomic
def execute_global_academic_reset(*, actor, request=None) -> dict:
    """Wipe all batch/student/academic execution records while preserving orgs, staff, catalogs, and audit logs."""
    all_batch_ids = list(Batch.objects.select_for_update().values_list("id", flat=True))
    batch_summary = _delete_batches_qs(all_batch_ids)
    # Catch any orphaned student profiles or import jobs outside batches
    remaining_stu_ids = list(StudentProfile.objects.values_list("id", flat=True))
    extra_stu = _delete_students_qs(remaining_stu_ids)
    ImportRow.objects.all().delete()
    imp_cnt, _ = ImportJob.objects.all().delete()

    summary = {
        **batch_summary,
        "students": batch_summary["students"] + extra_stu["students"],
        "import_jobs": imp_cnt,
    }
    log_audit(
        actor=actor,
        action="GLOBAL_ACADEMIC_DATA_RESET",
        target_type="System",
        target_id=None,
        after_data=summary,
        request=request,
    )
    return {"summary": summary}


def parse_id_list(raw_ids) -> list:
    if not isinstance(raw_ids, list) or not raw_ids:
        raise ValidationError({"ids": "Provide a non-empty list of IDs."})
    return list(dict.fromkeys(str(i).strip() for i in raw_ids if i))[:100]


def validate_delete_confirmation(
    data,
    *,
    require_phrase: bool = False,
    entity_names: list[str] | None = None,
):
    """Validate explicit deletion confirmation and typed confirmation text for high-impact deletes."""
    confirm = data.get("confirm") if isinstance(data, dict) else False
    if confirm not in (True, "true", "True", "1", 1):
        raise ValidationError({"confirm": "Explicit confirmation (confirm=true) is required for permanent deletion."})
    if require_phrase:
        phrase = str(data.get("confirmation_text") or "").strip()
        allowed = {"delete"}
        if entity_names and len(entity_names) == 1 and entity_names[0]:
            allowed.add(entity_names[0].strip().lower())
        if phrase.lower() not in allowed:
            expected_hint = f"'{entity_names[0]}' or 'DELETE'" if entity_names and len(entity_names) == 1 else "'DELETE'"
            raise ValidationError({"confirmation_text": f"Type {expected_hint} to confirm permanent deletion."})
