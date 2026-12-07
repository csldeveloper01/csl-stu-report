from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from rest_framework import serializers

from apps.coding.models import (
    BatchHolidayOverride,
    BatchWorkingSchedule,
    CodingReviewHistory,
    CodingSubmission,
)
from apps.coding.services import validate_platform_url


class CodingReviewHistorySerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.full_name", read_only=True)
    actor_role = serializers.CharField(source="actor.role", read_only=True)

    class Meta:
        model = CodingReviewHistory
        fields = ["id", "event_type", "actor_name", "actor_role", "submission_url", "feedback", "created_at"]


class CodingSubmissionCreateSerializer(serializers.Serializer):
    date = serializers.DateField(required=False)
    platform = serializers.ChoiceField(choices=CodingSubmission.Platform.choices)
    slot_number = serializers.IntegerField(min_value=1, max_value=10)
    problem_title = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    submission_url = serializers.URLField(max_length=500)

    def validate(self, attrs):
        attrs["submission_url"] = validate_platform_url(attrs["platform"], attrs["submission_url"])
        attrs["problem_title"] = (attrs.get("problem_title") or "").strip()
        return attrs


class CodingSubmissionSerializer(serializers.ModelSerializer):
    student_id = serializers.UUIDField(source="student.id", read_only=True)
    student_name = serializers.CharField(source="student.user.full_name", read_only=True)
    student_email = serializers.EmailField(source="student.user.email", read_only=True, allow_null=True)
    student_mobile_number = serializers.CharField(source="student.mobile_number", read_only=True)
    registration_number = serializers.CharField(source="student.registration_number", read_only=True)
    batch_name = serializers.CharField(source="batch.name", read_only=True)
    batch_code = serializers.CharField(source="batch.code", read_only=True)
    problem_title = serializers.SerializerMethodField()
    verified_by_name = serializers.CharField(source="verified_by.full_name", read_only=True, default=None)
    reviewed_by_name = serializers.CharField(source="reviewed_by.full_name", read_only=True, default=None)
    locked_by_name = serializers.CharField(source="locked_by.full_name", read_only=True, default=None)
    review_history = CodingReviewHistorySerializer(many=True, read_only=True)
    effective_status = serializers.SerializerMethodField()
    is_decayed = serializers.SerializerMethodField()
    expires_at = serializers.SerializerMethodField()

    class Meta:
        model = CodingSubmission
        fields = [
            "id",
            "student_id",
            "student_name",
            "student_email",
            "student_mobile_number",
            "registration_number",
            "batch",
            "batch_name",
            "batch_code",
            "date",
            "platform",
            "slot_number",
            "problem_title",
            "submission_url",
            "submitted_at",
            "status",
            "effective_status",
            "is_decayed",
            "expires_at",
            "verified_by",
            "verified_by_name",
            "verified_at",
            "reviewed_by",
            "reviewed_by_name",
            "reviewed_at",
            "tutor_feedback",
            "locked_by",
            "locked_by_name",
            "locked_at",
            "lock_expires_at",
            "review_history",
        ]

    def get_problem_title(self, obj: CodingSubmission) -> str:
        return obj.display_problem_title()

    def _get_now(self):
        now = self.context.get("now_utc")
        return now if now is not None else timezone.now()

    def get_expires_at(self, obj: CodingSubmission):
        if obj.status == CodingSubmission.Status.VERIFIED and obj.verified_at:
            return obj.verified_at + timedelta(days=settings.CODING_DECAY_DAYS)
        return None

    def get_is_decayed(self, obj: CodingSubmission) -> bool:
        exp = self.get_expires_at(obj)
        return bool(exp and self._get_now() >= exp)

    def get_effective_status(self, obj: CodingSubmission) -> str:
        if obj.status == CodingSubmission.Status.VERIFIED and self.get_is_decayed(obj):
            return "DECAYED"
        return obj.status


class CodingReviewDecisionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(
        choices=[CodingSubmission.Status.VERIFIED, CodingSubmission.Status.CHANGES_REQUESTED, "REJECTED"]
    )
    feedback = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs):
        if attrs["decision"] == "REJECTED":
            attrs["decision"] = CodingSubmission.Status.CHANGES_REQUESTED
        if attrs["decision"] == CodingSubmission.Status.CHANGES_REQUESTED and not attrs["feedback"].strip():
            raise serializers.ValidationError({"feedback": "Feedback is required when rejecting or requesting changes."})
        return attrs


class BatchWorkingScheduleSerializer(serializers.ModelSerializer):
    created_by_name = serializers.CharField(source="created_by.full_name", read_only=True)

    class Meta:
        model = BatchWorkingSchedule
        fields = ["id", "batch", "effective_from", "saturday_working", "sunday_working", "created_by_name", "created_at"]
        read_only_fields = ["id", "created_by_name", "created_at"]


class BatchHolidayOverrideSerializer(serializers.ModelSerializer):
    created_by_name = serializers.CharField(source="created_by.full_name", read_only=True)

    class Meta:
        model = BatchHolidayOverride
        fields = ["id", "batch", "date", "is_working", "reason", "created_by_name", "created_at"]
        read_only_fields = ["id", "created_by_name", "created_at"]
