from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.utils import timezone
from rest_framework import serializers

from apps.accounts.models import PasswordSetupToken, User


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
                "department_id": str(sp.batch.department_id),
                "department_name": sp.batch.department.name,
                "college_id": str(sp.batch.department.college_id),
                "college_name": sp.batch.department.college.name,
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
            assignments = obj.tutor_batch_assignments.filter(is_active=True).select_related(
                "batch__department__college"
            )
            return {
                "assigned_batches_count": assignments.count(),
                "assigned_batches": [
                    {
                        "batch_id": str(a.batch_id),
                        "batch_name": a.batch.name,
                        "batch_code": a.batch.code,
                        "department_name": a.batch.department.name,
                        "college_name": a.batch.department.college.name,
                    }
                    for a in assignments[:20]
                ],
            }
        return {}


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, attrs):
        email = attrs["email"].strip().lower()
        password = attrs["password"]
        existing = User.objects.filter(email=email).first()
        if existing is not None and not existing.is_active:
            if existing.onboarding_status in (
                User.OnboardingStatus.PENDING_REGISTRATION,
                User.OnboardingStatus.INVITATION_SENT,
            ):
                raise serializers.ValidationError(
                    "Registration is pending. Complete password setup using your invitation link before signing in."
                )
            raise serializers.ValidationError("This account has been suspended. Contact an administrator.")
        user = authenticate(request=self.context.get("request"), username=email, password=password)
        if user is None:
            raise serializers.ValidationError("Invalid email or password.")
        if not user.is_active or user.onboarding_status != User.OnboardingStatus.ACTIVE:
            raise serializers.ValidationError("This account is not active for sign-in. Contact an administrator.")
        attrs["user"] = user
        return attrs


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
