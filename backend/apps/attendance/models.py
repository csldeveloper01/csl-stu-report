import uuid
from datetime import time, timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.organisations.models import Batch
from apps.students.models import StudentProfile


class AttendanceSession(models.Model):
    """Locked Morning or Afternoon attendance session submitted for a Batch and Date."""

    class SessionType(models.TextChoices):
        MORNING = "MORNING", "Morning"
        AFTERNOON = "AFTERNOON", "Afternoon"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="attendance_sessions")
    date = models.DateField(db_index=True)
    session_type = models.CharField(max_length=16, choices=SessionType.choices, db_index=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="submitted_attendance_sessions",
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    is_locked = models.BooleanField(default=True)
    total_students = models.PositiveIntegerField(default=0)
    present_count = models.PositiveIntegerField(default=0)
    absent_count = models.PositiveIntegerField(default=0)
    without_laptop_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-date", "session_type"]
        constraints = [
            models.UniqueConstraint(
                fields=["batch", "date", "session_type"],
                name="uniq_attendance_batch_date_session",
            ),
        ]
        indexes = [
            models.Index(fields=["batch", "date"]),
        ]

    def __str__(self):
        return f"{self.batch.code} {self.date} {self.session_type}"


class StudentAttendance(models.Model):
    """Individual student attendance record within a locked AttendanceSession."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(AttendanceSession, on_delete=models.CASCADE, related_name="records")
    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT, related_name="attendance_records")
    is_present = models.BooleanField()
    brought_laptop = models.BooleanField(null=True, blank=True, default=None)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["session", "student"], name="uniq_attendance_session_student"),
        ]
        indexes = [
            models.Index(fields=["student", "is_present"]),
        ]

    def __str__(self):
        return f"{self.session} -> {self.student.registration_number}: {'P' if self.is_present else 'A'}"


class AttendanceScheduleConfig(models.Model):
    """Global singleton configuration for Morning and Afternoon attendance windows."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    morning_open_time = models.TimeField(default=time(8, 30))
    morning_close_time = models.TimeField(default=time(12, 0))
    afternoon_open_time = models.TimeField(default=time(13, 0))
    afternoon_close_time = models.TimeField(default=time(18, 0))
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="updated_attendance_schedules",
    )

    class Meta:
        verbose_name = "Attendance Schedule Configuration"

    @classmethod
    def get_solo(cls) -> "AttendanceScheduleConfig":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return (
            f"Morning {self.morning_open_time.strftime('%H:%M')}-{self.morning_close_time.strftime('%H:%M')}, "
            f"Afternoon {self.afternoon_open_time.strftime('%H:%M')}-{self.afternoon_close_time.strftime('%H:%M')}"
        )


class AttendancePhotoEvidence(models.Model):
    """Metadata for a private tutor attendance photograph stored in Neon Object Storage (36h retention)."""

    class DeletionStatus(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        DELETED = "DELETED", "Deleted"
        FAILED = "FAILED", "Deletion Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    object_key = models.CharField(max_length=512, unique=True)
    bucket_name = models.CharField(max_length=255)
    original_filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=64)
    file_size = models.PositiveIntegerField()
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="uploaded_attendance_photos",
    )
    uploaded_at = models.DateTimeField(default=timezone.now, db_index=True)
    expires_at = models.DateTimeField(db_index=True)
    deletion_status = models.CharField(
        max_length=16,
        choices=DeletionStatus.choices,
        default=DeletionStatus.ACTIVE,
        db_index=True,
    )
    deleted_at = models.DateTimeField(null=True, blank=True)
    deletion_attempts = models.PositiveIntegerField(default=0)
    last_deletion_error = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-uploaded_at"]
        indexes = [
            models.Index(fields=["deletion_status", "expires_at"]),
        ]

    def save(self, *args, **kwargs):
        if not self.expires_at:
            hours = getattr(settings, "ATTENDANCE_PHOTO_RETENTION_HOURS", 36)
            base = self.uploaded_at or timezone.now()
            self.expires_at = base + timedelta(hours=hours)
        super().save(*args, **kwargs)

    @property
    def is_expired(self) -> bool:
        return self.deletion_status == self.DeletionStatus.DELETED or timezone.now() >= self.expires_at

    def __str__(self):
        return f"{self.original_filename} ({self.deletion_status})"


class TutorAttendanceSubmission(models.Model):
    """Daily tutor attendance + activity submission with manual Super Admin verification."""

    class Status(models.TextChoices):
        PENDING_VERIFICATION = "PENDING_VERIFICATION", "Pending Verification"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        EXPIRED_EVIDENCE = "EXPIRED_EVIDENCE", "Expired Evidence"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tutor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="tutor_attendance_submissions",
    )
    batch = models.ForeignKey(
        Batch,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="tutor_attendance_submissions",
    )
    date = models.DateField(db_index=True)
    session_type = models.CharField(
        max_length=16,
        choices=AttendanceSession.SessionType.choices,
        default=AttendanceSession.SessionType.MORNING,
        blank=True,
    )
    course = models.ForeignKey(
        "courses.Course",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tutor_attendance_plans",
    )
    course_title_snapshot = models.CharField(max_length=255, blank=True, default="")
    subtopics = models.ManyToManyField(
        "courses.CourseSubtopic",
        blank=True,
        related_name="tutor_attendance_plans",
    )
    subtopic_snapshots = models.JSONField(default=list, blank=True)
    assessment_work = models.CharField(max_length=255, blank=True, default="")
    project_work = models.CharField(max_length=255, blank=True, default="")
    activity_description = models.TextField(blank=True, default="")
    activity_plan = models.TextField(blank=True, default="")
    photo_evidence = models.OneToOneField(
        AttendancePhotoEvidence,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="attendance_submission",
    )
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.PENDING_VERIFICATION,
        db_index=True,
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reviewed_tutor_attendances",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_reason = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-date", "-submitted_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["tutor", "batch", "date", "session_type"],
                name="uniq_tutor_attendance_submission",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "date"]),
            models.Index(fields=["batch", "date"]),
        ]

    def __str__(self):
        return f"{self.tutor.full_name} · {self.batch.code} · {self.date} {self.session_type} ({self.status})"
