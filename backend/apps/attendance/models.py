import uuid
from datetime import time

from django.conf import settings
from django.db import models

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
