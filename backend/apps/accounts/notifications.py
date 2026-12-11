from apps.accounts.models import Notification, User
from apps.coding.pool_services import calculate_batch_problem_requirements
from apps.organisations.models import Batch


def notify_tutors_problem_import_required(batch: Batch, tutors: list[User]) -> None:
    """Create persistent notifications for assigned tutors when a batch needs problem-pool import."""
    if not tutors or batch.lifecycle_status not in (Batch.LifecycleStatus.DRAFT, Batch.LifecycleStatus.INACTIVE):
        return
    reqs = calculate_batch_problem_requirements(batch)
    deadline_str = batch.planned_start_date.isoformat() if batch.planned_start_date else "before activation"
    title = f"Problem Pool Required: {batch.name} ({batch.code})"
    message = (
        f"Batch {batch.name} ({batch.code}) requires {reqs['working_days']} working day(s): "
        f"{reqs['required_leetcode']} LeetCode + {reqs['required_hackerrank']} HackerRank "
        f"({reqs['total_required']} total problems). Planned start: {deadline_str}."
    )
    existing_recipients = set(
        Notification.objects.filter(
            batch=batch,
            notification_type=Notification.Type.PROBLEM_IMPORT_REQUIRED,
            is_read=False,
            recipient__in=tutors,
        ).values_list("recipient_id", flat=True)
    )
    to_create = [
        Notification(
            recipient=t,
            notification_type=Notification.Type.PROBLEM_IMPORT_REQUIRED,
            title=title,
            message=message,
            batch=batch,
            metadata=reqs,
        )
        for t in tutors
        if t.id not in existing_recipients
    ]
    if to_create:
        Notification.objects.bulk_create(to_create)


def notify_superadmins_batch_ready(batch: Batch) -> None:
    """Notify active Super Admins when an inactive batch's problem pool reaches readiness."""
    if batch.lifecycle_status not in (Batch.LifecycleStatus.DRAFT, Batch.LifecycleStatus.INACTIVE):
        return
    reqs = calculate_batch_problem_requirements(batch)
    if not reqs["is_ready"]:
        return
    admins = list(User.objects.filter(role=User.Role.SUPERUSER, is_active=True))
    existing = set(
        Notification.objects.filter(
            batch=batch,
            notification_type=Notification.Type.BATCH_READY_FOR_ACTIVATION,
            is_read=False,
            recipient__in=admins,
        ).values_list("recipient_id", flat=True)
    )
    to_create = [
        Notification(
            recipient=admin,
            notification_type=Notification.Type.BATCH_READY_FOR_ACTIVATION,
            title=f"Batch Ready for Activation: {batch.name} ({batch.code})",
            message=(
                f"Problem pool validated ({reqs['imported_leetcode']}/{reqs['required_leetcode']} LeetCode, "
                f"{reqs['imported_hackerrank']}/{reqs['required_hackerrank']} HackerRank). Ready for Super Admin activation."
            ),
            batch=batch,
            metadata=reqs,
        )
        for admin in admins
        if admin.id not in existing
    ]
    if to_create:
        Notification.objects.bulk_create(to_create)


def notify_students_project_assigned(assignments: list, *, tutor: User) -> None:
    """Create individual in-app notifications for students newly assigned a project."""
    if not assignments:
        return

    recipient_ids = [a.student.user_id for a in assignments]
    existing_pairs = {
        (rid, (meta or {}).get("project_id"))
        for rid, meta in Notification.objects.filter(
            recipient_id__in=recipient_ids,
            notification_type=Notification.Type.PROJECT_ASSIGNED,
        ).values_list("recipient_id", "metadata")
    }

    to_create = []
    for a in assignments:
        project = a.project
        user_id = a.student.user_id
        if (user_id, str(project.id)) in existing_pairs:
            continue
        existing_pairs.add((user_id, str(project.id)))

        due_dt = a.due_date or project.due_date
        due_str = due_dt.strftime("%Y-%m-%d") if due_dt else None
        assigned_str = a.assigned_at.strftime("%Y-%m-%d") if a.assigned_at else None
        deadline_clause = f" Deadline: {due_str}." if due_str else ""
        to_create.append(
            Notification(
                recipient_id=user_id,
                notification_type=Notification.Type.PROJECT_ASSIGNED,
                title="New Project Assigned",
                message=(
                    f"Your tutor {tutor.full_name} has assigned you a new project: {project.title}."
                    f"{deadline_clause} Open your projects section to view the details."
                ),
                batch_id=a.batch_id,
                metadata={
                    "project_id": str(project.id),
                    "project_title": project.title,
                    "assignment_id": str(a.id),
                    "tutor_id": str(tutor.id),
                    "tutor_name": tutor.full_name,
                    "assigned_date": assigned_str,
                    "due_date": due_str,
                    "route": "/student/projects",
                },
            )
        )

    if to_create:
        Notification.objects.bulk_create(to_create)
