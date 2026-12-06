import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.organisations.models import Batch
from apps.students.models import StudentProfile


class Project(models.Model):
    """Individual project definition created by a Tutor."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=255)
    description = models.TextField()
    instructions = models.TextField()
    reference_url = models.URLField(max_length=500, blank=True, default="")
    due_date = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_projects")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class ProjectBatchAssignment(models.Model):
    """Tracks batch-wide project assignment metadata for history and aggregated progress monitoring."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="batch_assignments")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="project_batch_assignments")
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="project_batch_assignments_made"
    )
    due_date = models.DateTimeField(null=True, blank=True)
    assigned_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-assigned_at"]
        constraints = [
            models.UniqueConstraint(fields=["project", "batch"], name="uniq_project_batch_assignment"),
        ]
        indexes = [
            models.Index(fields=["batch", "assigned_at"]),
        ]


class ProjectAssignment(models.Model):
    """Assigns a Project to an individual Student (directly or via batch assignment)."""

    class Scope(models.TextChoices):
        INDIVIDUAL = "INDIVIDUAL", "Individual Student"
        BATCH = "BATCH", "Entire Batch"

    class Status(models.TextChoices):
        ASSIGNED = "ASSIGNED", "Assigned"
        SUBMITTED = "SUBMITTED", "Submitted"
        UNDER_REVIEW = "UNDER_REVIEW", "Under Review"
        CHANGES_REQUESTED = "CHANGES_REQUESTED", "Changes Requested"
        RESUBMITTED = "RESUBMITTED", "Resubmitted"
        APPROVED = "APPROVED", "Approved"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="assignments")
    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT, related_name="project_assignments")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="project_assignments")
    assignment_scope = models.CharField(
        max_length=16, choices=Scope.choices, default=Scope.INDIVIDUAL, db_index=True
    )
    batch_assignment = models.ForeignKey(
        ProjectBatchAssignment,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="student_assignments",
    )
    due_date = models.DateTimeField(null=True, blank=True)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="project_assignments_made"
    )
    assigned_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.ASSIGNED, db_index=True)

    class Meta:
        ordering = ["-assigned_at"]
        constraints = [
            models.UniqueConstraint(fields=["project", "student"], name="uniq_project_student_assignment"),
        ]
        indexes = [
            models.Index(fields=["batch", "status"]),
            models.Index(fields=["student", "status"]),
        ]


class ProjectSubmission(models.Model):
    """Immutable per-attempt submission record for a ProjectAssignment."""

    class Status(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted"
        UNDER_REVIEW = "UNDER_REVIEW", "Under Review"
        CHANGES_REQUESTED = "CHANGES_REQUESTED", "Changes Requested"
        APPROVED = "APPROVED", "Approved"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    assignment = models.ForeignKey(ProjectAssignment, on_delete=models.PROTECT, related_name="submissions")
    attempt_number = models.PositiveIntegerField()
    github_url = models.URLField(max_length=500, blank=True, default="")
    live_url = models.URLField(max_length=500, blank=True, default="")
    description = models.TextField()
    attachment = models.FileField(upload_to="project_attachments/%Y/%m/", null=True, blank=True)
    submitted_at = models.DateTimeField(default=timezone.now)

    status = models.CharField(max_length=24, choices=Status.choices, default=Status.SUBMITTED, db_index=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_project_submissions",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    tutor_feedback = models.TextField(blank=True, default="")

    locked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="locked_project_submissions",
    )
    locked_at = models.DateTimeField(null=True, blank=True)
    lock_expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-attempt_number"]
        constraints = [
            models.UniqueConstraint(fields=["assignment", "attempt_number"], name="uniq_project_attempt_number"),
        ]


class ProjectReviewHistory(models.Model):
    """Immutable review log for project submissions."""

    class EventType(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted"
        RESUBMITTED = "RESUBMITTED", "Resubmitted"
        UNDER_REVIEW = "UNDER_REVIEW", "Under Review"
        APPROVED = "APPROVED", "Approved"
        CHANGES_REQUESTED = "CHANGES_REQUESTED", "Changes Requested"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    submission = models.ForeignKey(ProjectSubmission, on_delete=models.PROTECT, related_name="review_history")
    event_type = models.CharField(max_length=24, choices=EventType.choices)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="project_review_events")
    feedback = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
