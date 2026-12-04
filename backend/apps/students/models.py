import uuid

from django.conf import settings
from django.db import models

from apps.organisations.models import Batch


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
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["registration_number"]
        indexes = [
            models.Index(fields=["batch", "created_at"]),
        ]

    def save(self, *args, **kwargs):
        self.registration_number = self.registration_number.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.user.full_name} ({self.registration_number})"
