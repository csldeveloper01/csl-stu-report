import secrets
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class College(models.Model):
    """Top-level educational institution."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    code = models.CharField(max_length=32, unique=True, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        self.name = self.name.strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.code})"


class Department(models.Model):
    """Academic department belonging to exactly one college."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    college = models.ForeignKey(College, on_delete=models.PROTECT, related_name="departments")
    name = models.CharField(max_length=200)
    code = models.CharField(max_length=32)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["college__name", "name"]
        constraints = [
            models.UniqueConstraint(fields=["college", "code"], name="uniq_department_code_per_college"),
        ]
        indexes = [
            models.Index(fields=["college", "is_active"]),
        ]

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        self.name = self.name.strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.college.code}-{self.code})"


def generate_unique_batch_code(college: College, department: Department | None = None) -> str:
    """Generate a stable, unique, non-credential backend batch code."""
    year = timezone.now().year
    college_part = "".join(c for c in college.code if c.isalnum())[:4] or "CSL"
    dept_part = (
        ("".join(c for c in department.code if c.isalnum())[:4] or "DEP")
        if department is not None
        else "COH"
    )
    while True:
        suffix = secrets.token_hex(3).upper()
        candidate = f"CSL-{college_part}-{dept_part}-{year}-{suffix}"
        if not Batch.objects.filter(code=candidate).exists():
            return candidate


class Batch(models.Model):
    """Student cohort belonging to one college and one or more departments with explicit lifecycle and timeline."""

    class LifecycleStatus(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        INACTIVE = "INACTIVE", "Inactive (Preparing)"
        ACTIVE = "ACTIVE", "Active"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"

    class TimelineMode(models.TextChoices):
        TIMELINE_BASED = "TIMELINE_BASED", "Timeline-Based"
        MANUAL_CLOSING = "MANUAL_CLOSING", "Manual Closing"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    college = models.ForeignKey(College, on_delete=models.PROTECT, related_name="batches")
    departments = models.ManyToManyField(Department, through="BatchDepartment", related_name="batches")
    name = models.CharField(max_length=200)
    code = models.CharField(max_length=40, unique=True, editable=False, db_index=True)
    timezone = models.CharField(max_length=64, default=settings.DEFAULT_ORG_TIMEZONE)
    lifecycle_status = models.CharField(
        max_length=16,
        choices=LifecycleStatus.choices,
        default=LifecycleStatus.INACTIVE,
        db_index=True,
    )
    timeline_mode = models.CharField(
        max_length=24,
        choices=TimelineMode.choices,
        default=TimelineMode.TIMELINE_BASED,
        db_index=True,
    )
    planned_start_date = models.DateField(null=True, blank=True)
    actual_start_date = models.DateField(null=True, blank=True)
    duration_days = models.PositiveIntegerField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True, db_index=True)
    activated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="activated_batches",
    )
    activated_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "name"]
        indexes = [
            models.Index(fields=["college", "is_active"]),
            models.Index(fields=["lifecycle_status", "end_date"]),
        ]

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        if not self.code:
            self.code = generate_unique_batch_code(self.college)
        if self.timeline_mode == self.TimelineMode.MANUAL_CLOSING:
            self.duration_days = None
            self.end_date = None
        # Keep compatibility field is_active strictly derived from authoritative lifecycle_status
        self.is_active = self.lifecycle_status == self.LifecycleStatus.ACTIVE
        super().save(*args, **kwargs)

    @property
    def effective_start_date(self):
        return self.actual_start_date or self.planned_start_date or self.created_at.date()

    def __str__(self):
        return f"{self.name} [{self.code}] ({self.lifecycle_status})"


class BatchDepartment(models.Model):
    """Explicit many-to-many link between a Batch and a Department within the same College."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(Batch, on_delete=models.CASCADE, related_name="batch_departments")
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="department_batches")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["department__name"]
        constraints = [
            models.UniqueConstraint(fields=["batch", "department"], name="uniq_batch_department"),
        ]
        indexes = [
            models.Index(fields=["department", "batch"]),
        ]

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.batch_id and self.department_id and self.batch.college_id != self.department.college_id:
            raise ValidationError("Department must belong to the same college as the batch.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.batch.code} <-> {self.department.code}"


class CollegeAdminProfile(models.Model):
    """Links a College Admin user strictly to one College."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="college_admin_profile",
    )
    college = models.ForeignKey(College, on_delete=models.PROTECT, related_name="college_admins")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["college"]),
        ]

    def __str__(self):
        return f"{self.user.full_name} -> {self.college.code}"


class TutorBatchAssignment(models.Model):
    """Many-to-many assignment between Tutors and Batches with revocation history."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tutor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="tutor_batch_assignments",
    )
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="tutor_assignments")
    is_active = models.BooleanField(default=True, db_index=True)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="assigned_tutor_batches",
    )
    assigned_at = models.DateTimeField(default=timezone.now)
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tutor", "batch"], name="uniq_tutor_batch_assignment"),
        ]
        indexes = [
            models.Index(fields=["tutor", "is_active"]),
            models.Index(fields=["batch", "is_active"]),
        ]

    def __str__(self):
        state = "ACTIVE" if self.is_active else "REVOKED"
        return f"{self.tutor.email} -> {self.batch.code} ({state})"
