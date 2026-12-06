import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.organisations.models import Batch
from apps.students.models import StudentProfile


class CodingTargetPolicy(models.Model):
    """Dated platform-wide daily coding target configuration preserving historical targets."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    effective_from = models.DateField(unique=True, db_index=True)
    required_leetcode = models.PositiveSmallIntegerField(default=settings.CODING_DAILY_LEETCODE_TARGET)
    required_hackerrank = models.PositiveSmallIntegerField(default=settings.CODING_DAILY_HACKERRANK_TARGET)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="coding_target_policies"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-effective_from"]


class BatchWorkingSchedule(models.Model):
    """Weekend working-day configuration for a batch effective from a given date."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="working_schedules")
    effective_from = models.DateField(db_index=True)
    saturday_working = models.BooleanField(default=False)
    sunday_working = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_schedules")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-effective_from", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["batch", "effective_from"], name="uniq_batch_schedule_effective_date"),
        ]

    def __str__(self):
        return f"{self.batch.code} from {self.effective_from} (Sat={self.saturday_working}, Sun={self.sunday_working})"


class BatchHolidayOverride(models.Model):
    """Specific date override marking a calendar date as working or non-working for a batch."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="holiday_overrides")
    date = models.DateField(db_index=True)
    is_working = models.BooleanField(default=False)
    reason = models.CharField(max_length=255, blank=True, default="")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_overrides")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date"]
        constraints = [
            models.UniqueConstraint(fields=["batch", "date"], name="uniq_batch_holiday_override"),
        ]


class DailyCodingProgress(models.Model):
    """Stores historical daily target snapshot for a student and working date."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT, related_name="daily_coding_progress")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="daily_coding_progress")
    date = models.DateField(db_index=True)
    required_leetcode = models.PositiveSmallIntegerField(default=settings.CODING_DAILY_LEETCODE_TARGET)
    required_hackerrank = models.PositiveSmallIntegerField(default=settings.CODING_DAILY_HACKERRANK_TARGET)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date"]
        constraints = [
            models.UniqueConstraint(fields=["student", "date"], name="uniq_daily_coding_progress_student_date"),
        ]
        indexes = [
            models.Index(fields=["batch", "date"]),
        ]


class CodingSubmission(models.Model):
    """Individual coding solution link submitted into one of the six daily slots."""

    class Platform(models.TextChoices):
        LEETCODE = "LEETCODE", "LeetCode"
        HACKERRANK = "HACKERRANK", "HackerRank"

    class Status(models.TextChoices):
        PENDING_REVIEW = "PENDING_REVIEW", "Pending Review"
        VERIFIED = "VERIFIED", "Verified"
        CHANGES_REQUESTED = "CHANGES_REQUESTED", "Changes Requested"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT, related_name="coding_submissions")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="coding_submissions")
    date = models.DateField(db_index=True)
    platform = models.CharField(max_length=16, choices=Platform.choices, db_index=True)
    slot_number = models.PositiveSmallIntegerField()
    problem_title = models.CharField(max_length=255, blank=True, default="")
    submission_url = models.URLField(max_length=500)
    submitted_at = models.DateTimeField(default=timezone.now, db_index=True)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PENDING_REVIEW, db_index=True)

    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="verified_coding_submissions",
    )
    verified_at = models.DateTimeField(null=True, blank=True, db_index=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_coding_submissions",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    tutor_feedback = models.TextField(blank=True, default="")

    locked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="locked_coding_submissions",
    )
    locked_at = models.DateTimeField(null=True, blank=True)
    lock_expires_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "platform", "slot_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "date", "platform", "slot_number"],
                name="uniq_coding_submission_slot",
            ),
            models.CheckConstraint(
                check=Q(slot_number__gte=1) & Q(slot_number__lte=10),
                name="chk_coding_slot_range_1_10",
            ),
        ]
        indexes = [
            models.Index(fields=["batch", "status", "date"]),
            models.Index(fields=["student", "status", "verified_at"]),
        ]

    def display_problem_title(self) -> str:
        """Return explicit problem title or derive a readable slug from the submission URL."""
        if self.problem_title.strip():
            return self.problem_title.strip()
        from urllib.parse import urlparse

        path_parts = [p for p in urlparse(self.submission_url).path.split("/") if p]
        for marker in ("problems", "challenges"):
            if marker in path_parts:
                idx = path_parts.index(marker)
                if idx + 1 < len(path_parts):
                    return path_parts[idx + 1].replace("-", " ").title()
        return f"{self.get_platform_display()} Slot #{self.slot_number}"

    def __str__(self):
        return f"{self.student.registration_number} {self.date} {self.platform}#{self.slot_number} ({self.status})"


class CodingReviewHistory(models.Model):
    """Immutable log of every student submission/resubmission and tutor verification decision."""

    class EventType(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted"
        RESUBMITTED = "RESUBMITTED", "Resubmitted"
        VERIFIED = "VERIFIED", "Verified"
        CHANGES_REQUESTED = "CHANGES_REQUESTED", "Changes Requested"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    submission = models.ForeignKey(CodingSubmission, on_delete=models.PROTECT, related_name="review_history")
    event_type = models.CharField(max_length=24, choices=EventType.choices)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="coding_review_events")
    submission_url = models.URLField(max_length=500)
    feedback = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
