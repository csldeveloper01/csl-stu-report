from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from rest_framework import serializers

from apps.accounts.models import PasswordSetupToken, User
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
            "is_active",
            "students_count",
            "tutors_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "code", "created_at", "updated_at"]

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
    must_change_password = serializers.BooleanField(source="user.must_change_password", read_only=True)
    college_name = serializers.CharField(source="college.name", read_only=True)
    college_code = serializers.CharField(source="college.code", read_only=True)
    setup_url = serializers.SerializerMethodField()

    class Meta:
        model = CollegeAdminProfile
        fields = [
            "id",
            "user_id",
            "email",
            "full_name",
            "is_active",
            "must_change_password",
            "college",
            "college_name",
            "college_code",
            "setup_url",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "user_id", "must_change_password", "created_at", "updated_at"]

    def get_setup_url(self, obj):
        return getattr(obj, "_setup_url", None)

    def validate_email(self, value):
        normalized = value.strip().lower()
        qs = User.objects.filter(email=normalized)
        if self.instance:
            qs = qs.exclude(id=self.instance.user_id)
        if qs.exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return normalized

    @transaction.atomic
    def create(self, validated_data):
        user_data = validated_data.pop("user")
        college = validated_data["college"]
        user = User.objects.create_user(
            email=user_data["email"],
            full_name=user_data["full_name"],
            role=User.Role.COLLEGE_ADMIN,
            is_active=user_data.get("is_active", True),
            must_change_password=True,
        )
        profile = CollegeAdminProfile.objects.create(user=user, college=college)
        _, _, setup_url = PasswordSetupToken.issue_for_user(user, purpose=PasswordSetupToken.Purpose.SETUP)
        profile._setup_url = setup_url
        send_mail(
            subject="CSL Platform — College Admin Account Invitation",
            message=(
                f"Hello {user.full_name},\n\n"
                f"Your College Admin account for {college.name} has been created.\n"
                f"Set up your password here: {setup_url}\n"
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

        if "college" in validated_data:
            instance.college = validated_data["college"]
            instance.save(update_fields=["college", "updated_at"])
        return instance
