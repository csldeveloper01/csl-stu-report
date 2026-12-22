from datetime import date, timedelta

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import IsStudentRole, IsSuperuserOrTutorRole, IsTutorRole
from apps.audit.services import log_audit
from apps.coding.models import (
    BatchHolidayOverride,
    BatchProblem,
    BatchWorkingSchedule,
    CodingReviewHistory,
    CodingSubmission,
    DailyCodingProgress,
    ProblemPoolImportJob,
    StudentProblemAssignment,
)
from apps.coding.pool_services import (
    calculate_batch_problem_requirements,
    guess_problem_column_mapping,
    validate_problem_pool_rows,
)
from apps.organisations.lifecycle import assert_batch_allows_academic_activity
from apps.organisations.models import Batch
from apps.coding.serializers import (
    BatchHolidayOverrideSerializer,
    BatchWorkingScheduleSerializer,
    CodingReviewDecisionSerializer,
    CodingSubmissionCreateSerializer,
    CodingSubmissionSerializer,
)
from apps.coding.services import (
    build_working_day_checker,
    get_batch_local_today,
    get_student_day_detail,
    get_student_lifetime_coding_stats,
    get_student_month_calendar,
    resolve_daily_targets_for_date,
)
from apps.tutors.utils import get_tutor_active_batch_ids


