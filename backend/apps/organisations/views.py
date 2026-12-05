from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.models import InvitationOutbox, User
from apps.accounts.permissions import IsSuperuserRole
from apps.accounts.utils import (
    blacklist_user_refresh_tokens,
    issue_password_reset_invitation,
    resend_user_invitation,
)
from apps.audit.services import log_audit
from apps.organisations.models import Batch, College, CollegeAdminProfile, Department, TutorBatchAssignment
from apps.organisations.serializers import (
    BatchSerializer,
    CollegeAdminAccountSerializer,
    CollegeSerializer,
    DepartmentSerializer,
    TutorSummarySerializer,
)
from apps.tutors.utils import release_tutor_batch_review_locks


class CollegeViewSet(viewsets.ModelViewSet):
    """Superuser CRUD for Colleges with safe deactivation instead of destructive deletion."""

    permission_classes = [IsSuperuserRole]
    serializer_class = CollegeSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["is_active"]
    search_fields = ["name", "code"]
    ordering_fields = ["name", "code", "created_at"]

    def get_queryset(self):
        return College.objects.annotate(
            departments_count=Count("departments", distinct=True),
            batches_count=Count("departments__batches", distinct=True),
            students_count=Count("departments__batches__students", distinct=True),
        ).order_by("name")

    def perform_create(self, serializer):
        college = serializer.save()
        log_audit(
            action="COLLEGE_CREATED",
            target_type="College",
            target_id=college.id,
            college_id=college.id,
            after_data={"name": college.name, "code": college.code},
            request=self.request,
        )

    def perform_update(self, serializer):
        before = {"name": serializer.instance.name, "code": serializer.instance.code, "is_active": serializer.instance.is_active}
        college = serializer.save()
        log_audit(
            action="COLLEGE_UPDATED",
            target_type="College",
            target_id=college.id,
            college_id=college.id,
            before_data=before,
            after_data={"name": college.name, "code": college.code, "is_active": college.is_active},
            request=self.request,
        )

    def destroy(self, request, *args, **kwargs):
        return Response(
            {"error": {"code": "delete_forbidden", "message": "Colleges cannot be deleted to preserve historical records. Deactivate the college instead.", "details": None}},
            status=status.HTTP_400_BAD_REQUEST,
        )

    @action(detail=True, methods=["post"], url_path="toggle-active")
    def toggle_active(self, request, pk=None):
        college = self.get_object()
        before = {"is_active": college.is_active}
        college.is_active = not college.is_active
        college.save(update_fields=["is_active", "updated_at"])
        log_audit(
            action="COLLEGE_STATUS_TOGGLED",
            target_type="College",
            target_id=college.id,
            college_id=college.id,
            before_data=before,
            after_data={"is_active": college.is_active},
            request=request,
        )
        return Response(CollegeSerializer(self.get_queryset().get(id=college.id)).data)

    @action(detail=True, methods=["get"])
    def details(self, request, pk=None):
        college = self.get_queryset().get(id=self.get_object().id)
        departments = Department.objects.filter(college=college).annotate(
            batches_count=Count("batches", distinct=True),
            students_count=Count("batches__students", distinct=True),
        )
        admins = CollegeAdminProfile.objects.filter(college=college).select_related("user")
        return Response(
            {
                "college": CollegeSerializer(college).data,
                "departments": DepartmentSerializer(departments, many=True).data,
                "college_admins": CollegeAdminAccountSerializer(admins, many=True).data,
            }
        )


class DepartmentViewSet(viewsets.ModelViewSet):
    """Superuser CRUD for Departments within Colleges."""

    permission_classes = [IsSuperuserRole]
    serializer_class = DepartmentSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["college", "is_active"]
    search_fields = ["name", "code", "college__name", "college__code"]
    ordering_fields = ["name", "code", "created_at"]

    def get_queryset(self):
        return (
            Department.objects.select_related("college")
            .annotate(
                batches_count=Count("batches", distinct=True),
                students_count=Count("batches__students", distinct=True),
            )
            .order_by("college__name", "name")
        )

    def perform_create(self, serializer):
        dept = serializer.save()
        log_audit(
            action="DEPARTMENT_CREATED",
            target_type="Department",
            target_id=dept.id,
            college_id=dept.college_id,
            after_data={"name": dept.name, "code": dept.code, "college_id": str(dept.college_id)},
            request=self.request,
        )

    def perform_update(self, serializer):
        before = {"name": serializer.instance.name, "code": serializer.instance.code, "is_active": serializer.instance.is_active}
        dept = serializer.save()
        log_audit(
            action="DEPARTMENT_UPDATED",
            target_type="Department",
            target_id=dept.id,
            college_id=dept.college_id,
            before_data=before,
            after_data={"name": dept.name, "code": dept.code, "is_active": dept.is_active},
            request=self.request,
        )

    def destroy(self, request, *args, **kwargs):
        return Response(
            {"error": {"code": "delete_forbidden", "message": "Departments cannot be deleted to preserve academic history. Deactivate instead.", "details": None}},
            status=status.HTTP_400_BAD_REQUEST,
        )

    @action(detail=True, methods=["post"], url_path="toggle-active")
    def toggle_active(self, request, pk=None):
        dept = self.get_object()
        before = {"is_active": dept.is_active}
        dept.is_active = not dept.is_active
        dept.save(update_fields=["is_active", "updated_at"])
        log_audit(
            action="DEPARTMENT_STATUS_TOGGLED",
            target_type="Department",
            target_id=dept.id,
            college_id=dept.college_id,
            before_data=before,
            after_data={"is_active": dept.is_active},
            request=request,
        )
        return Response(DepartmentSerializer(self.get_queryset().get(id=dept.id)).data)


