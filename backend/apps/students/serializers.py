from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from rest_framework import serializers

from apps.accounts.models import PasswordSetupToken, User
from apps.organisations.models import Batch
from apps.students.models import StudentProfile


class StudentAdminSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email")
    full_name = serializers.CharField(source="user.full_name")
    is_active = serializers.BooleanField(source="user.is_active", default=True)
    must_change_password = serializers.BooleanField(source="user.must_change_password", read_only=True)
    batch_name = serializers.CharField(source="batch.name", read_only=True)
    batch_code = serializers.CharField(source="batch.code", read_only=True)
    department_id = serializers.UUIDField(source="batch.department_id", read_only=True)
    department_name = serializers.CharField(source="batch.department.name", read_only=True)
    college_id = serializers.UUIDField(source="batch.department.college_id", read_only=True)
    college_name = serializers.CharField(source="batch.department.college.name", read_only=True)
    setup_url = serializers.SerializerMethodField()

    class Meta:
        model = StudentProfile
        fields = [
            "id",
            "user_id",
            "email",
            "full_name",
            "registration_number",
            "batch",
            "batch_name",
            "batch_code",
            "department_id",
            "department_name",
            "college_id",
            "college_name",
            "is_active",
            "must_change_password",
            "setup_url",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "user_id", "must_change_password", "created_at", "updated_at"]

    def get_setup_url(self, obj):
        return getattr(obj, "_setup_url", None)

    def validate_email(self, value: str) -> str:
        normalized = value.strip().lower()
        qs = User.objects.filter(email=normalized)
        if self.instance:
            qs = qs.exclude(id=self.instance.user_id)
        if qs.exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return normalized

    def validate_registration_number(self, value: str) -> str:
        normalized = value.strip().upper()
        if not normalized:
            raise serializers.ValidationError("Registration number is required.")
        qs = StudentProfile.objects.filter(registration_number=normalized)
        if self.instance:
            qs = qs.exclude(id=self.instance.id)
        if qs.exists():
            raise serializers.ValidationError("A student with this registration number already exists.")
        return normalized

    def validate(self, attrs):
        if self.instance and "batch" in attrs and attrs["batch"].id != self.instance.batch_id:
            raise serializers.ValidationError(
                {
                    "batch": "Student batch allocation is permanent. Use the controlled administrative batch correction workflow if an initial allocation error occurred."
                }
            )
        if not self.instance:
            batch = attrs.get("batch")
            if batch and (not batch.is_active or not batch.department.is_active or not batch.department.college.is_active):
                raise serializers.ValidationError({"batch": "Selected batch or its organisation is inactive."})
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        user_data = validated_data.pop("user")
        batch = validated_data["batch"]
        user = User.objects.create_user(
            email=user_data["email"],
            full_name=user_data["full_name"],
            role=User.Role.STUDENT,
            is_active=user_data.get("is_active", True),
            must_change_password=True,
        )
        profile = StudentProfile.objects.create(
            user=user,
            batch=batch,
            registration_number=validated_data["registration_number"],
        )
        _, _, setup_url = PasswordSetupToken.issue_for_user(user, purpose=PasswordSetupToken.Purpose.SETUP)
        profile._setup_url = setup_url
        send_mail(
            subject="CSL Platform — Student Account Setup",
            message=(
                f"Hello {user.full_name},\n\n"
                f"Your CSL student account ({profile.registration_number}) for batch {batch.name} is ready.\n"
                f"Set your password here: {setup_url}\n"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=True,
        )
        return profile

    @transaction.atomic
    def update(self, instance, validated_data):
        user_data = validated_data.pop("user", {})
        user = instance.user
        if "email" in user_data:
            user.email = user_data["email"]
        if "full_name" in user_data:
            user.full_name = user_data["full_name"].strip()
        if "is_active" in user_data:
            user.is_active = user_data["is_active"]
        user.save()

        if "registration_number" in validated_data:
            instance.registration_number = validated_data["registration_number"]
            instance.save(update_fields=["registration_number", "updated_at"])
        return instance


class ControlledBatchCorrectionSerializer(serializers.Serializer):
    batch_id = serializers.UUIDField()
    reason = serializers.CharField(min_length=10, max_length=500)
    confirm_correction = serializers.BooleanField()

    def validate_confirm_correction(self, value):
        if value is not True:
            raise serializers.ValidationError("Explicit confirmation (confirm_correction=true) is required.")
        return value

    def validate_batch_id(self, value):
        try:
            batch = Batch.objects.select_related("department__college").get(id=value, is_active=True)
        except Batch.DoesNotExist:
            raise serializers.ValidationError("Target batch does not exist or is inactive.")
        return batch
