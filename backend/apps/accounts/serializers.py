from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.utils import timezone
from rest_framework import serializers

from apps.accounts.models import PasswordSetupToken, User
from apps.students.credentials import normalize_registration_number
from apps.students.models import StudentProfile


class UserContextSerializer(serializers.ModelSerializer):
    """Safe representation of the authenticated user with role-specific context."""

    organisational_context = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "full_name",
            "role",
            "onboarding_status",
            "is_active",
            "must_change_password",
            "created_at",
            "organisational_context",
        ]
        read_only_fields = [
            "id",
            "email",
            "role",
            "onboarding_status",
            "is_active",
            "must_change_password",
            "created_at",
        ]

    def update(self, instance, validated_data):
        if "full_name" in validated_data:
            instance.full_name = validated_data["full_name"].strip()
            instance.save(update_fields=["full_name", "updated_at"])
        return instance

    def get_organisational_context(self, obj: User):
        if obj.role == User.Role.STUDENT:
            sp = getattr(obj, "student_profile", None)
            if sp is None:
                return None
            return {
                "student_profile_id": str(sp.id),
                "registration_number": sp.registration_number,
                "batch_id": str(sp.batch_id),
                "batch_name": sp.batch.name,
                "batch_code": sp.batch.code,
                "batch_timezone": sp.batch.timezone,
                "batch_lifecycle_status": sp.batch.lifecycle_status,
                "batch_is_active": sp.batch.is_active,
                "batch_planned_start_date": sp.batch.planned_start_date.isoformat() if sp.batch.planned_start_date else None,
                "student_reg_no_updated": sp.student_reg_no_updated,
                "original_registration_number": sp.original_registration_number,
                "registration_number_changed_at": (
                    sp.registration_number_changed_at.isoformat() if sp.registration_number_changed_at else None
                ),
                "department_id": str(sp.department_id),
                "department_name": sp.department.name,
                "college_id": str(sp.batch.college_id),
                "college_name": sp.batch.college.name,
            }
        if obj.role == User.Role.COLLEGE_ADMIN:
            cap = getattr(obj, "college_admin_profile", None)
            if cap is None:
                return None
            return {
                "college_id": str(cap.college_id),
                "college_name": cap.college.name,
                "college_code": cap.college.code,
            }
        if obj.role == User.Role.TUTOR:
            assignments = (
                obj.tutor_batch_assignments.filter(is_active=True)
                .select_related("batch__college")
                .prefetch_related("batch__departments")
            )
            return {
                "assigned_batches_count": assignments.count(),
                "assigned_batches": [
                    {
                        "batch_id": str(a.batch_id),
                        "batch_name": a.batch.name,
                        "batch_code": a.batch.code,
                        "department_name": ", ".join(d.name for d in a.batch.departments.all()),
                        "college_name": a.batch.college.name,
                    }
                    for a in assignments[:20]
                ],
            }
        return {}