class BatchViewSet(viewsets.ModelViewSet):
    """Superuser CRUD for Batches and tutor-to-batch assignments."""

    permission_classes = [IsSuperuserRole]
    serializer_class = BatchSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["department", "department__college", "is_active"]
    search_fields = ["name", "code", "department__name", "department__college__name"]
    ordering_fields = ["created_at", "name", "code"]

    def get_queryset(self):
        return (
            Batch.objects.select_related("department__college")
            .annotate(
                students_count=Count("students", distinct=True),
                tutors_count=Count("tutor_assignments", filter=Q(tutor_assignments__is_active=True), distinct=True),
            )
            .order_by("-created_at", "name")
        )

    def perform_create(self, serializer):
        batch = serializer.save()
        log_audit(
            action="BATCH_CREATED",
            target_type="Batch",
            target_id=batch.id,
            college_id=batch.department.college_id,
            batch_id=batch.id,
            after_data={"name": batch.name, "code": batch.code, "department_id": str(batch.department_id)},
            request=self.request,
        )

    def perform_update(self, serializer):
        before = {"name": serializer.instance.name, "timezone": serializer.instance.timezone, "is_active": serializer.instance.is_active}
        batch = serializer.save()
        log_audit(
            action="BATCH_UPDATED",
            target_type="Batch",
            target_id=batch.id,
            college_id=batch.department.college_id,
            batch_id=batch.id,
            before_data=before,
            after_data={"name": batch.name, "timezone": batch.timezone, "is_active": batch.is_active},
            request=self.request,
        )

    def destroy(self, request, *args, **kwargs):
        return Response(
            {"error": {"code": "delete_forbidden", "message": "Batches cannot be hard-deleted to preserve academic records. Deactivate instead.", "details": None}},
            status=status.HTTP_400_BAD_REQUEST,
        )

    @action(detail=True, methods=["post"], url_path="toggle-active")
    def toggle_active(self, request, pk=None):
        batch = self.get_object()
        before = {"is_active": batch.is_active}
        batch.is_active = not batch.is_active
        batch.save(update_fields=["is_active", "updated_at"])
        log_audit(
            action="BATCH_STATUS_TOGGLED",
            target_type="Batch",
            target_id=batch.id,
            college_id=batch.department.college_id,
            batch_id=batch.id,
            before_data=before,
            after_data={"is_active": batch.is_active},
            request=request,
        )
        return Response(BatchSerializer(self.get_queryset().get(id=batch.id)).data)

    @action(detail=True, methods=["get"])
    def tutors(self, request, pk=None):
        batch = self.get_object()
        assignments = TutorBatchAssignment.objects.filter(batch=batch, is_active=True).select_related("tutor")
        return Response(TutorSummarySerializer(assignments, many=True).data)

    @action(detail=True, methods=["post"], url_path="assign-tutors")
    @transaction.atomic
    def assign_tutors(self, request, pk=None):
        batch = self.get_object()
        tutor_ids = request.data.get("tutor_ids")
        if not isinstance(tutor_ids, list) or not tutor_ids:
            return Response(
                {"error": {"code": "invalid_payload", "message": "Provide a non-empty list of tutor_ids.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        tutors = list(User.objects.filter(id__in=tutor_ids, role=User.Role.TUTOR))
        if len(tutors) != len(set(str(x) for x in tutor_ids)):
            return Response(
                {"error": {"code": "invalid_tutor", "message": "One or more tutor IDs are invalid or do not belong to Tutor accounts.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        assigned = []
        now = timezone.now()
        for tutor in tutors:
            obj, created = TutorBatchAssignment.objects.get_or_create(
                tutor=tutor,
                batch=batch,
                defaults={"is_active": True, "assigned_by": request.user, "assigned_at": now},
            )
            if not created and not obj.is_active:
                obj.is_active = True
                obj.assigned_by = request.user
                obj.assigned_at = now
                obj.removed_at = None
                obj.save(update_fields=["is_active", "assigned_by", "assigned_at", "removed_at"])
            assigned.append(str(tutor.id))

        log_audit(
            action="TUTORS_ASSIGNED_TO_BATCH",
            target_type="Batch",
            target_id=batch.id,
            college_id=batch.department.college_id,
            batch_id=batch.id,
            after_data={"tutor_ids": assigned},
            request=request,
        )
        assignments = TutorBatchAssignment.objects.filter(batch=batch, is_active=True).select_related("tutor")
        return Response(TutorSummarySerializer(assignments, many=True).data)

    @action(detail=True, methods=["post"], url_path="remove-tutor")
    @transaction.atomic
    def remove_tutor(self, request, pk=None):
        batch = self.get_object()
        tutor_id = request.data.get("tutor_id")
        assignment = TutorBatchAssignment.objects.filter(batch=batch, tutor_id=tutor_id, is_active=True).first()
        if not assignment:
            return Response(
                {"error": {"code": "not_found", "message": "Active tutor assignment not found for this batch.", "details": None}},
                status=status.HTTP_404_NOT_FOUND,
            )
        assignment.is_active = False
        assignment.removed_at = timezone.now()
        assignment.save(update_fields=["is_active", "removed_at"])
        release_tutor_batch_review_locks(assignment.tutor, batch.id)
        log_audit(
            action="TUTOR_REMOVED_FROM_BATCH",
            target_type="Batch",
            target_id=batch.id,
            college_id=batch.department.college_id,
            batch_id=batch.id,
            before_data={"tutor_id": str(tutor_id), "is_active": True},
            after_data={"tutor_id": str(tutor_id), "is_active": False},
            request=request,
        )
        assignments = TutorBatchAssignment.objects.filter(batch=batch, is_active=True).select_related("tutor")
        return Response(TutorSummarySerializer(assignments, many=True).data)


class CollegeAdminManagementViewSet(viewsets.ModelViewSet):
    """Superuser CRUD for College Admin accounts."""

    permission_classes = [IsSuperuserRole]
    serializer_class = CollegeAdminAccountSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["college", "user__is_active"]
    search_fields = ["user__full_name", "user__email", "college__name", "college__code"]
    ordering_fields = ["created_at", "user__full_name"]

    def get_queryset(self):
        return (
            CollegeAdminProfile.objects.select_related("user", "college")
            .prefetch_related(
                Prefetch("user__invitation_outbox_entries", queryset=InvitationOutbox.objects.order_by("-created_at"))
            )
            .order_by("-created_at")
        )

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        profile = serializer.save()
        log_audit(
            action="COLLEGE_ADMIN_CREATED",
            target_type="CollegeAdminProfile",
            target_id=profile.id,
            college_id=profile.college_id,
            after_data={"email": profile.user.email, "full_name": profile.user.full_name, "college_id": str(profile.college_id)},
            request=self.request,
        )

    def perform_update(self, serializer):
        before = {"full_name": serializer.instance.user.full_name, "college_id": str(serializer.instance.college_id), "is_active": serializer.instance.user.is_active}
        profile = serializer.save()
        if not profile.user.is_active:
            blacklist_user_refresh_tokens(profile.user)
        log_audit(
            action="COLLEGE_ADMIN_UPDATED",
            target_type="CollegeAdminProfile",
            target_id=profile.id,
            college_id=profile.college_id,
            before_data=before,
            after_data={"full_name": profile.user.full_name, "college_id": str(profile.college_id), "is_active": profile.user.is_active},
            request=self.request,
        )

    def destroy(self, request, *args, **kwargs):
        return Response(
            {"error": {"code": "delete_forbidden", "message": "Accounts cannot be deleted. Deactivate the account instead.", "details": None}},
            status=status.HTTP_400_BAD_REQUEST,
        )

    @action(detail=True, methods=["post"], url_path="toggle-active")
    def toggle_active(self, request, pk=None):
        profile = self.get_object()
        before = {"is_active": profile.user.is_active}
        profile.user.is_active = not profile.user.is_active
        profile.user.save(update_fields=["is_active", "updated_at"])
        if not profile.user.is_active:
            blacklist_user_refresh_tokens(profile.user)
        log_audit(
            action="ACCOUNT_STATUS_TOGGLED",
            target_type="User",
            target_id=profile.user_id,
            college_id=profile.college_id,
            before_data=before,
            after_data={"is_active": profile.user.is_active},
            request=request,
        )
        return Response(CollegeAdminAccountSerializer(profile).data)

    @action(detail=True, methods=["post"], url_path="reset-password")
    def reset_password(self, request, pk=None):
        profile = self.get_object()
        delivered = issue_password_reset_invitation(
            profile.user, request=request, college_id=profile.college_id
        )
        if not delivered:
            return Response(
                {
                    "error": {
                        "code": "email_delivery_failed",
                        "message": "Password was reset, but the invitation email could not be delivered. Check email server configuration.",
                        "details": None,
                    }
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response({"detail": "Password reset invitation email sent."})

    @action(detail=True, methods=["post"], url_path="resend-invitation")
    def resend_invitation(self, request, pk=None):
        profile = self.get_object()
        outbox = resend_user_invitation(
            profile.user,
            subject="CSL Platform — College Admin Account Invitation",
            body_prefix=f"Hello {profile.user.full_name},\n\nYour College Admin account for {profile.college.name} has been created.",
            request=request,
            college_id=profile.college_id,
        )
        profile.user._latest_outbox = outbox
        return Response(CollegeAdminAccountSerializer(profile).data, status=status.HTTP_202_ACCEPTED)
