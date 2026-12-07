import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.organisations.models import Batch
from apps.students.credentials import normalize_registration_number


class StudentProfile(models.Model):
    """Student academic identity permanently linked to one active Batch."""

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
    registration_number = models.CharField(max_length=64, unique=True, db_index=True)
    mobile_number = models.CharField(max_length=24, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["registration_number"]
        indexes = [
            models.Index(fields=["batch", "created_at"]),
        ]

    def save(self, *args, **kwargs):
        self.registration_number = normalize_registration_number(self.registration_number)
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
