from apps.coding.models import CodingSubmission
from apps.courses.models import StudentCourseCompletion, StudentTopicProgress
from apps.organisations.models import TutorBatchAssignment
from apps.projects.models import ProjectSubmission


def get_tutor_active_batch_ids(user):
    """Return queryset of Batch IDs currently assigned to the tutor."""
    return TutorBatchAssignment.objects.filter(tutor=user, is_active=True).values_list("batch_id", flat=True)


def release_tutor_batch_review_locks(tutor, batch_id) -> None:
    """Clear active review locks held by a tutor on a batch upon assignment revocation."""
    CodingSubmission.objects.filter(batch_id=batch_id, locked_by=tutor).update(
        locked_by=None, locked_at=None, lock_expires_at=None
    )
    StudentTopicProgress.objects.filter(assignment__batch_id=batch_id, locked_by=tutor).update(
        locked_by=None, locked_at=None, lock_expires_at=None
    )
    StudentCourseCompletion.objects.filter(assignment__batch_id=batch_id, locked_by=tutor).update(
        locked_by=None, locked_at=None, lock_expires_at=None
    )
    ProjectSubmission.objects.filter(assignment__batch_id=batch_id, locked_by=tutor).update(
        locked_by=None, locked_at=None, lock_expires_at=None
    )
