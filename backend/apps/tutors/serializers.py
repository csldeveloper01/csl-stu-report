from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from apps.accounts.models import User
from apps.accounts.serializers import validate_initial_password_pair
from apps.accounts.utils import extract_latest_invitation_meta
from apps.organisations.models import Batch, TutorBatchAssignment


class TutorBatchSummarySerializer(serializers.ModelSerializer):
    batch_id = serializers.UUIDField(source="batch.id", read_only=True)
    batch_name = serializers.CharField(source="batch.name", read_only=True)
    batch_code = serializers.CharField(source="batch.code", read_only=True)
    department_name = serializers.SerializerMethodField()
    college_name = serializers.CharField(source="batch.college.name", read_only=True)

    class Meta:
        model = TutorBatchAssignment
        fields = ["batch_id", "batch_name", "batch_code", "department_name", "college_name", "assigned_at"]

    def get_department_name(self, obj: TutorBatchAssignment) -> str:
        return ", ".join(d.name for d in obj.batch.departments.all())


class TutorAdminSerializer(serializers.ModelSerializer):
    assigned_batches = serializers.SerializerMethodField()
    batch_ids = serializers.ListField(
        child=serializers.UUIDField(), write_only=True, required=False, default=list
    )
    password = serializers.CharField(write_only=True, trim_whitespace=False, required=False)
    confirm_password = serializers.CharField(write_only=True, trim_whitespace=False, required=False)
    invitation_email_sent = serializers.SerializerMethodField()
    invitation_delivery_status = serializers.SerializerMethodField()
    invitation_delivery_stage = serializers.SerializerMethodField()
    invitation_next_retry_at = serializers.SerializerMethodField()
    invitation_attempt_count = serializers.SerializerMethodField()
    invitation_last_error = serializers.SerializerMethodField()
    invitation_sent_at = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "full_name",
            "is_active",
            "onboarding_status",
            "must_change_password",
            "password",
            "confirm_password",
            "assigned_batches",
            "batch_ids",
            "invitation_email_sent",
            "invitation_delivery_status",
            "invitation_delivery_stage",
            "invitation_next_retry_at",
            "invitation_attempt_count",
            "invitation_last_error",
            "invitation_sent_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "onboarding_status", "must_change_password", "created_at", "updated_at"]

    def get_invitation_email_sent(self, obj):
        return extract_latest_invitation_meta(obj)["invitation_email_sent"]

    def get_invitation_delivery_status(self, obj):
        return extract_latest_invitation_meta(obj)["invitation_delivery_status"]

    def get_invitation_delivery_stage(self, obj):
        return extract_latest_invitation_meta(obj)["invitation_delivery_stage"]

    def get_invitation_next_retry_at(self, obj):
        return extract_latest_invitation_meta(obj)["invitation_next_retry_at"]

    def get_invitation_attempt_count(self, obj):
        return extract_latest_invitation_meta(obj)["invitation_attempt_count"]

    def get_invitation_last_error(self, obj):
        return extract_latest_invitation_meta(obj)["invitation_last_error"]

    def get_invitation_sent_at(self, obj):
        return extract_latest_invitation_meta(obj)["invitation_sent_at"]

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

    def validate(self, attrs):
        if not self.instance:
            validate_initial_password_pair(
                attrs,
                email=attrs.get("email", ""),
                full_name=attrs.get("full_name", ""),
            )
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        batch_ids = validated_data.pop("batch_ids", [])
        password = validated_data.pop("password")
        validated_data.pop("confirm_password", None)
        request = self.context.get("request")
        tutor = User.objects.create_user(
            email=validated_data["email"],
            full_name=validated_data["full_name"],
            role=User.Role.TUTOR,
            password=password,
            is_active=True,
            must_change_password=False,
            onboarding_status=User.OnboardingStatus.ACTIVE,
        )
        if batch_ids:
            batches = list(
                Batch.objects.filter(id__in=batch_ids).exclude(
                    lifecycle_status__in=[Batch.LifecycleStatus.CANCELLED, Batch.LifecycleStatus.COMPLETED]
                )
            )
            if len(batches) != len(set(str(x) for x in batch_ids)):
                raise serializers.ValidationError({"batch_ids": "One or more selected batches are invalid, completed, or cancelled."})
            now = timezone.now()
            for b in batches:
                TutorBatchAssignment.objects.create(
                    tutor=tutor,
                    batch=b,
                    is_active=True,
                    assigned_by=request.user if request else tutor,
                    assigned_at=now,
                )

        return tutor

    @transaction.atomic
    def update(self, instance, validated_data):
        validated_data.pop("batch_ids", None)
        validated_data.pop("password", None)
        validated_data.pop("confirm_password", None)
        if "email" in validated_data:
            instance.email = validated_data["email"]
        if "full_name" in validated_data:
            instance.full_name = validated_data["full_name"].strip()
        if "is_active" in validated_data:
            instance.is_active = validated_data["is_active"]
        instance.save()
        return instance
