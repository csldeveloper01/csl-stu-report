from decimal import Decimal, InvalidOperation

from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.assessments.models import Assessment, AssessmentResult, AssessmentResultHistory
from apps.audit.services import log_audit
from apps.students.credentials import normalize_registration_number
from apps.students.models import StudentProfile


def guess_assessment_column_mapping(headers: list[str]) -> dict[str, str]:
    lowered = {h.strip().lower(): h for h in headers}
    mapping = {"registration_number": "", "marks_obtained": ""}
    for alias in ("registration_number", "registration number", "reg no", "reg_no", "register no", "regno"):
        if alias in lowered:
            mapping["registration_number"] = lowered[alias]
            break
    for alias in ("marks_obtained", "marks obtained", "marks", "score", "marks scored", "obtained"):
        if alias in lowered:
            mapping["marks_obtained"] = lowered[alias]
            break
    return mapping


def validate_assessment_import_rows(assessment: Assessment, rows: list[dict], column_mapping: dict[str, str]) -> dict:
    reg_col = (column_mapping.get("registration_number") or "").strip()
    marks_col = (column_mapping.get("marks_obtained") or "").strip()
    if not reg_col or not marks_col:
        raise ValidationError({"column_mapping": "Both Registration Number and Marks Obtained columns are required."})

    batch_students = {
        s.registration_number: s
        for s in StudentProfile.objects.filter(batch=assessment.batch, user__is_active=True).select_related("user")
    }
    seen_regs: set[str] = set()
    validated = []
    valid_count = 0
    invalid_count = 0
    duplicate_count = 0

    for idx, raw in enumerate(rows, start=2):
        raw_reg = str(raw.get(reg_col, "") or "").strip()
        raw_marks = str(raw.get(marks_col, "") or "").strip()
        if not raw_reg and not raw_marks:
            continue

        reg_norm = normalize_registration_number(raw_reg)
        if not reg_norm:
            invalid_count += 1
            validated.append(
                {
                    "row_number": idx,
                    "registration_number": raw_reg,
                    "student_name": "",
                    "marks_obtained": raw_marks,
                    "status": "INVALID",
                    "error_message": "Registration number is required.",
                }
            )
            continue

        if reg_norm in seen_regs:
            duplicate_count += 1
            validated.append(
                {
                    "row_number": idx,
                    "registration_number": reg_norm,
                    "student_name": batch_students[reg_norm].user.full_name if reg_norm in batch_students else "",
                    "marks_obtained": raw_marks,
                    "status": "DUPLICATE",
                    "error_message": "Duplicate registration number in uploaded file.",
                }
            )
            continue

        student = batch_students.get(reg_norm)
        if student is None:
            invalid_count += 1
            validated.append(
                {
                    "row_number": idx,
                    "registration_number": reg_norm,
                    "student_name": "",
                    "marks_obtained": raw_marks,
                    "status": "INVALID",
                    "error_message": "Student registration number does not belong to this batch.",
                }
            )
            continue

        if raw_marks == "":
            invalid_count += 1
            validated.append(
                {
                    "row_number": idx,
                    "registration_number": reg_norm,
                    "student_name": student.user.full_name,
                    "marks_obtained": raw_marks,
                    "status": "INVALID",
                    "error_message": "Marks obtained is required.",
                }
            )
            continue

        try:
            marks_val = Decimal(raw_marks)
        except InvalidOperation:
            invalid_count += 1
            validated.append(
                {
                    "row_number": idx,
                    "registration_number": reg_norm,
                    "student_name": student.user.full_name,
                    "marks_obtained": raw_marks,
                    "status": "INVALID",
                    "error_message": f"Invalid numeric marks '{raw_marks}'.",
                }
            )
            continue

        if marks_val < Decimal("0") or marks_val > assessment.maximum_marks:
            invalid_count += 1
            validated.append(
                {
                    "row_number": idx,
                    "registration_number": reg_norm,
                    "student_name": student.user.full_name,
                    "marks_obtained": str(marks_val),
                    "status": "INVALID",
                    "error_message": f"Marks must be between 0 and {assessment.maximum_marks}.",
                }
            )
            continue

        seen_regs.add(reg_norm)
        valid_count += 1
        validated.append(
            {
                "row_number": idx,
                "student_id": str(student.id),
                "registration_number": reg_norm,
                "student_name": student.user.full_name,
                "marks_obtained": str(marks_val),
                "status": "VALID",
                "error_message": "",
            }
        )

    return {
        "rows": validated,
        "summary": {
            "total_rows": len(validated),
            "valid_rows": valid_count,
            "duplicate_rows": duplicate_count,
            "invalid_rows": invalid_count,
        },
    }


@transaction.atomic
def upsert_assessment_result(
    *,
    assessment: Assessment,
    student: StudentProfile,
    marks_obtained: Decimal,
    actor,
    reason: str = "",
) -> AssessmentResult:
    """Create or update a student's assessment marks and write an immutable history entry."""
    if student.batch_id != assessment.batch_id:
        raise ValidationError({"student": "Student does not belong to the assessment's batch."})
    if marks_obtained < Decimal("0") or marks_obtained > assessment.maximum_marks:
        raise ValidationError({"marks_obtained": f"Marks must be between 0 and {assessment.maximum_marks}."})

    existing = AssessmentResult.objects.select_for_update().filter(assessment=assessment, student=student).first()
    if existing is None:
        res = AssessmentResult.objects.create(
            assessment=assessment,
            student=student,
            marks_obtained=marks_obtained,
            recorded_by=actor,
        )
        prev_marks = None
    else:
        prev_marks = existing.marks_obtained
        existing.marks_obtained = marks_obtained
        existing.recorded_by = actor
        existing.save(update_fields=["marks_obtained", "recorded_by", "updated_at"])
        res = existing

    AssessmentResultHistory.objects.create(
        result=res,
        assessment=assessment,
        student=student,
        previous_marks=prev_marks,
        new_marks=marks_obtained,
        modified_by=actor,
        reason=(reason or "").strip()[:255],
    )
    log_audit(
        actor=actor,
        action="ASSESSMENT_RESULT_RECORDED" if prev_marks is None else "ASSESSMENT_RESULT_UPDATED",
        target_type="AssessmentResult",
        target_id=res.id,
        college_id=assessment.batch.department.college_id,
        batch_id=assessment.batch_id,
        before_data={"marks_obtained": str(prev_marks)} if prev_marks is not None else None,
        after_data={"marks_obtained": str(marks_obtained), "reason": reason},
    )
    return res
