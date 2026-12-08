from rest_framework.permissions import BasePermission

from apps.accounts.models import User


class IsActiveAndPasswordReady(BasePermission):
    """Ensure the authenticated user is active and has completed initial password setup."""

    message = "Account is inactive or requires password setup before accessing this resource."

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated or not user.is_active:
            return False
        if getattr(user, "onboarding_status", User.OnboardingStatus.ACTIVE) != User.OnboardingStatus.ACTIVE:
            return False
        if user.must_change_password:
            self.message = "You must change your password before continuing."
            return False
        return True


class IsSuperuserRole(IsActiveAndPasswordReady):
    """Restrict access strictly to platform Superusers (non-academic org/account admins)."""

    message = "Only Superusers can perform this action."

    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.role == User.Role.SUPERUSER


class IsTutorRole(IsActiveAndPasswordReady):
    """Restrict access strictly to Tutors."""

    message = "Only Tutors can perform this action."

    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.role == User.Role.TUTOR


class IsSuperuserOrTutorRole(IsActiveAndPasswordReady):
    """Allow Superusers (any batch) and Tutors (assigned batches checked at object level)."""

    message = "Only Superusers or Tutors can perform this action."

    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.role in (
            User.Role.SUPERUSER,
            User.Role.TUTOR,
        )


class IsCollegeAdminRole(IsActiveAndPasswordReady):
    """Restrict access strictly to active College Admins assigned to an active college."""

    message = "Only assigned College Admins can access this resource."

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        if request.user.role != User.Role.COLLEGE_ADMIN:
            return False
        profile = getattr(request.user, "college_admin_profile", None)
        if not profile or not profile.college.is_active:
            self.message = "College Admin is not linked to an active college."
            return False
        return True


class IsStudentRole(IsActiveAndPasswordReady):
    """Restrict access strictly to active Students with a valid batch profile."""

    message = "Only active Students can access this resource."

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        if request.user.role != User.Role.STUDENT:
            return False
        profile = getattr(request.user, "student_profile", None)
        if not profile or not profile.batch.is_active:
            self.message = "Student does not belong to an active batch."
            return False
        return True
