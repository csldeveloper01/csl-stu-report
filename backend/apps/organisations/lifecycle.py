from datetime import date
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import log_audit
from apps.organisations.models import Batch


def get_batch_zone(batch: Batch) -> ZoneInfo:
    try:
        return ZoneInfo(batch.timezone or settings.DEFAULT_ORG_TIMEZONE)
    except Exception:
        return ZoneInfo(settings.DEFAULT_ORG_TIMEZONE)


def get_batch_today(batch: Batch, now_utc=None) -> date:
    now_utc = now_utc or timezone.now()
    return now_utc.astimezone(get_batch_zone(batch)).date()


def ensure_batch_current_lifecycle(batch: Batch, *, now_utc=None) -> Batch:
    """Opportunistically transition an ACTIVE timeline-based batch to COMPLETED if its end_date passed in batch TZ."""
    now_utc = now_utc or timezone.now()
    if (
        batch.timeline_mode == Batch.TimelineMode.TIMELINE_BASED
        and batch.lifecycle_status == Batch.LifecycleStatus.ACTIVE
        and batch.end_date is not None
        and get_batch_today(batch, now_utc) > batch.end_date
    ):
        with transaction.atomic():
            locked = Batch.objects.select_for_update().get(id=batch.id)
            if (
                locked.timeline_mode == Batch.TimelineMode.TIMELINE_BASED
                and locked.lifecycle_status == Batch.LifecycleStatus.ACTIVE
                and locked.end_date is not None
                and get_batch_today(locked, now_utc) > locked.end_date
            ):
                locked.lifecycle_status = Batch.LifecycleStatus.COMPLETED
                locked.completed_at = now_utc
                locked.is_active = False
                locked.save(update_fields=["lifecycle_status", "completed_at", "is_active", "updated_at"])
                log_audit(
                    action="BATCH_AUTO_COMPLETED",
                    target_type="Batch",
                    target_id=locked.id,
                    college_id=locked.college_id,
                    batch_id=locked.id,
                    after_data={"end_date": locked.end_date.isoformat(), "completed_at": now_utc.isoformat()},
                )
            return locked
    return batch


def complete_expired_batches(*, now_utc=None) -> int:
    """Idempotently transition all ACTIVE timeline-based batches past their end_date in their configured timezone."""
    now_utc = now_utc or timezone.now()
    completed_count = 0
    candidates = Batch.objects.filter(
        timeline_mode=Batch.TimelineMode.TIMELINE_BASED,
        lifecycle_status=Batch.LifecycleStatus.ACTIVE,
        end_date__isnull=False,
    ).select_related("college")
    for batch in candidates:
        if get_batch_today(batch, now_utc) > batch.end_date:
            updated = ensure_batch_current_lifecycle(batch, now_utc=now_utc)
            if updated.lifecycle_status == Batch.LifecycleStatus.COMPLETED:
                completed_count += 1
    return completed_count


def assert_batch_allows_academic_activity(
    batch: Batch,
    *,
    target_date: date | None = None,
    now_utc=None,
    action_label: str = "academic activity",
) -> Batch:
    """Enforce backend batch lifecycle gating before coding, attendance, or academic mutations."""
    now_utc = now_utc or timezone.now()
    batch = ensure_batch_current_lifecycle(batch, now_utc=now_utc)
    if batch.lifecycle_status != Batch.LifecycleStatus.ACTIVE:
        raise ValidationError(
            {
                "error": {
                    "code": "batch_not_active",
                    "message": f"{action_label.capitalize()} is unavailable because batch '{batch.name}' is {batch.lifecycle_status}.",
                    "details": {"lifecycle_status": batch.lifecycle_status},
                }
            }
        )

    if target_date is not None:
        if batch.actual_start_date and target_date < batch.actual_start_date:
            raise ValidationError(
                {
                    "error": {
                        "code": "before_batch_start",
                        "message": f"{action_label.capitalize()} cannot be recorded before the batch activation date ({batch.actual_start_date}).",
                        "details": None,
                    }
                }
            )
        if batch.end_date and target_date > batch.end_date:
            raise ValidationError(
                {
                    "error": {
                        "code": "after_batch_end",
                        "message": f"{action_label.capitalize()} cannot be recorded after the batch end date ({batch.end_date}).",
                        "details": None,
                    }
                }
            )
    return batch
