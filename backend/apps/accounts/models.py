import hashlib
import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class UserManager(BaseUserManager):
    """Custom manager using email for staff login and registration number for students."""

    def create_user(self, email=None, full_name="", role="", password=None, **extra_fields):
        if not full_name or not str(full_name).strip():
            raise ValueError("Full name is required.")
        if not role:
            raise ValueError("Role is required.")

        raw_email = (email or "").strip()
        if role == User.Role.STUDENT:
            normalized_email = self.normalize_email(raw_email).strip().lower() if raw_email else None
        else:
            if not raw_email:
                raise ValueError("An email address is required for staff accounts.")
            normalized_email = self.normalize_email(raw_email).strip().lower()

        if "onboarding_status" not in extra_fields:
            if extra_fields.get("is_active") is False and not password:
                extra_fields["onboarding_status"] = User.OnboardingStatus.PENDING_REGISTRATION
            elif extra_fields.get("is_active") is False:
                extra_fields["onboarding_status"] = User.OnboardingStatus.SUSPENDED
            else:
                extra_fields["onboarding_status"] = User.OnboardingStatus.ACTIVE

        user = self.model(
            email=normalized_email,
            full_name=str(full_name).strip(),
            role=role,
            **extra_fields,
        )
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, email, full_name="Platform Superuser", password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        extra_fields.setdefault("must_change_password", False)
        extra_fields.setdefault("onboarding_status", User.OnboardingStatus.ACTIVE)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        return self.create_user(
            email=email,
            full_name=full_name,
            role=User.Role.SUPERUSER,
            password=password,
            **extra_fields,
        )


class User(AbstractBaseUser, PermissionsMixin):
    """Unified custom user model for all four CSL platform roles."""

    class Role(models.TextChoices):
        SUPERUSER = "SUPERUSER", "Superuser"
        TUTOR = "TUTOR", "Tutor"
        COLLEGE_ADMIN = "COLLEGE_ADMIN", "College Admin"
        STUDENT = "STUDENT", "Student"

    class OnboardingStatus(models.TextChoices):
        PENDING_REGISTRATION = "PENDING_REGISTRATION", "Pending Registration"
        INVITATION_SENT = "INVITATION_SENT", "Invitation Sent"
        ACTIVE = "ACTIVE", "Active"
        SUSPENDED = "SUSPENDED", "Suspended"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True, max_length=255, null=True, blank=True, db_index=True)
    full_name = models.CharField(max_length=150)
    role = models.CharField(max_length=20, choices=Role.choices, db_index=True)
    onboarding_status = models.CharField(
        max_length=24, choices=OnboardingStatus.choices, default=OnboardingStatus.ACTIVE, db_index=True
    )
    is_active = models.BooleanField(default=True, db_index=True)
    is_staff = models.BooleanField(default=False)
    must_change_password = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                check=Q(role="STUDENT") | (Q(email__isnull=False) & ~Q(email="")),
                name="chk_staff_requires_email",
            ),
        ]
        indexes = [
            models.Index(fields=["role", "is_active"]),
        ]

    def save(self, *args, **kwargs):
        if self.email is not None:
            cleaned = self.email.strip().lower()
            self.email = cleaned if cleaned else None
        if self.role != User.Role.STUDENT and not self.email:
            raise ValidationError("An email address is required for non-student accounts.")
        super().save(*args, **kwargs)

    def __str__(self):
        ident = self.email or f"id:{self.id}"
        return f"{self.full_name} ({ident} - {self.role})"


class PasswordSetupToken(models.Model):
    """Hashed one-time token for account password setup invitations and resets."""

    class Purpose(models.TextChoices):
        SETUP = "SETUP", "Account Setup"
        RESET = "RESET", "Password Reset"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="setup_tokens")
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    purpose = models.CharField(max_length=10, choices=Purpose.choices, default=Purpose.SETUP)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["user", "purpose", "used_at"]),
        ]

    @staticmethod
    def hash_token(raw_token: str) -> str:
        return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    @classmethod
    def issue_for_user(cls, user: User, purpose: str = Purpose.SETUP, valid_hours: int = 48):
        """Invalidate prior unused tokens for the user and issue a fresh hashed token."""
        now = timezone.now()
        cls.objects.filter(user=user, used_at__isnull=True).update(used_at=now)
        raw_token = secrets.token_urlsafe(32)
        obj = cls.objects.create(
            user=user,
            token_hash=cls.hash_token(raw_token),
            purpose=purpose,
            expires_at=now + timedelta(hours=valid_hours),
        )
        setup_url = f"{settings.FRONTEND_BASE_URL}/setup-password?uid={user.id}&token={raw_token}"
        return obj, raw_token, setup_url


class InvitationOutbox(models.Model):
    """Durable PostgreSQL-backed outbox for non-blocking account invitation email delivery."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        PROCESSING = "PROCESSING", "Processing"
        SENT = "SENT", "Sent"
        FAILED = "FAILED", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="invitation_outbox_entries")
    token = models.ForeignKey(
        PasswordSetupToken,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="outbox_entries",
    )
    purpose = models.CharField(
        max_length=10,
        choices=PasswordSetupToken.Purpose.choices,
        default=PasswordSetupToken.Purpose.SETUP,
    )
    subject = models.CharField(max_length=255)
    body_prefix = models.TextField()
    valid_hours = models.PositiveSmallIntegerField(default=48)

    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=5)
    next_retry_at = models.DateTimeField(null=True, blank=True, db_index=True)
    locked_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=255, blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "next_retry_at", "created_at"]),
            models.Index(fields=["user", "created_at"]),
        ]

    def __str__(self):
        return f"InvitationOutbox({self.user_id}, {self.purpose}, {self.status})"


class Notification(models.Model):
    """Persistent role-scoped notifications for batch readiness, problem imports, and lifecycle events."""

    class Type(models.TextChoices):
        PROBLEM_IMPORT_REQUIRED = "PROBLEM_IMPORT_REQUIRED", "Problem Import Required"
        BATCH_READY_FOR_ACTIVATION = "BATCH_READY_FOR_ACTIVATION", "Batch Ready for Activation"
        BATCH_ACTIVATED = "BATCH_ACTIVATED", "Batch Activated"
        BATCH_COMPLETED = "BATCH_COMPLETED", "Batch Completed"
        PROJECT_ASSIGNED = "PROJECT_ASSIGNED", "Project Assigned"
        INFO = "INFO", "Information"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    recipient = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notifications")
    notification_type = models.CharField(max_length=40, choices=Type.choices, default=Type.INFO, db_index=True)
    title = models.CharField(max_length=200)
    message = models.TextField()
    batch = models.ForeignKey(
        "organisations.Batch",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="notifications",
    )
    metadata = models.JSONField(default=dict, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["recipient", "is_read", "created_at"]),
        ]

    def __str__(self):
        return f"Notification({self.recipient_id}, {self.notification_type}, read={self.is_read})"
