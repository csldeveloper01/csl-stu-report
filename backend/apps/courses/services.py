from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction

from apps.courses.models import (
    BatchCourseAssignment,
    BatchTopicCompletion,
    BatchTopicCompletionHistory,
    CourseTopic,
    StudentTopicProgress,
)
from apps.students.models import StudentProfile

BATCH_COMPLETION_THRESHOLD = 75


def is_batch_threshold_met(submitted_count: int, total_students: int) -> bool:
    """Exact inclusive >= 75% check using integer math to avoid float rounding edge cases."""
    return total_students > 0 and (submitted_count * 100 >= BATCH_COMPLETION_THRESHOLD * total_students)


def calculate_batch_completion_percentage(submitted_count: int, total_students: int) -> Decimal:
    """Compute batch submission percentage rounded cleanly to two decimal places."""
    if total_students <= 0:
        return Decimal("0.00")
    raw = (Decimal(submitted_count) * Decimal("100")) / Decimal(total_students)
    return raw.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _active_submitted_count(assignment: BatchCourseAssignment, topic: CourseTopic) -> tuple[int, int]:
    """Return (valid_submitted_students_count, active_eligible_students_count) for a batch topic."""
    total_students = StudentProfile.objects.filter(
        batch_id=assignment.batch_id,
        user__is_active=True,
    ).count()
    submitted_count = (
        StudentTopicProgress.objects.filter(
            assignment=assignment,
            topic=topic,
            student__batch_id=assignment.batch_id,
            student__user__is_active=True,
            status__in=[
                StudentTopicProgress.Status.PENDING_APPROVAL,
                StudentTopicProgress.Status.COMPLETED,
            ],
        )
        .values("student_id")
        .distinct()
        .count()
    )
    return submitted_count, total_students


@transaction.atomic
def sync_batch_topic_completion(
    assignment: BatchCourseAssignment,
    topic: CourseTopic,
    *,
    actor=None,
) -> BatchTopicCompletion:
    """Recompute submission counts and threshold eligibility without overwriting COMPLETED approvals or student rows."""
    record, _ = BatchTopicCompletion.objects.select_for_update().get_or_create(
        assignment=assignment,
        topic=topic,
        defaults={
            "batch": assignment.batch,
            "course": assignment.course,
            "status": BatchTopicCompletion.Status.AWAITING_THRESHOLD,
        },
    )

    if record.status == BatchTopicCompletion.Status.COMPLETED:
        return record

    submitted_count, total_students = _active_submitted_count(assignment, topic)
    pct = calculate_batch_completion_percentage(submitted_count, total_students)
    prev_status = record.status
    next_status = (
        BatchTopicCompletion.Status.ELIGIBLE_FOR_APPROVAL
        if is_batch_threshold_met(submitted_count, total_students)
        else BatchTopicCompletion.Status.AWAITING_THRESHOLD
    )

    record.submitted_students_count = submitted_count
    record.total_students_count = total_students
    record.completion_percentage = pct
    record.status = next_status
    record.save(
        update_fields=[
            "submitted_students_count",
            "total_students_count",
            "completion_percentage",
            "status",
            "updated_at",
        ]
    )

    if (
        prev_status == BatchTopicCompletion.Status.AWAITING_THRESHOLD
        and next_status == BatchTopicCompletion.Status.ELIGIBLE_FOR_APPROVAL
    ):
        BatchTopicCompletionHistory.objects.create(
            batch_topic=record,
            event_type=BatchTopicCompletionHistory.EventType.THRESHOLD_REACHED,
            actor=actor,
            submitted_students_count=submitted_count,
            total_students_count=total_students,
            completion_percentage=pct,
            notes=f"Reached {pct}% ({submitted_count}/{total_students} active batch students).",
        )

    return record


@transaction.atomic
def sync_assignment_batch_topics(assignment: BatchCourseAssignment) -> list[BatchTopicCompletion]:
    """Ensure every topic in a BatchCourseAssignment has an up-to-date BatchTopicCompletion record."""
    # Lock the assignment row directly (no outer joins) to serialize concurrent initialization safely in PostgreSQL.
    BatchCourseAssignment.objects.select_for_update().only("id").get(id=assignment.id)
    topics = list(assignment.course.topics.all().order_by("order_index", "created_at"))
    total_students = StudentProfile.objects.filter(batch_id=assignment.batch_id, user__is_active=True).count()
    existing_map = {
        btc.topic_id: btc
        for btc in BatchTopicCompletion.objects.select_for_update()
        .filter(assignment=assignment)
        .order_by()
    }

    submitted_by_topic: dict = {}
    valid_progress = StudentTopicProgress.objects.filter(
        assignment=assignment,
        student__batch_id=assignment.batch_id,
        student__user__is_active=True,
        status__in=[
            StudentTopicProgress.Status.PENDING_APPROVAL,
            StudentTopicProgress.Status.COMPLETED,
        ],
    ).values_list("topic_id", "student_id")
    for tid, sid in valid_progress:
        submitted_by_topic.setdefault(tid, set()).add(sid)

    results = []
    for topic in topics:
        record = existing_map.get(topic.id)
        if record is None:
            record = BatchTopicCompletion.objects.create(
                assignment=assignment,
                batch=assignment.batch,
                course=assignment.course,
                topic=topic,
                status=BatchTopicCompletion.Status.AWAITING_THRESHOLD,
            )
        if record.status != BatchTopicCompletion.Status.COMPLETED:
            sub_count = len(submitted_by_topic.get(topic.id, set()))
            pct = calculate_batch_completion_percentage(sub_count, total_students)
            prev_status = record.status
            next_status = (
                BatchTopicCompletion.Status.ELIGIBLE_FOR_APPROVAL
                if is_batch_threshold_met(sub_count, total_students)
                else BatchTopicCompletion.Status.AWAITING_THRESHOLD
            )
            if (
                record.submitted_students_count != sub_count
                or record.total_students_count != total_students
                or record.completion_percentage != pct
                or record.status != next_status
            ):
                record.submitted_students_count = sub_count
                record.total_students_count = total_students
                record.completion_percentage = pct
                record.status = next_status
                record.save(
                    update_fields=[
                        "submitted_students_count",
                        "total_students_count",
                        "completion_percentage",
                        "status",
                        "updated_at",
                    ]
                )
                if (
                    prev_status == BatchTopicCompletion.Status.AWAITING_THRESHOLD
                    and next_status == BatchTopicCompletion.Status.ELIGIBLE_FOR_APPROVAL
                ):
                    BatchTopicCompletionHistory.objects.create(
                        batch_topic=record,
                        event_type=BatchTopicCompletionHistory.EventType.THRESHOLD_REACHED,
                        submitted_students_count=sub_count,
                        total_students_count=total_students,
                        completion_percentage=pct,
                        notes=f"Reached {pct}% ({sub_count}/{total_students} active batch students).",
                    )
        results.append(record)
    return results