def validate_active_review_lock(record, user, now_utc) -> Response | None:
    """Enforce that the reviewing tutor holds a valid, unexpired review lock."""
    if not record.locked_by_id:
        return Response(
            {
                "error": {
                    "code": "lock_required",
                    "message": "You must acquire a review lock before submitting a review decision.",
                    "details": None,
                }
            },
            status=status.HTTP_409_CONFLICT,
        )
    if record.locked_by_id != user.id:
        if record.lock_expires_at and record.lock_expires_at > now_utc:
            return Response(
                {
                    "error": {
                        "code": "review_locked",
                        "message": f"Submission is currently locked for review by {record.locked_by.full_name}.",
                        "details": {"locked_by": record.locked_by.full_name, "lock_expires_at": record.lock_expires_at},
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )
        return Response(
            {
                "error": {
                    "code": "lock_required",
                    "message": "The previous lock expired. Acquire your own review lock before reviewing.",
                    "details": None,
                }
            },
            status=status.HTTP_409_CONFLICT,
        )
    if not record.lock_expires_at or record.lock_expires_at <= now_utc:
        return Response(
            {
                "error": {
                    "code": "lock_expired",
                    "message": "Your review lock has expired. Reacquire the lock before submitting your decision.",
                    "details": None,
                }
            },
            status=status.HTTP_409_CONFLICT,
        )
    return None


class StudentCodingDayView(APIView):
    permission_classes = [IsStudentRole]

    def get(self, request):
        student = request.user.student_profile
        now_utc = timezone.now()
        today_local = get_batch_local_today(student.batch, now_utc)
        date_str = request.query_params.get("date")
        if date_str:
            try:
                target_date = date.fromisoformat(date_str)
            except ValueError:
                return Response(
                    {"error": {"code": "invalid_date", "message": "Invalid date format. Use YYYY-MM-DD.", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            target_date = today_local

        detail = get_student_day_detail(student, target_date, now_utc=now_utc)
        detail["lifetime_stats"] = get_student_lifetime_coding_stats(student, now_utc=now_utc)
        return Response(detail)


class StudentCodingSubmitView(APIView):
    permission_classes = [IsStudentRole]

    @transaction.atomic
    def post(self, request):
        student = request.user.student_profile
        batch = student.batch
        serializer = CodingSubmissionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        now_utc = timezone.now()
        today_local = get_batch_local_today(batch, now_utc)
        target_date = serializer.validated_data.get("date") or today_local
        platform = serializer.validated_data["platform"]
        slot_number = serializer.validated_data["slot_number"]
        submission_url = serializer.validated_data["submission_url"]

        batch = assert_batch_allows_academic_activity(
            batch, target_date=target_date, now_utc=now_utc, action_label="coding submission"
        )

        if target_date > today_local:
            return Response(
                {"error": {"code": "future_date", "message": "Cannot submit coding solutions for a future date.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        existing_prog = DailyCodingProgress.objects.filter(student=student, date=target_date).first()
        req_lc, req_hr = resolve_daily_targets_for_date(
            target_date, progress_by_date={target_date: existing_prog} if existing_prog else None
        )
        max_for_platform = req_lc if platform == CodingSubmission.Platform.LEETCODE else req_hr
        if slot_number > max_for_platform:
            return Response(
                {"error": {"code": "invalid_slot", "message": f"Slot #{slot_number} exceeds the daily target of {max_for_platform} for {platform}.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        is_working = build_working_day_checker(batch)(target_date)
        existing = CodingSubmission.objects.select_for_update().filter(
            student=student, date=target_date, platform=platform, slot_number=slot_number
        ).first()

        if existing is not None:
            if existing.status == CodingSubmission.Status.VERIFIED:
                return Response(
                    {"error": {"code": "already_verified", "message": "Verified submissions cannot be overwritten.", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if existing.status == CodingSubmission.Status.PENDING_REVIEW:
                return Response(
                    {"error": {"code": "pending_review", "message": "This slot is already pending tutor review.", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            existing.submission_url = submission_url
            if serializer.validated_data.get("problem_title"):
                existing.problem_title = serializer.validated_data["problem_title"]
            existing.submitted_at = now_utc
            existing.status = CodingSubmission.Status.PENDING_REVIEW
            existing.locked_by = None
            existing.locked_at = None
            existing.lock_expires_at = None
            existing.version += 1
            existing.save()

            CodingReviewHistory.objects.create(
                submission=existing,
                event_type=CodingReviewHistory.EventType.RESUBMITTED,
                actor=request.user,
                submission_url=submission_url,
            )
            log_audit(
                action="CODING_SUBMISSION_RESUBMITTED",
                target_type="CodingSubmission",
                target_id=existing.id,
                college_id=batch.college_id,
                batch_id=batch.id,
                after_data={"date": target_date.isoformat(), "platform": platform, "slot_number": slot_number},
                request=request,
            )
            submission = existing
        else:
            if not is_working:
                return Response(
                    {"error": {"code": "non_working_day", "message": "Non-working days do not accept new coding obligations.", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            assigned_prob = StudentProblemAssignment.objects.filter(
                student=student,
                batch=batch,
                scheduled_date=target_date,
                platform=platform,
                slot_number=slot_number,
            ).first()
            if target_date < today_local and assigned_prob is None:
                return Response(
                    {"error": {"code": "deadline_passed", "message": "The 11:59 PM deadline for this working day has passed and no problem was assigned for this slot.", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            DailyCodingProgress.objects.get_or_create(
                student=student,
                date=target_date,
                defaults={
                    "batch": batch,
                    "required_leetcode": req_lc,
                    "required_hackerrank": req_hr,
                },
            )
            submission = CodingSubmission.objects.create(
                student=student,
                batch=batch,
                student_assignment=assigned_prob,
                date=target_date,
                platform=platform,
                slot_number=slot_number,
                problem_title=serializer.validated_data.get("problem_title", ""),
                submission_url=submission_url,
                submitted_at=now_utc,
                status=CodingSubmission.Status.PENDING_REVIEW,
            )
            CodingReviewHistory.objects.create(
                submission=submission,
                event_type=CodingReviewHistory.EventType.SUBMITTED,
                actor=request.user,
                submission_url=submission_url,
            )
            log_audit(
                action="CODING_SUBMISSION_CREATED",
                target_type="CodingSubmission",
                target_id=submission.id,
                college_id=batch.college_id,
                batch_id=batch.id,
                after_data={"date": target_date.isoformat(), "platform": platform, "slot_number": slot_number},
                request=request,
            )

        data = CodingSubmissionSerializer(submission, context={"now_utc": now_utc}).data
        return Response(data, status=status.HTTP_201_CREATED if existing is None else status.HTTP_200_OK)


class StudentCodingHistoryView(generics.ListAPIView):
    permission_classes = [IsStudentRole]
    serializer_class = CodingSubmissionSerializer
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ["platform", "status", "date"]
    ordering_fields = ["date", "submitted_at", "verified_at"]

    def get_queryset(self):
        qs = (
            CodingSubmission.objects.filter(student=self.request.user.student_profile)
            .select_related("student__user", "batch", "verified_by", "locked_by")
            .prefetch_related("review_history__actor")
        )
        date_from = self.request.query_params.get("date_from")
        date_to = self.request.query_params.get("date_to")
        if date_from:
            qs = qs.filter(date__gte=date_from)
        if date_to:
            qs = qs.filter(date__lte=date_to)
        return qs

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx["now_utc"] = timezone.now()
        return ctx


class StudentCodingCalendarView(APIView):
    permission_classes = [IsStudentRole]

    def get(self, request):
        student = request.user.student_profile
        now_utc = timezone.now()
        today_local = get_batch_local_today(student.batch, now_utc)
        try:
            year = int(request.query_params.get("year", today_local.year))
            month = int(request.query_params.get("month", today_local.month))
            if not (1 <= month <= 12) or not (2000 <= year <= 2100):
                raise ValueError
        except ValueError:
            return Response(
                {"error": {"code": "invalid_month", "message": "Provide valid year and month (1-12).", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(get_student_month_calendar(student, year, month, now_utc=now_utc))


class TutorCodingSubmissionListView(generics.ListAPIView):
    permission_classes = [IsTutorRole]
    serializer_class = CodingSubmissionSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["batch", "platform", "date", "student"]
    search_fields = ["student__user__full_name", "student__registration_number", "problem_title", "submission_url"]
    ordering_fields = ["submitted_at", "date", "status"]

    def get_queryset(self):
        batch_ids = get_tutor_active_batch_ids(self.request.user)
        qs = (
            CodingSubmission.objects.filter(batch_id__in=batch_ids)
            .select_related("student__user", "batch", "verified_by", "reviewed_by", "locked_by")
            .prefetch_related("review_history__actor")
        )
        raw_status = (self.request.query_params.get("status") or "").strip().upper()
        if raw_status:
            status_map = {
                "PENDING": CodingSubmission.Status.PENDING_REVIEW,
                "REJECTED": CodingSubmission.Status.CHANGES_REQUESTED,
            }
            qs = qs.filter(status=status_map.get(raw_status, raw_status))
        return qs

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx["now_utc"] = timezone.now()
        return ctx


class TutorCodingSubmissionDetailView(generics.RetrieveAPIView):
    permission_classes = [IsTutorRole]
    serializer_class = CodingSubmissionSerializer

    def get_queryset(self):
        batch_ids = get_tutor_active_batch_ids(self.request.user)
        return (
            CodingSubmission.objects.filter(batch_id__in=batch_ids)
            .select_related("student__user", "batch", "verified_by", "reviewed_by", "locked_by")
            .prefetch_related("review_history__actor")
        )

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx["now_utc"] = timezone.now()
        return ctx


class TutorCodingAcquireLockView(APIView):
    permission_classes = [IsTutorRole]

    @transaction.atomic
    def post(self, request, pk):
        batch_ids = get_tutor_active_batch_ids(request.user)
        submission = get_object_or_404(
            CodingSubmission.objects.select_for_update(),
            id=pk,
            batch_id__in=batch_ids,
        )
        if submission.status != CodingSubmission.Status.PENDING_REVIEW:
            return Response(
                {"error": {"code": "not_pending", "message": f"Submission is already in {submission.status} state.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )

        now_utc = timezone.now()
        if (
            submission.locked_by_id
            and submission.locked_by_id != request.user.id
            and submission.lock_expires_at
            and submission.lock_expires_at > now_utc
        ):
            return Response(
                {
                    "error": {
                        "code": "review_locked",
                        "message": f"Currently being reviewed by {submission.locked_by.full_name} until {submission.lock_expires_at.isoformat()}.",
                        "details": {"locked_by": submission.locked_by.full_name, "lock_expires_at": submission.lock_expires_at},
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )

        submission.locked_by = request.user
        submission.locked_at = now_utc
        submission.lock_expires_at = now_utc + timedelta(minutes=settings.REVIEW_LOCK_MINUTES)
        submission.save(update_fields=["locked_by", "locked_at", "lock_expires_at", "updated_at"])
        return Response(CodingSubmissionSerializer(submission, context={"now_utc": now_utc}).data)


class TutorCodingReleaseLockView(APIView):
    permission_classes = [IsTutorRole]

    @transaction.atomic
    def post(self, request, pk):
        batch_ids = get_tutor_active_batch_ids(request.user)
        submission = get_object_or_404(
            CodingSubmission.objects.select_for_update(),
            id=pk,
            batch_id__in=batch_ids,
        )
        if submission.locked_by_id == request.user.id:
            submission.locked_by = None
            submission.locked_at = None
            submission.lock_expires_at = None
            submission.save(update_fields=["locked_by", "locked_at", "lock_expires_at", "updated_at"])
        return Response(CodingSubmissionSerializer(submission, context={"now_utc": timezone.now()}).data)


class TutorCodingReviewView(APIView):
    permission_classes = [IsTutorRole]

    @transaction.atomic
    def post(self, request, pk):
        batch_ids = get_tutor_active_batch_ids(request.user)
        submission = get_object_or_404(
            CodingSubmission.objects.select_for_update().select_related("batch__college"),
            id=pk,
            batch_id__in=batch_ids,
        )

        serializer = CodingReviewDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        decision = serializer.validated_data["decision"]
        feedback = serializer.validated_data.get("feedback", "").strip()

        if submission.status != CodingSubmission.Status.PENDING_REVIEW:
            return Response(
                {
                    "error": {
                        "code": "already_reviewed",
                        "message": f"Cannot review submission because its current status is {submission.status}.",
                        "details": None,
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )

        now_utc = timezone.now()
        lock_err = validate_active_review_lock(submission, request.user, now_utc)
        if lock_err is not None:
            return lock_err

        submission.status = decision
        submission.reviewed_by = request.user
        submission.reviewed_at = now_utc
        submission.tutor_feedback = feedback
        if decision == CodingSubmission.Status.VERIFIED:
            submission.verified_by = request.user
            submission.verified_at = now_utc
        submission.locked_by = None
        submission.locked_at = None
        submission.lock_expires_at = None
        submission.version += 1
        submission.save()

        CodingReviewHistory.objects.create(
            submission=submission,
            event_type=(
                CodingReviewHistory.EventType.VERIFIED
                if decision == CodingSubmission.Status.VERIFIED
                else CodingReviewHistory.EventType.CHANGES_REQUESTED
            ),
            actor=request.user,
            submission_url=submission.submission_url,
            feedback=feedback,
        )

        log_audit(
            action=f"CODING_SUBMISSION_{decision}",
            target_type="CodingSubmission",
            target_id=submission.id,
            college_id=submission.batch.college_id,
            batch_id=submission.batch_id,
            before_data={"status": CodingSubmission.Status.PENDING_REVIEW},
            after_data={"status": decision, "feedback": feedback},
            request=request,
        )

        return Response(CodingSubmissionSerializer(submission, context={"now_utc": now_utc}).data)


class TutorCodingBulkApproveView(APIView):
    """Bulk-approve multiple pending coding submissions within the tutor's assigned batches.

    Supports either explicit ``submission_ids`` or ``select_all_matching=True`` with
    optional ``filters`` (batch, student, platform, search) strictly scoped to the
    authenticated tutor's active batches.
    """

    permission_classes = [IsTutorRole]
    MAX_BATCH_SIZE = 500

    def post(self, request):
        import uuid as uuid_lib
        from django.db.models import Q

        batch_ids = set(get_tutor_active_batch_ids(request.user))
        now_utc = timezone.now()
        select_all_matching = bool(request.data.get("select_all_matching"))

        approved_ids: list[str] = []
        skipped: list[dict[str, str]] = []
        failed: list[dict[str, str]] = []

        if select_all_matching:
            raw_filters = request.data.get("filters") or {}
            if not isinstance(raw_filters, dict):
                return Response(
                    {
                        "error": {
                            "code": "invalid_filters",
                            "message": "filters must be an object.",
                            "details": None,
                        }
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            qs = CodingSubmission.objects.filter(
                batch_id__in=batch_ids,
                status=CodingSubmission.Status.PENDING_REVIEW,
            )

            batch_filter = str(raw_filters.get("batch") or "").strip()
            if batch_filter:
                try:
                    b_uuid = uuid_lib.UUID(batch_filter)
                except (ValueError, TypeError):
                    return Response(
                        {"error": {"code": "invalid_batch", "message": "Invalid batch ID.", "details": None}},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if b_uuid not in batch_ids:
                    return Response(
                        {"error": {"code": "forbidden_batch", "message": "You are not authorized to review submissions for this batch.", "details": None}},
                        status=status.HTTP_403_FORBIDDEN,
                    )
                qs = qs.filter(batch_id=b_uuid)

            student_filter = str(raw_filters.get("student") or "").strip()
            if student_filter:
                try:
                    s_uuid = uuid_lib.UUID(student_filter)
                except (ValueError, TypeError):
                    return Response(
                        {"error": {"code": "invalid_student", "message": "Invalid student ID.", "details": None}},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                qs = qs.filter(student_id=s_uuid)

            platform_filter = str(raw_filters.get("platform") or "").strip().upper()
            if platform_filter:
                qs = qs.filter(platform=platform_filter)

            search = str(raw_filters.get("search") or "").strip()
            if search:
                qs = qs.filter(
                    Q(student__user__full_name__icontains=search)
                    | Q(student__registration_number__icontains=search)
                    | Q(problem_title__icontains=search)
                    | Q(submission_url__icontains=search)
                )

            unique_ids = [str(pk) for pk in qs.values_list("id", flat=True)]
        else:
            raw_ids = request.data.get("submission_ids")
            if not isinstance(raw_ids, list) or len(raw_ids) == 0:
                return Response(
                    {
                        "error": {
                            "code": "invalid_submission_ids",
                            "message": "Provide a non-empty submission_ids list or set select_all_matching=true.",
                            "details": None,
                        }
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            unique_ids = list(dict.fromkeys(str(sid).strip() for sid in raw_ids if str(sid).strip()))
            if not unique_ids:
                return Response(
                    {
                        "error": {
                            "code": "invalid_submission_ids",
                            "message": "submission_ids must contain at least one valid ID.",
                            "details": None,
                        }
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if len(unique_ids) > self.MAX_BATCH_SIZE:
                return Response(
                    {
                        "error": {
                            "code": "batch_too_large",
                            "message": f"You can approve at most {self.MAX_BATCH_SIZE} submissions at once by explicit ID list. Use select_all_matching=true for larger sets.",
                            "details": None,
                        }
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        for sid in unique_ids:
            try:
                sub_uuid = uuid_lib.UUID(sid)
            except (ValueError, TypeError):
                failed.append({"id": sid, "reason": "Invalid submission ID format."})
                continue

            with transaction.atomic():
                submission = (
                    CodingSubmission.objects.select_for_update(of=("self",))
                    .select_related("batch__college", "locked_by")
                    .filter(id=sub_uuid)
                    .first()
                )
                if submission is None:
                    failed.append({"id": sid, "reason": "Submission not found."})
                    continue

                if submission.batch_id not in batch_ids:
                    failed.append({"id": sid, "reason": "You are not authorized to review this submission."})
                    continue

                if submission.status == CodingSubmission.Status.VERIFIED:
                    skipped.append({"id": sid, "reason": "Submission is already approved."})
                    continue

                if submission.status == CodingSubmission.Status.CHANGES_REQUESTED:
                    failed.append({"id": sid, "reason": "Rejected submissions cannot be approved via bulk approval."})
                    continue

                if submission.status != CodingSubmission.Status.PENDING_REVIEW:
                    failed.append({"id": sid, "reason": f"Submission is not eligible for approval (status: {submission.status})."})
                    continue

                if (
                    submission.locked_by_id
                    and submission.locked_by_id != request.user.id
                    and submission.lock_expires_at
                    and submission.lock_expires_at > now_utc
                ):
                    skipped.append({"id": sid, "reason": f"Currently locked for review by {submission.locked_by.full_name}."})
                    continue

                submission.status = CodingSubmission.Status.VERIFIED
                submission.reviewed_by = request.user
                submission.reviewed_at = now_utc
                submission.verified_by = request.user
                submission.verified_at = now_utc
                submission.tutor_feedback = ""
                submission.locked_by = None
                submission.locked_at = None
                submission.lock_expires_at = None
                submission.version += 1
                submission.save()

                CodingReviewHistory.objects.create(
                    submission=submission,
                    event_type=CodingReviewHistory.EventType.VERIFIED,
                    actor=request.user,
                    submission_url=submission.submission_url,
                    feedback="",
                )

                log_audit(
                    action=f"CODING_SUBMISSION_{CodingSubmission.Status.VERIFIED}",
                    target_type="CodingSubmission",
                    target_id=submission.id,
                    college_id=submission.batch.college_id,
                    batch_id=submission.batch_id,
                    before_data={"status": CodingSubmission.Status.PENDING_REVIEW},
                    after_data={
                        "status": CodingSubmission.Status.VERIFIED,
                        "feedback": "",
                        "bulk": True,
                        "select_all_matching": select_all_matching,
                    },
                    request=request,
                )
                approved_ids.append(sid)

        return Response(
            {
                "approved_count": len(approved_ids),
                "skipped_count": len(skipped),
                "failed_count": len(failed),
                "approved_ids": approved_ids,
                "skipped": skipped,
                "failed": failed,
            }
        )


class TutorBatchScheduleView(APIView):
    permission_classes = [IsTutorRole]

    def get(self, request):
        batch_ids = get_tutor_active_batch_ids(request.user)
        batch_id = request.query_params.get("batch")
        qs = BatchWorkingSchedule.objects.filter(batch_id__in=batch_ids).select_related("created_by", "batch")
        ov_qs = BatchHolidayOverride.objects.filter(batch_id__in=batch_ids).select_related("created_by", "batch")
        if batch_id:
            qs = qs.filter(batch_id=batch_id)
            ov_qs = ov_qs.filter(batch_id=batch_id)
        return Response(
            {
                "schedules": BatchWorkingScheduleSerializer(qs, many=True).data,
                "overrides": BatchHolidayOverrideSerializer(ov_qs, many=True).data,
            }
        )

    @transaction.atomic
    def post(self, request):
        batch_ids = set(str(b) for b in get_tutor_active_batch_ids(request.user))
        serializer = BatchWorkingScheduleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        batch = serializer.validated_data["batch"]
        if str(batch.id) not in batch_ids:
            return Response(
                {"error": {"code": "forbidden_batch", "message": "You are not assigned to this batch.", "details": None}},
                status=status.HTTP_403_FORBIDDEN,
            )

        today_local = get_batch_local_today(batch)
        effective_from = serializer.validated_data["effective_from"]
        if effective_from < today_local:
            return Response(
                {
                    "error": {
                        "code": "retroactive_schedule_forbidden",
                        "message": "Schedule changes cannot be applied retroactively to past dates.",
                        "details": None,
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        sched, created = BatchWorkingSchedule.objects.update_or_create(
            batch=batch,
            effective_from=effective_from,
            defaults={
                "saturday_working": serializer.validated_data["saturday_working"],
                "sunday_working": serializer.validated_data["sunday_working"],
                "created_by": request.user,
            },
        )
        log_audit(
            action="BATCH_SCHEDULE_CONFIGURED",
            target_type="BatchWorkingSchedule",
            target_id=sched.id,
            college_id=batch.college_id,
            batch_id=batch.id,
            after_data={
                "effective_from": effective_from.isoformat(),
                "saturday_working": sched.saturday_working,
                "sunday_working": sched.sunday_working,
            },
            request=request,
        )
        return Response(BatchWorkingScheduleSerializer(sched).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class TutorBatchHolidayOverrideView(APIView):
    permission_classes = [IsTutorRole]

    def get(self, request):
        batch_ids = get_tutor_active_batch_ids(request.user)
        qs = BatchHolidayOverride.objects.filter(batch_id__in=batch_ids).select_related("created_by", "batch")
        batch_id = request.query_params.get("batch")
        if batch_id:
            qs = qs.filter(batch_id=batch_id)
        return Response(BatchHolidayOverrideSerializer(qs, many=True).data)

    @transaction.atomic
    def post(self, request):
        batch_ids = set(str(b) for b in get_tutor_active_batch_ids(request.user))
        serializer = BatchHolidayOverrideSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        batch = serializer.validated_data["batch"]
        if str(batch.id) not in batch_ids:
            return Response(
                {"error": {"code": "forbidden_batch", "message": "You are not assigned to this batch.", "details": None}},
                status=status.HTTP_403_FORBIDDEN,
            )
        today_local = get_batch_local_today(batch)
        target_date = serializer.validated_data["date"]
        if target_date < today_local:
            return Response(
                {"error": {"code": "retroactive_override_forbidden", "message": "Cannot override past dates retroactively.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ov, created = BatchHolidayOverride.objects.update_or_create(
            batch=batch,
            date=target_date,
            defaults={
                "is_working": serializer.validated_data["is_working"],
                "reason": serializer.validated_data.get("reason", ""),
                "created_by": request.user,
            },
        )
        log_audit(
            action="BATCH_HOLIDAY_OVERRIDE_SET",
            target_type="BatchHolidayOverride",
            target_id=ov.id,
            college_id=batch.college_id,
            batch_id=batch.id,
            after_data={"date": target_date.isoformat(), "is_working": ov.is_working, "reason": ov.reason},
            request=request,
        )
        return Response(BatchHolidayOverrideSerializer(ov).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


def _authorize_batch_problem_pool_access(request, batch_id, *, require_mutable: bool = False):
    """Shared access helper: Superusers can access any batch; Tutors only assigned batches."""
    batch = get_object_or_404(Batch.objects.select_related("college"), id=batch_id)
    if request.user.role == User.Role.TUTOR:
        batch_ids = set(str(b) for b in get_tutor_active_batch_ids(request.user))
        if str(batch_id) not in batch_ids:
            return None, Response(
                {"error": {"code": "forbidden_batch", "message": "You are not assigned to this batch.", "details": None}},
                status=status.HTTP_403_FORBIDDEN,
            )
    elif request.user.role != User.Role.SUPERUSER:
        return None, Response(
            {"error": {"code": "forbidden", "message": "Only Superusers or assigned Tutors can access this problem pool.", "details": None}},
            status=status.HTTP_403_FORBIDDEN,
        )

    if require_mutable and batch.lifecycle_status in (
        Batch.LifecycleStatus.COMPLETED,
        Batch.LifecycleStatus.CANCELLED,
    ):
        return None, Response(
            {
                "error": {
                    "code": "batch_locked",
                    "message": f"Problem pool cannot be modified because batch '{batch.name}' has status {batch.lifecycle_status}.",
                    "details": {"lifecycle_status": batch.lifecycle_status},
                }
            },
            status=status.HTTP_409_CONFLICT,
        )
    return batch, None


class TutorBatchProblemPoolView(APIView):
    permission_classes = [IsSuperuserOrTutorRole]

    def get(self, request, batch_id):
        from datetime import date as dt_date

        batch, err = _authorize_batch_problem_pool_access(request, batch_id, require_mutable=False)
        if err is not None:
            return err
        start_date_param = request.query_params.get("start_date")
        start_date_override = None
        if start_date_param:
            try:
                start_date_override = dt_date.fromisoformat(str(start_date_param))
            except ValueError:
                return Response(
                    {"error": {"code": "invalid_date", "message": "Invalid start_date (YYYY-MM-DD).", "details": None}},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        reqs = calculate_batch_problem_requirements(batch, start_date=start_date_override)
        problems = list(BatchProblem.objects.filter(batch=batch).order_by("platform", "imported_at"))
        lc_idx = 0
        hr_idx = 0
        problem_rows = []
        for p in problems:
            if p.platform == CodingSubmission.Platform.LEETCODE:
                lc_idx += 1
                label = f"Problem {lc_idx}"
            else:
                hr_idx += 1
                label = f"Problem {hr_idx}"
            problem_rows.append(
                {
                    "id": str(p.id),
                    "platform": p.platform,
                    "label": label,
                    "problem_url": p.problem_url,
                    "is_validated": p.is_validated,
                    "imported_at": p.imported_at,
                }
            )
        jobs = ProblemPoolImportJob.objects.filter(batch=batch).select_related("uploaded_by").order_by("-created_at")[:10]
        return Response(
            {
                "batch": {
                    "id": str(batch.id),
                    "name": batch.name,
                    "code": batch.code,
                    "lifecycle_status": batch.lifecycle_status,
                    "planned_start_date": batch.planned_start_date,
                    "actual_start_date": batch.actual_start_date,
                    "end_date": batch.end_date,
                },
                "requirements": reqs,
                "problems": problem_rows[:300],
                "import_jobs": [
                    {
                        "id": str(j.id),
                        "original_filename": j.original_filename,
                        "status": j.status,
                        "total_rows": j.total_rows,
                        "valid_rows": j.valid_rows,
                        "created_count": j.created_count,
                        "duplicate_count": j.duplicate_count,
                        "invalid_count": j.invalid_count,
                        "uploaded_by_name": j.uploaded_by.full_name,
                        "created_at": j.created_at,
                    }
                    for j in jobs
                ],
            }
        )


class TutorBatchProblemParseView(APIView):
    permission_classes = [IsSuperuserOrTutorRole]

    def post(self, request, batch_id):
        import os
        import tempfile
        from apps.imports.services import parse_uploaded_tabular_file

        batch, err = _authorize_batch_problem_pool_access(request, batch_id, require_mutable=True)
        if err is not None:
            return err
        uploaded = request.FILES.get("file")
        if not uploaded:
            return Response(
                {"error": {"code": "missing_file", "message": "Upload a CSV or XLSX problem pool file.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        ext = os.path.splitext(uploaded.name or "")[1].lower()
        file_type = "XLSX" if ext in (".xlsx", ".xlsm") else "CSV"
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=ext or ".csv") as tmp:
                for chunk in uploaded.chunks():
                    tmp.write(chunk)
                tmp_path = tmp.name
            parsed = parse_uploaded_tabular_file(tmp_path, file_type)
        finally:
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)

        mapping = guess_problem_column_mapping(parsed["headers"])
        if request.data.get("platform_column"):
            mapping["platform"] = str(request.data["platform_column"])
        if request.data.get("problem_link_column"):
            mapping["problem_url"] = str(request.data["problem_link_column"])

        if not mapping["platform"] or not mapping["problem_url"]:
            return Response(
                {
                    "error": {
                        "code": "mapping_required",
                        "message": "File must contain Platform and Problem Link columns.",
                        "details": {"headers": parsed["headers"], "suggested_mapping": mapping},
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        validation = validate_problem_pool_rows(batch, parsed["rows"], mapping)
        job = ProblemPoolImportJob.objects.create(
            batch=batch,
            uploaded_by=request.user,
            original_filename=uploaded.name,
            file_type=file_type,
            status=ProblemPoolImportJob.Status.VALIDATED,
            total_rows=validation["summary"]["total_rows"],
            valid_rows=validation["summary"]["valid_rows"],
            duplicate_count=validation["summary"]["duplicate_rows"],
            invalid_count=validation["summary"]["invalid_rows"],
            preview_rows=validation["rows"][:500],
            error_rows=[r for r in validation["rows"] if r["status"] != "VALID"][:500],
        )
        return Response(
            {
                "job_id": str(job.id),
                "summary": validation["summary"],
                "rows": validation["rows"][:200],
                "requirements": calculate_batch_problem_requirements(batch),
            },
            status=status.HTTP_201_CREATED,
        )


class TutorBatchProblemConfirmView(APIView):
    permission_classes = [IsSuperuserOrTutorRole]

    @transaction.atomic
    def post(self, request, batch_id):
        from apps.accounts.notifications import notify_superadmins_batch_ready

        batch, err = _authorize_batch_problem_pool_access(request, batch_id, require_mutable=True)
        if err is not None:
            return err
        job_id = request.data.get("job_id")
        job = get_object_or_404(ProblemPoolImportJob.objects.select_for_update(), id=job_id, batch=batch)
        if job.status in (ProblemPoolImportJob.Status.COMPLETED, ProblemPoolImportJob.Status.PARTIAL):
            return Response(
                {"error": {"code": "already_confirmed", "message": "This problem import job was already confirmed.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )

        valid_rows = [r for r in (job.preview_rows or []) if r.get("status") == "VALID"]
        existing_urls = {
            (p, u.lower())
            for p, u in BatchProblem.objects.filter(batch=batch).values_list("platform", "problem_url")
        }
        to_create = []
        dup_runtime = 0
        for r in valid_rows:
            key = (r["platform"], r["problem_url"].lower())
            if key in existing_urls:
                dup_runtime += 1
                continue
            existing_urls.add(key)
            to_create.append(
                BatchProblem(
                    batch=batch,
                    platform=r["platform"],
                    problem_url=r["problem_url"],
                    import_job=job,
                    imported_by=request.user,
                    is_validated=True,
                )
            )
        if to_create:
            BatchProblem.objects.bulk_create(to_create, batch_size=500)

        job.created_count = len(to_create)
        job.duplicate_count += dup_runtime
        job.completed_at = timezone.now()
        job.status = (
            ProblemPoolImportJob.Status.COMPLETED
            if (job.invalid_count == 0 and job.duplicate_count == 0)
            else ProblemPoolImportJob.Status.PARTIAL
        )
        job.save()

        from apps.coding.pool_services import generate_student_assignments_for_batch
        from apps.organisations.models import Batch

        assignments_created = 0
        if batch.lifecycle_status == Batch.LifecycleStatus.ACTIVE:
            assignments_created = generate_student_assignments_for_batch(batch)

        reqs = calculate_batch_problem_requirements(batch)
        notify_superadmins_batch_ready(batch)
        log_audit(
            action="PROBLEM_POOL_IMPORTED",
            target_type="ProblemPoolImportJob",
            target_id=job.id,
            college_id=batch.college_id,
            batch_id=batch.id,
            after_data={
                "created_count": job.created_count,
                "assignments_created": assignments_created,
                "is_pool_complete": reqs.get("is_pool_complete"),
            },
            request=request,
        )
        return Response(
            {
                "job_id": str(job.id),
                "status": job.status,
                "created_count": job.created_count,
                "assignments_created": assignments_created,
                "requirements": reqs,
            }
        )


class TutorBatchProblemSampleCsvView(APIView):
    permission_classes = [IsSuperuserOrTutorRole]

    def get(self, request):
        from django.http import HttpResponse

        csv_text = (
            "Platform,Problem Link\n"
            "LEETCODE,https://leetcode.com/problems/two-sum/\n"
            "LEETCODE,https://leetcode.com/problems/valid-parentheses/\n"
            "HACKERRANK,https://www.hackerrank.com/challenges/solve-me-first/problem\n"
            "HACKERRANK,https://www.hackerrank.com/challenges/simple-array-sum/problem\n"
        )
        resp = HttpResponse(csv_text, content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="csl_problem_pool_template.csv"'
        return resp


class TutorBatchProblemSampleXlsxView(APIView):
    permission_classes = [IsSuperuserOrTutorRole]

    def get(self, request):
        import io
        import openpyxl
        from django.http import HttpResponse

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Problems"
        ws.append(["Platform", "Problem Link"])
        ws.append(["LEETCODE", "https://leetcode.com/problems/two-sum/"])
        ws.append(["LEETCODE", "https://leetcode.com/problems/valid-parentheses/"])
        ws.append(["HACKERRANK", "https://www.hackerrank.com/challenges/solve-me-first/problem"])
        ws.append(["HACKERRANK", "https://www.hackerrank.com/challenges/simple-array-sum/problem"])
        buf = io.BytesIO()
        wb.save(buf)
        resp = HttpResponse(
            buf.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        resp["Content-Disposition"] = 'attachment; filename="csl_problem_pool_template.xlsx"'
        return resp
