import logging

from django.db import transaction
from django.utils import timezone

from apps.attendance.models import AttendancePhotoEvidence, TutorAttendanceSubmission
from apps.attendance.storage import StorageConfigurationError, StorageOperationError, delete_object_safely

logger = logging.getLogger(__name__)


def cleanup_expired_attendance_photos(*, batch_limit: int = 200) -> dict:
    """
    Physically delete expired attendance photographs from Neon Object Storage
    and mark metadata as DELETED without deleting TutorAttendanceSubmission records.
    """
    now = timezone.now()
    expired_qs = AttendancePhotoEvidence.objects.filter(
        expires_at__lte=now,
    ).exclude(
        deletion_status=AttendancePhotoEvidence.DeletionStatus.DELETED,
    ).order_by("expires_at")[:batch_limit]

    processed = 0
    deleted = 0
    failed = 0

    for evidence in expired_qs:
        processed += 1
        try:
            delete_object_safely(bucket=evidence.bucket_name, key=evidence.object_key)
        except (StorageConfigurationError, StorageOperationError) as exc:
            failed += 1
            logger.warning(
                "Failed to delete expired attendance photo evidence %s: %s",
                evidence.id,
                exc,
            )
            evidence.deletion_attempts += 1
            evidence.deletion_status = AttendancePhotoEvidence.DeletionStatus.FAILED
            evidence.last_deletion_error = str(exc)[:1000]
            evidence.save(update_fields=["deletion_attempts", "deletion_status", "last_deletion_error"])
            continue

        with transaction.atomic():
            locked = AttendancePhotoEvidence.objects.select_for_update().get(id=evidence.id)
            if locked.deletion_status != AttendancePhotoEvidence.DeletionStatus.DELETED:
                locked.deletion_status = AttendancePhotoEvidence.DeletionStatus.DELETED
                locked.deleted_at = timezone.now()
                locked.last_deletion_error = ""
                locked.save(update_fields=["deletion_status", "deleted_at", "last_deletion_error"])
            # Transition unreviewed submissions to EXPIRED_EVIDENCE while preserving APPROVED/REJECTED decisions
            TutorAttendanceSubmission.objects.filter(
                photo_evidence=locked,
                status=TutorAttendanceSubmission.Status.PENDING_VERIFICATION,
            ).update(status=TutorAttendanceSubmission.Status.EXPIRED_EVIDENCE)
        deleted += 1

    return {"processed": processed, "deleted": deleted, "failed": failed}
