import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.organisations.models import Batch
from apps.students.models import StudentProfile


class Course(models.Model):
    """Topic-based curriculum created by a Tutor; locked once assigned to any batch."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=255)
    description = models.TextField()
    learning_objectives = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_courses")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def is_locked(self) -> bool:
        return self.batch_assignments.exists()

    def __str__(self):
        return self.title


class CourseTopic(models.Model):
    """Ordered topic within a Course."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="topics")
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, default="")
    learning_content = models.TextField(blank=True, default="")
    order_index = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order_index", "created_at"]
        indexes = [
            models.Index(fields=["course", "order_index"]),
        ]

    def __str__(self):
        return f"{self.course.title} — {self.title}"


class CourseSubtopic(models.Model):
    """Ordered subtopic belonging to a CourseTopic."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    topic = models.ForeignKey(CourseTopic, on_delete=models.CASCADE, related_name="subtopics")
    title = models.CharField(max_length=255)
    content = models.TextField(blank=True, default="")
    order_index = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order_index", "created_at"]
        indexes = [
            models.Index(fields=["topic", "order_index"]),
        ]


class BatchCourseAssignment(models.Model):
    """Assigns a Course to a Batch and locks the Course structure."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="batch_assignments")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="course_assignments")
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="course_assignments_made"
    )
    assigned_at = models.DateTimeField(default=timezone.now)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["-assigned_at"]
        constraints = [
            models.UniqueConstraint(fields=["course", "batch"], name="uniq_course_batch_assignment"),
        ]
        indexes = [
            models.Index(fields=["batch", "is_active"]),
        ]


class StudentTopicProgress(models.Model):
    """Tracks each student's completion and tutor approval status per assigned topic."""

    class Status(models.TextChoices):
        NOT_STARTED = "NOT_STARTED", "Not Started"
        PENDING_APPROVAL = "PENDING_APPROVAL", "Pending Approval"
        CHANGES_REQUESTED = "CHANGES_REQUESTED", "Changes Requested"
        COMPLETED = "COMPLETED", "Completed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT, related_name="topic_progress")
    assignment = models.ForeignKey(BatchCourseAssignment, on_delete=models.PROTECT, related_name="student_progress")
    topic = models.ForeignKey(CourseTopic, on_delete=models.PROTECT, related_name="student_progress")
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.NOT_STARTED, db_index=True)
    student_notes = models.TextField(blank=True, default="")
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_topic_progress",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    tutor_feedback = models.TextField(blank=True, default="")

    locked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="locked_topic_progress",
    )
    locked_at = models.DateTimeField(null=True, blank=True)
    lock_expires_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["student", "assignment", "topic"], name="uniq_student_assignment_topic"),
        ]
        indexes = [
            models.Index(fields=["assignment", "status"]),
            models.Index(fields=["student", "status"]),
        ]


class TopicReviewHistory(models.Model):
    """Immutable audit trail for topic completion requests and tutor decisions."""

    class EventType(models.TextChoices):
        REQUESTED = "REQUESTED", "Completion Requested"
        RESUBMITTED = "RESUBMITTED", "Resubmitted"
        APPROVED = "APPROVED", "Approved"
        CHANGES_REQUESTED = "CHANGES_REQUESTED", "Changes Requested"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    progress = models.ForeignKey(StudentTopicProgress, on_delete=models.PROTECT, related_name="review_history")
    event_type = models.CharField(max_length=24, choices=EventType.choices)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="topic_review_events")
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class StudentCourseCompletion(models.Model):
    """Tracks course-level completion request and tutor approval for a student's assigned course."""

    class Status(models.TextChoices):
        IN_PROGRESS = "IN_PROGRESS", "In Progress"
        PENDING_TUTOR_APPROVAL = "PENDING_TUTOR_APPROVAL", "Pending Tutor Approval"
        CHANGES_REQUESTED = "CHANGES_REQUESTED", "Changes Requested"
        COMPLETED = "COMPLETED", "Completed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT, related_name="course_completions")
    assignment = models.ForeignKey(BatchCourseAssignment, on_delete=models.PROTECT, related_name="course_completions")
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.IN_PROGRESS, db_index=True)
    student_notes = models.TextField(blank=True, default="")
    submitted_at = models.DateTimeField(null=True, blank=True, db_index=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_course_completions",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approved_course_completions",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    tutor_feedback = models.TextField(blank=True, default="")

    locked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="locked_course_completions",
    )
    locked_at = models.DateTimeField(null=True, blank=True)
    lock_expires_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-submitted_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["student", "assignment"], name="uniq_student_course_completion"),
        ]
        indexes = [
            models.Index(fields=["assignment", "status"]),
            models.Index(fields=["student", "status"]),
        ]


class CourseCompletionHistory(models.Model):
    """Immutable audit trail for course-level completion requests and tutor decisions."""

    class EventType(models.TextChoices):
        REQUESTED = "REQUESTED", "Completion Requested"
        RESUBMITTED = "RESUBMITTED", "Resubmitted"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    completion = models.ForeignKey(StudentCourseCompletion, on_delete=models.PROTECT, related_name="history")
    event_type = models.CharField(max_length=24, choices=EventType.choices)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="course_completion_events")
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class BatchTopicCompletion(models.Model):
    """Tracks batch-wide student topic submission progress and 75%-gated tutor topic approval."""

    class Status(models.TextChoices):
        AWAITING_THRESHOLD = "AWAITING_THRESHOLD", "Awaiting Threshold"
        ELIGIBLE_FOR_APPROVAL = "ELIGIBLE_FOR_APPROVAL", "Eligible for Approval"
        COMPLETED = "COMPLETED", "Completed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    assignment = models.ForeignKey(
        BatchCourseAssignment, on_delete=models.PROTECT, related_name="batch_topic_completions"
    )
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="topic_completions")
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="batch_topic_completions")
    topic = models.ForeignKey(CourseTopic, on_delete=models.PROTECT, related_name="batch_completions")
    status = models.CharField(
        max_length=32, choices=Status.choices, default=Status.AWAITING_THRESHOLD, db_index=True
    )
    submitted_students_count = models.PositiveIntegerField(default=0)
    total_students_count = models.PositiveIntegerField(default=0)
    completion_percentage = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approved_batch_topics",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["topic__order_index", "topic__created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["assignment", "topic"],
                name="uniq_batch_assignment_topic_completion",
            ),
        ]
        indexes = [
            models.Index(fields=["batch", "status"]),
            models.Index(fields=["assignment", "status"]),
        ]


class BatchTopicCompletionHistory(models.Model):
    """Immutable audit trail for batch-level topic threshold & tutor approval events."""

    class EventType(models.TextChoices):
        THRESHOLD_REACHED = "THRESHOLD_REACHED", "75% Threshold Reached"
        APPROVED = "APPROVED", "Marked Complete by Tutor"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch_topic = models.ForeignKey(
        BatchTopicCompletion, on_delete=models.PROTECT, related_name="history"
    )
    event_type = models.CharField(max_length=32, choices=EventType.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="batch_topic_events",
    )
    submitted_students_count = models.PositiveIntegerField(default=0)
    total_students_count = models.PositiveIntegerField(default=0)
    completion_percentage = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
