from django.db import transaction
from rest_framework import serializers

from apps.accounts.models import User
from apps.accounts.serializers import validate_initial_password_pair
from apps.accounts.utils import extract_latest_invitation_meta
from apps.organisations.models import Batch, College, CollegeAdminProfile, Department, TutorBatchAssignment


class CollegeSerializer(serializers.ModelSerializer):
    departments_count = serializers.IntegerField(read_only=True, default=0)
    batches_count = serializers.IntegerField(read_only=True, default=0)
    students_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = College
        fields = [
            "id",
            "name",
            "code",
            "is_active",
            "departments_count",
            "batches_count",
            "students_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_code(self, value: str) -> str:
        normalized = value.strip().upper()
        qs = College.objects.filter(code=normalized)
        if self.instance:
            qs = qs.exclude(id=self.instance.id)
        if qs.exists():
            raise serializers.ValidationError("A college with this code already exists.")
        return normalized


class DepartmentSerializer(serializers.ModelSerializer):
    college_name = serializers.CharField(source="college.name", read_only=True)
    college_code = serializers.CharField(source="college.code", read_only=True)
    batches_count = serializers.IntegerField(read_only=True, default=0)
    students_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Department
        fields = [
            "id",
            "college",
            "college_name",
            "college_code",
            "name",
            "code",
            "is_active",
            "batches_count",
            "students_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, attrs):
        college = attrs.get("college") or (self.instance.college if self.instance else None)
        code = (attrs.get("code") or (self.instance.code if self.instance else "")).strip().upper()
        attrs["code"] = code

        if self.instance and "college" in attrs and attrs["college"].id != self.instance.college_id:
            if self.instance.batches.exists():
                raise serializers.ValidationError(
                    {"college": "Department cannot be moved to another college once batches or academic records exist."}
                )

        if college and code:
            qs = Department.objects.filter(college=college, code=code)
            if self.instance:
                qs = qs.exclude(id=self.instance.id)
            if qs.exists():
                raise serializers.ValidationError(
                    {"code": "A department with this code already exists in the selected college."}
                )
        return attrs


class TutorSummarySerializer(serializers.Serializer):
    id = serializers.UUIDField(source="tutor.id")
    full_name = serializers.CharField(source="tutor.full_name")
    email = serializers.EmailField(source="tutor.email")
    is_active_user = serializers.BooleanField(source="tutor.is_active")
    assigned_at = serializers.DateTimeField()


class BatchSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True)
    department_code = serializers.CharField(source="department.code", read_only=True)
    college_id = serializers.UUIDField(source="department.college_id", read_only=True)
    college_name = serializers.CharField(source="department.college.name", read_only=True)
    activated_by_name = serializers.CharField(source="activated_by.full_name", read_only=True, default=None)
    students_count = serializers.IntegerField(read_only=True, default=0)
    tutors_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Batch
        fields = [
            "id",
            "department",
            "department_name",
            "department_code",
            "college_id",
            "college_name",
            "name",
            "code",
            "timezone",
            "lifecycle_status",
            "planned_start_date",
            "actual_start_date",
            "duration_days",
            "end_date",
            "activated_by",
            "activated_by_name",
            "activated_at",
            "completed_at",
            "cancelled_at",
            "is_active",
            "students_count",
            "tutors_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "code",
            "lifecycle_status",
            "actual_start_date",
            "end_date",
            "is_active",
            "activated_by",
            "activated_at",
            "completed_at",
            "cancelled_at",
            "created_at",
            "updated_at",
        ]

    def validate_duration_days(self, value):
        if value is not None and (value < 1 or value > 3650):
            raise serializers.ValidationError("Duration must be between 1 and 3650 days.")
        return value

    def validate(self, attrs):
        from datetime import timedelta

        if self.instance:
            is_locked = (
                self.instance.lifecycle_status in (Batch.LifecycleStatus.COMPLETED, Batch.LifecycleStatus.CANCELLED)
                or self.instance.activated_at is not None
                or self.instance.activated_by_id is not None
                or (
                    self.instance.lifecycle_status == Batch.LifecycleStatus.ACTIVE
                    and (
                        self.instance.actual_start_date is not None
                        or self.instance.planned_start_date is not None
                        or self.instance.duration_days is not None
                    )
                )
            )
            if is_locked:
                raise serializers.ValidationError(
                    "This batch has already been opened or closed and its details are locked."
                )

        planned_start = attrs.get(
            "planned_start_date",
            self.instance.planned_start_date if self.instance else None,
        )
        duration = attrs.get(
            "duration_days",
            self.instance.duration_days if self.instance else None,
        )

        if "planned_start_date" in attrs or "duration_days" in attrs:
            if planned_start is not None and duration is not None:
                attrs["end_date"] = planned_start + timedelta(days=duration - 1)
            elif planned_start is None:
                attrs["end_date"] = None
        return attrs

    def validate_department(self, dept: Department) -> Department:
        if self.instance and dept.id != self.instance.department_id:
            if self.instance.students.exists() or self.instance.course_assignments.exists():
                raise serializers.ValidationError(
                    "Cannot move batch to another department after students or courses are assigned."
                )
        return dept


class CollegeAdminAccountSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email")
    full_name = serializers.CharField(source="user.full_name")
    is_active = serializers.BooleanField(source="user.is_active", default=True)
    onboarding_status = serializers.CharField(source="user.onboarding_status", read_only=True)
    must_change_password = serializers.BooleanField(source="user.must_change_password", read_only=True)
    password = serializers.CharField(write_only=True, trim_whitespace=False, required=False)
    confirm_password = serializers.CharField(write_only=True, trim_whitespace=False, required=False)
    college_name = serializers.CharField(source="college.name", read_only=True)
    college_code = serializers.CharField(source="college.code", read_only=True)
    invitation_email_sent = serializers.SerializerMethodField()
    invitation_delivery_status = serializers.SerializerMethodField()
    invitation_delivery_stage = serializers.SerializerMethodField()
    invitation_next_retry_at = serializers.SerializerMethodField()
    invitation_attempt_count = serializers.SerializerMethodField()
    invitation_last_error = serializers.SerializerMethodField()
    invitation_sent_at = serializers.SerializerMethodField()

    class Meta:
        model = CollegeAdminProfile
        fields = [
            "id",
            "user_id",
            "email",
            "full_name",
            "is_active",
            "onboarding_status",
            "must_change_password",
            "password",
            "confirm_password",
            "college",
            "college_name",
            "college_code",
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
        read_only_fields = ["id", "user_id", "onboarding_status", "must_change_password", "created_at", "updated_at"]

    def get_invitation_email_sent(self, obj):
        return extract_latest_invitation_meta(obj.user)["invitation_email_sent"]

    def get_invitation_delivery_status(self, obj):
        return extract_latest_invitation_meta(obj.user)["invitation_delivery_status"]

    def get_invitation_delivery_stage(self, obj):
        return extract_latest_invitation_meta(obj.user)["invitation_delivery_stage"]

    def get_invitation_next_retry_at(self, obj):
        return extract_latest_invitation_meta(obj.user)["invitation_next_retry_at"]

    def get_invitation_attempt_count(self, obj):
        return extract_latest_invitation_meta(obj.user)["invitation_attempt_count"]

    def get_invitation_last_error(self, obj):
        return extract_latest_invitation_meta(obj.user)["invitation_last_error"]

    def get_invitation_sent_at(self, obj):
        return extract_latest_invitation_meta(obj.user)["invitation_sent_at"]

    def validate_email(self, value):
        normalized = value.strip().lower()
        qs = User.objects.filter(email=normalized)
        if self.instance:
            qs = qs.exclude(id=self.instance.user_id)
        if qs.exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return normalized

    def validate(self, attrs):
        if not self.instance:
            user_data = attrs.get("user", {})
            validate_initial_password_pair(
                attrs,
                email=user_data.get("email", ""),
                full_name=user_data.get("full_name", ""),
            )
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        user_data = validated_data.pop("user")
        password = validated_data.pop("password")
        validated_data.pop("confirm_password", None)
        college = validated_data["college"]
        user = User.objects.create_user(
            email=user_data["email"],
            full_name=user_data["full_name"],
            role=User.Role.COLLEGE_ADMIN,
            password=password,
            is_active=True,
            must_change_password=False,
            onboarding_status=User.OnboardingStatus.ACTIVE,
        )
        profile = CollegeAdminProfile.objects.create(user=user, college=college)
        return profile

    @transaction.atomic
    def update(self, instance, validated_data):
        validated_data.pop("password", None)
        validated_data.pop("confirm_password", None)
        user_data = validated_data.pop("user", {})
        user = instance.user
        if "email" in user_data:
            user.email = user_data["email"]
        if "full_name" in user_data:
            user.full_name = user_data["full_name"].strip()
        if "is_active" in user_data:
            user.is_active = user_data["is_active"]
        user.save()

        if "college" in validated_data:
            instance.college = validated_data["college"]
            instance.save(update_fields=["college", "updated_at"])
        return instance
