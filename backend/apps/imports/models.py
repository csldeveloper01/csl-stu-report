import uuid

from django.conf import settings
from django.db import models

from apps.organisations.models import Batch, College, Department
from apps.students.models import StudentProfile


class ImportJob(models.Model):
    """Tracks multi-stage CSV/XLSX student import jobs."""

    class FileType(models.TextChoices):
        CSV = "CSV", "CSV"
        XLSX = "XLSX", "XLSX"

    class Status(models.TextChoices):
        PARSED = "PARSED", "Parsed"
        VALIDATED = "VALIDATED", "Validated"
        PROCESSING = "PROCESSING", "Processing"
        COMPLETED = "COMPLETED", "Completed"
        PARTIAL = "PARTIAL", "Completed with Errors"
        FAILED = "FAILED", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="import_jobs")
    original_filename = models.CharField(max_length=255)
    file_type = models.CharField(max_length=8, choices=FileType.choices)
    uploaded_file = models.FileField(upload_to="imports/%Y/%m/")
    detected_encoding = models.CharField(max_length=32, blank=True, default="")
    detected_delimiter = models.CharField(max_length=8, blank=True, default=",")
    available_sheets = models.JSONField(default=list, blank=True)
    selected_sheet = models.CharField(max_length=128, blank=True, default="")
    headers = models.JSONField(default=list, blank=True)
    column_mapping = models.JSONField(default=dict, blank=True)

    college = models.ForeignKey(College, on_delete=models.PROTECT, null=True, blank=True)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, null=True, blank=True)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, null=True, blank=True)
    new_batch_name = models.CharField(max_length=200, blank=True, default="")

    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PARSED, db_index=True)
    total_rows = models.PositiveIntegerField(default=0)
    valid_rows = models.PositiveIntegerField(default=0)
    created_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    skipped_count = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    processing_started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-created_at"]


class ImportRow(models.Model):
    """Per-row validation and execution outcome within an ImportJob."""

    class Status(models.TextChoices):
        PARSED = "PARSED", "Parsed"
        VALID = "VALID", "Valid"
        INVALID = "INVALID", "Invalid"
        DUPLICATE = "DUPLICATE", "Duplicate"
        CREATED = "CREATED", "Created"
        SKIPPED = "SKIPPED", "Skipped"
        FAILED = "FAILED", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.ForeignKey(ImportJob, on_delete=models.CASCADE, related_name="rows")
    row_number = models.PositiveIntegerField()
    raw_data = models.JSONField(default=dict)
    full_name = models.CharField(max_length=150, blank=True, default="")
    registration_number = models.CharField(max_length=64, blank=True, default="")
    email = models.CharField(max_length=255, blank=True, default="")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PARSED, db_index=True)
    error_message = models.TextField(blank=True, default="")
    created_student = models.ForeignKey(StudentProfile, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ["row_number"]
        indexes = [
            models.Index(fields=["job", "status"]),
        ]