class LoginSerializer(serializers.Serializer):
    login_type = serializers.ChoiceField(choices=["STAFF", "STUDENT"], required=False)
    email = serializers.CharField(required=False, allow_blank=True, default="")
    registration_number = serializers.CharField(required=False, allow_blank=True, default="")
    password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, attrs):
        login_type = attrs.get("login_type")
        raw_email = (attrs.get("email") or "").strip().lower()
        raw_reg = (attrs.get("registration_number") or "").strip()
        password = attrs["password"]

        if login_type == "STUDENT" or (raw_reg and not raw_email):
            if not raw_reg:
                raise serializers.ValidationError({"registration_number": "Registration number is required."})
            reg_norm = normalize_registration_number(raw_reg)
            profile = (
                StudentProfile.objects.select_related("user")
                .filter(registration_number=reg_norm, user__role=User.Role.STUDENT)
                .first()
            )
            user = profile.user if profile else None
            if user is None or not user.check_password(password):
                raise serializers.ValidationError("Invalid credentials.")
            if not user.is_active or user.onboarding_status != User.OnboardingStatus.ACTIVE:
                raise serializers.ValidationError("This account is inactive or suspended. Contact an administrator.")
            attrs["user"] = user
            return attrs

        if not raw_email:
            raise serializers.ValidationError({"email": "Email address is required."})

        existing = User.objects.filter(email=raw_email).first()
        # Reject students attempting to authenticate on the staff email channel without revealing existence
        if existing is not None and existing.role == User.Role.STUDENT:
            raise serializers.ValidationError("Invalid credentials.")
        if existing is None or not existing.check_password(password):
            raise serializers.ValidationError("Invalid credentials.")
        if not existing.is_active or existing.onboarding_status != User.OnboardingStatus.ACTIVE:
            raise serializers.ValidationError("This account is inactive or suspended. Contact an administrator.")
        user = authenticate(request=self.context.get("request"), username=raw_email, password=password)
        if user is None:
            raise serializers.ValidationError("Invalid credentials.")
        attrs["user"] = user
        return attrs


def validate_initial_password_pair(
    attrs: dict, *, user: User | None = None, email: str = "", full_name: str = ""
) -> None:
    """Validate manual initial password + confirmation using Django's password validators."""
    password = attrs.get("password")
    confirm_password = attrs.get("confirm_password")
    if not password:
        raise serializers.ValidationError({"password": "Password is required."})
    if password != confirm_password:
        raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
    probe_user = user or User(email=email or "", full_name=full_name or "")
    validate_password(password, user=probe_user)


class AdminSetPasswordSerializer(serializers.Serializer):
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)
    confirm_password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, attrs):
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        validate_password(attrs["new_password"], user=self.context.get("target_user"))
        return attrs


class SuperAdminAccountSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False, required=False)
    confirm_password = serializers.CharField(write_only=True, trim_whitespace=False, required=False)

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
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "onboarding_status", "must_change_password", "created_at", "updated_at"]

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

    def create(self, validated_data):
        password = validated_data.pop("password")
        validated_data.pop("confirm_password", None)
        return User.objects.create_superuser(
            email=validated_data["email"],
            full_name=validated_data["full_name"],
            password=password,
            is_active=True,
            must_change_password=False,
            onboarding_status=User.OnboardingStatus.ACTIVE,
        )

    def update(self, instance, validated_data):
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


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True, trim_whitespace=False)
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)
    confirm_password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, attrs):
        user = self.context["request"].user
        if not user.check_password(attrs["current_password"]):
            raise serializers.ValidationError({"current_password": "Current password is incorrect."})
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError({"confirm_password": "New passwords do not match."})
        validate_password(attrs["new_password"], user=user)
        return attrs


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordSetupConfirmSerializer(serializers.Serializer):
    uid = serializers.UUIDField()
    token = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)
    confirm_password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, attrs):
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})

        try:
            user = User.objects.get(id=attrs["uid"])
        except User.DoesNotExist:
            raise serializers.ValidationError({"token": "Invalid or expired password setup link."})

        if user.onboarding_status == User.OnboardingStatus.SUSPENDED:
            raise serializers.ValidationError("This account has been suspended. Contact an administrator.")

        token_hash = PasswordSetupToken.hash_token(attrs["token"])
        now = timezone.now()
        token_obj = PasswordSetupToken.objects.filter(
            user=user,
            token_hash=token_hash,
            used_at__isnull=True,
            expires_at__gt=now,
        ).first()
        if token_obj is None:
            raise serializers.ValidationError({"token": "Invalid or expired password setup link."})

        if token_obj.purpose == PasswordSetupToken.Purpose.RESET and not user.is_active:
            raise serializers.ValidationError("This account is inactive.")

        validate_password(attrs["new_password"], user=user)
        attrs["user"] = user
        attrs["token_obj"] = token_obj
        return attrs
