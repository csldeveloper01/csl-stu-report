from django.db import transaction
from rest_framework import serializers

from apps.accounts.models import User
from apps.accounts.utils import extract_latest_invitation_meta
from apps.imports.services import extract_mobile_digits
from apps.organisations.models import Batch, BatchDepartment, Department
from apps.students.credentials import (
    generate_student_initial_password,
    normalize_registration_number,
    validate_student_credential_inputs,
)
from apps.students.models import StudentProfile
from apps.students.services import extract_assigned_courses_for_student


class StudentAdminSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(
        source="user.email", required=False, allow_blank=True, allow_null=True, default=None
    )
    full_name = serializers.CharField(source="user.full_name")
    is_active = serializers.BooleanField(source="user.is_active", default=True)
    onboarding_status = serializers.CharField(source="user.onboarding_status", read_only=True)
    must_change_password = serializers.BooleanField(source="user.must_change_password", read_only=True)
    mobile_number = serializers.CharField(required=False, allow_blank=True, default="", max_length=24)
    batch_name = serializers.CharField(source="batch.name", read_only=True)
    batch_code = serializers.CharField(source="batch.code", read_only=True)
    department = serializers.PrimaryKeyRelatedField(queryset=Department.objects.all(), required=False)
    department_id = serializers.UUIDField(source="department.id", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    college_id = serializers.UUIDField(source="batch.college_id", read_only=True)
    college_name = serializers.CharField(source="batch.college.name", read_only=True)
    assigned_courses = serializers.SerializerMethodField()
    registration_number_updated = serializers.BooleanField(read_only=True)
    registration_number_changed_by_name = serializers.CharField(
        source="registration_number_changed_by.full_name", read_only=True, default=None
    )
    invitation_email_sent = serializers.SerializerMethodField()
    invitation_delivery_status = serializers.SerializerMethodField()
    invitation_delivery_stage = serializers.SerializerMethodField()
    invitation_next_retry_at = serializers.SerializerMethodField()
    invitation_attempt_count = serializers.SerializerMethodField()
    invitation_last_error = serializers.SerializerMethodField()
    invitation_sent_at = serializers.SerializerMethodField()

    class Meta:
        model = StudentProfile
        fields = [
            "id",
            "user_id",
            "email",
            "full_name",
            "registration_number",
            "original_registration_number",
            "registration_number_updated",
            "student_reg_no_updated",
            "registration_number_changed_at",
            "registration_number_changed_by",
            "registration_number_changed_by_name",
            "mobile_number",
            "batch",
            "batch_name",
            "batch_code",
            "department",
            "department_id",
            "department_name",
            "college_id",
            "college_name",
            "assigned_courses",
            "is_active",
            "onboarding_status",
            "must_change_password",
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
        read_only_fields = [
            "id",
            "user_id",
            "original_registration_number",
            "registration_number_updated",
            "student_reg_no_updated",
            "registration_number_changed_at",
            "registration_number_changed_by",
            "registration_number_changed_by_name",
            "onboarding_status",
            "must_change_password",
            "created_at",
            "updated_at",
        ]

    def get_assigned_courses(self, obj):
        return extract_assigned_courses_for_student(obj)

    def validate_mobile_number(self, value: str) -> str:
        clean = (value or "").strip()
        if not clean:
            return ""
        _, err = extract_mobile_digits(clean)
        if err:
            raise serializers.ValidationError(err)
        return clean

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

    def validate_email(self, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().lower()
        if not normalized:
            return None
        qs = User.objects.filter(email=normalized)
        if self.instance:
            qs = qs.exclude(id=self.instance.user_id)
        if qs.exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return normalized

    def validate_registration_number(self, value: str) -> str:
        normalized = normalize_registration_number(value)
        if not normalized:
            raise serializers.ValidationError("Registration number is required.")
        if len(normalized) < 4:
            raise serializers.ValidationError("Registration number must contain at least 4 characters.")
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
        if (
            self.instance
            and "registration_number" in attrs
            and attrs["registration_number"] != self.instance.registration_number
        ):
            raise serializers.ValidationError(
                {
                    "registration_number": "Registration number can only be updated once through the dedicated registration number update action."
                }
            )
        user_data = attrs.get("user", {})
        if not self.instance:
            batch = attrs.get("batch")
            if batch and (not batch.is_active or not batch.college.is_active):
                raise serializers.ValidationError({"batch": "Selected batch or its college is inactive."})
            if batch:
                dept = attrs.get("department")
                if dept is None:
                    batch_depts = list(batch.departments.all())
                    if len(batch_depts) == 1:
                        dept = batch_depts[0]
                        attrs["department"] = dept
                    else:
                        raise serializers.ValidationError(
                            {"department": "Department is required when assigning a student to a multi-department batch."}
                        )
                if not dept.is_active:
                    raise serializers.ValidationError({"department": "Selected department is inactive."})
                if not BatchDepartment.objects.filter(batch=batch, department=dept).exists():
                    raise serializers.ValidationError(
                        {"department": "Selected department is not associated with the selected batch."}
                    )
            full_name = user_data.get("full_name", "")
            reg_no = attrs.get("registration_number", "")
            try:
                validate_student_credential_inputs(reg_no, full_name)
            except ValueError as exc:
                raise serializers.ValidationError({"detail": str(exc)})
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        user_data = validated_data.pop("user")
        batch = validated_data["batch"]
        reg_no = normalize_registration_number(validated_data["registration_number"])
        full_name = user_data["full_name"].strip()
        initial_password = generate_student_initial_password(reg_no, full_name)

        user = User.objects.create_user(
            email=user_data.get("email") or None,
            full_name=full_name,
            role=User.Role.STUDENT,
            password=initial_password,
            is_active=True,
            must_change_password=True,
            onboarding_status=User.OnboardingStatus.ACTIVE,
        )
        profile = StudentProfile.objects.create(
            user=user,
            batch=batch,
            department=validated_data["department"],
            registration_number=reg_no,
            mobile_number=validated_data.get("mobile_number", ""),
        )
        from apps.coding.pool_services import ensure_student_assignments_if_active_pool

        ensure_student_assignments_if_active_pool(profile)
        # Keep in memory strictly for one-time response presentation by StudentManagementViewSet.create()
        profile._generated_initial_password = initial_password
        return profile

    @transaction.atomic
    def update(self, instance, validated_data):
        user_data = validated_data.pop("user", {})
        user = instance.user
        if "email" in user_data:
            user.email = user_data["email"] or None
        if "full_name" in user_data:
            user.full_name = user_data["full_name"].strip()
        if "is_active" in user_data:
            user.is_active = user_data["is_active"]
        user.save()

        update_fields = []
        if "registration_number" in validated_data:
            instance.registration_number = validated_data["registration_number"]
            update_fields.append("registration_number")
        if "mobile_number" in validated_data:
            instance.mobile_number = validated_data["mobile_number"]
            update_fields.append("mobile_number")
        if update_fields:
            update_fields.append("updated_at")
            instance.save(update_fields=update_fields)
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
            batch = Batch.objects.select_related("college").get(id=value, is_active=True)
        except Batch.DoesNotExist:
            raise serializers.ValidationError("Target batch does not exist or is inactive.")
        return batch
