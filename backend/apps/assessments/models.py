import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.organisations.models import Batch
from apps.students.models import StudentProfile


class Assessment(models.Model):
    """Assessment metadata record maintained per Batch by assigned Tutors."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="assessments")
    title = models.CharField(max_length=200)
    assessment_date = models.DateField(db_index=True)
    maximum_marks = models.DecimalField(max_digits=7, decimal_places=2)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_assessments",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-assessment_date", "-created_at"]
        constraints = [
            models.CheckConstraint(check=Q(maximum_marks__gt=0), name="chk_assessment_max_marks_gt_0"),
        ]
        indexes = [
            models.Index(fields=["batch", "assessment_date"]),
        ]

    def __str__(self):
        return f"{self.batch.code}: {self.title} ({self.assessment_date})"


class AssessmentResult(models.Model):
    """Individual student marks obtained for an Assessment."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name="results")
    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT, related_name="assessment_results")
    marks_obtained = models.DecimalField(max_digits=7, decimal_places=2)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="recorded_assessment_results",
    )
    recorded_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["student__registration_number"]
        constraints = [
            models.UniqueConstraint(fields=["assessment", "student"], name="uniq_assessment_student_result"),
            models.CheckConstraint(check=Q(marks_obtained__gte=0), name="chk_assessment_marks_non_negative"),
        ]
        indexes = [
            models.Index(fields=["student", "assessment"]),
        ]

    def __str__(self):
        return f"{self.assessment.title} - {self.student.registration_number}: {self.marks_obtained}"


class AssessmentResultHistory(models.Model):
    """Immutable audit trail of every assessment mark creation and modification."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    result = models.ForeignKey(AssessmentResult, on_delete=models.CASCADE, related_name="history")
    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name="result_history")
    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT, related_name="assessment_result_history")
    previous_marks = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    new_marks = models.DecimalField(max_digits=7, decimal_places=2)
    modified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="modified_assessment_histories",
    )
    reason = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["assessment", "student"]),
        ]
