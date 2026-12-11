import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.organisations.models import Batch, Department
from apps.students.credentials import normalize_registration_number


class StudentProfile(models.Model):
    """Student academic identity permanently linked to one active Batch and their actual Department."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="student_profile",
    )
    batch = models.ForeignKey(
        Batch,
        on_delete=models.PROTECT,
        related_name="students",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="students",
    )
    registration_number = models.CharField(max_length=64, unique=True, db_index=True)
    mobile_number = models.CharField(max_length=24, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["registration_number"]
        indexes = [
            models.Index(fields=["batch", "created_at"]),
            models.Index(fields=["batch", "department"]),
        ]

    def save(self, *args, **kwargs):
        self.registration_number = normalize_registration_number(self.registration_number)
        if self.department_id is None and self.batch_id is not None:
            first_dept = self.batch.departments.order_by("created_at", "name").first()
            if first_dept is not None:
                self.department = first_dept
        if not self._state.adding and self.pk:
            current_batch_id = (
                StudentProfile.objects.filter(pk=self.pk).values_list("batch_id", flat=True).first()
            )
            if current_batch_id is not None and current_batch_id != self.batch_id:
                if not getattr(self, "_allow_controlled_batch_correction", False):
                    raise ValidationError(
                        "Student batch allocation is immutable and cannot be changed through normal updates."
                    )
        try:
            super().save(*args, **kwargs)
        finally:
            self._allow_controlled_batch_correction = False

    def __str__(self):
        return f"{self.user.full_name} ({self.registration_number})"
