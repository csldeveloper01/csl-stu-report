from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from apps.accounts.models import PasswordSetupToken, User
from apps.organisations.models import Batch, TutorBatchAssignment


class TutorBatchSummarySerializer(serializers.ModelSerializer):
    batch_id = serializers.UUIDField(source="batch.id", read_only=True)
    batch_name = serializers.CharField(source="batch.name", read_only=True)
    batch_code = serializers.CharField(source="batch.code", read_only=True)
    department_name = serializers.CharField(source="batch.department.name", read_only=True)
    college_name = serializers.CharField(source="batch.department.college.name", read_only=True)

    class Meta:
        model = TutorBatchAssignment
        fields = ["batch_id", "batch_name", "batch_code", "department_name", "college_name", "assigned_at"]


class TutorAdminSerializer(serializers.ModelSerializer):
    assigned_batches = serializers.SerializerMethodField()
    batch_ids = serializers.ListField(
        child=serializers.UUIDField(), write_only=True, required=False, default=list
    )
    setup_url = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "full_name",
            "is_active",
            "must_change_password",
            "assigned_batches",
            "batch_ids",
            "setup_url",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "must_change_password", "created_at", "updated_at"]

    def get_setup_url(self, obj):
        return getattr(obj, "_setup_url", None)

    def get_assigned_batches(self, obj):
        active = [a for a in obj.tutor_batch_assignments.all() if a.is_active]
        return TutorBatchSummarySerializer(active, many=True).data

    def validate_email(self, value: str) -> str:
        normalized = value.strip().lower()
        qs = User.objects.filter(email=normalized)
        if self.instance:
            qs = qs.exclude(id=self.instance.id)
        if qs.exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return normalized

    @transaction.atomic
    def create(self, validated_data):
        batch_ids = validated_data.pop("batch_ids", [])
        request = self.context.get("request")
        tutor = User.objects.create_user(
            email=validated_data["email"],
            full_name=validated_data["full_name"],
            role=User.Role.TUTOR,
            is_active=validated_data.get("is_active", True),
            must_change_password=True,
        )
        if batch_ids:
            batches = list(Batch.objects.filter(id__in=batch_ids, is_active=True))
            now = timezone.now()
            for b in batches:
                TutorBatchAssignment.objects.create(
                    tutor=tutor,
                    batch=b,
                    is_active=True,
                    assigned_by=request.user if request else tutor,
                    assigned_at=now,
                )

        _, _, setup_url = PasswordSetupToken.issue_for_user(tutor, purpose=PasswordSetupToken.Purpose.SETUP)
        tutor._setup_url = setup_url
        send_mail(
            subject="CSL Platform — Tutor Account Invitation",
            message=(
                f"Hello {tutor.full_name},\n\n"
                f"Your CSL Tutor account has been created.\n"
                f"Set your password here: {setup_url}\n"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[tutor.email],
            fail_silently=True,
        )
        return tutor

    @transaction.atomic
    def update(self, instance, validated_data):
        validated_data.pop("batch_ids", None)
        if "email" in validated_data:
            instance.email = validated_data["email"]
        if "full_name" in validated_data:
            instance.full_name = validated_data["full_name"].strip()
        if "is_active" in validated_data:
            instance.is_active = validated_data["is_active"]
        instance.save()
        return instance
