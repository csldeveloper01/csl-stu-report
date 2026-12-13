from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, generics, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsStudentRole, IsTutorRole
from apps.audit.services import log_audit
from apps.coding.views import validate_active_review_lock
from apps.courses.models import (
    BatchCourseAssignment,
    BatchTopicCompletion,
    BatchTopicCompletionHistory,
    Course,
    CourseCompletionHistory,
    CourseSubtopic,
    CourseTopic,
    StudentCourseCompletion,
    StudentTopicProgress,
    TopicReviewHistory,
)
from apps.courses.serializers import (
    BatchCourseAssignSerializer,
    BatchCourseAssignmentSummarySerializer,
    BatchTopicCompletionSerializer,
    CourseCompletionDecisionSerializer,
    CourseCompletionHistorySerializer,
    CourseListSerializer,
    CourseSerializer,
    CourseSubtopicSerializer,
    CourseTopicSerializer,
    StudentCourseCompletionSerializer,
    StudentTopicProgressSerializer,
    TopicApprovalDecisionSerializer,
    TopicReviewHistorySerializer,
)
from apps.courses.services import (
    BATCH_COMPLETION_THRESHOLD,
    calculate_batch_completion_percentage,
    is_batch_threshold_met,
    sync_assignment_batch_topics,
    sync_batch_topic_completion,
)
from apps.organisations.models import Batch
from apps.students.models import StudentProfile
from apps.tutors.utils import get_tutor_active_batch_ids


def _lock_and_assert_course_editable(course_id, user) -> Course:
    """Acquire row lock on Course inside transaction and verify creator + unlocked state."""
    course = get_object_or_404(Course.objects.select_for_update(), id=course_id)
    if course.created_by_id != user.id:
        raise PermissionDenied("Only the course creator can modify an unassigned course.")
    if BatchCourseAssignment.objects.filter(course=course).exists():
        raise ValidationError(
            {
                "detail": "This course is locked because it has already been assigned to one or more batches. Duplicate the course to make edits."
            }
        )
    return course


class TutorCourseViewSet(viewsets.ModelViewSet):
    """Tutor CRUD for topic-based courses with strict post-assignment immutability."""

    permission_classes = [IsTutorRole]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["title", "description"]
    ordering_fields = ["created_at", "title"]

    def get_queryset(self):
        tutor_batches = get_tutor_active_batch_ids(self.request.user)
        return (
            Course.objects.filter(
                Q(created_by=self.request.user) | Q(batch_assignments__batch_id__in=tutor_batches)
            )
            .distinct()
            .annotate(
                topics_count=Count("topics", distinct=True),
                assignments_count=Count("batch_assignments", distinct=True),
            )
            .prefetch_related("topics__subtopics", "batch_assignments__batch", "batch_assignments__assigned_by")
            .order_by("-created_at")
        )

    def get_serializer_class(self):
        if self.action == "list":
            return CourseListSerializer
        return CourseSerializer

    def perform_create(self, serializer):
        course = serializer.save(created_by=self.request.user)
        log_audit(
            action="COURSE_CREATED",
            target_type="Course",
            target_id=course.id,
            after_data={"title": course.title},
            request=self.request,
        )

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        course = _lock_and_assert_course_editable(kwargs.get("pk") or self.get_object().id, request.user)
        before = {"title": course.title, "description": course.description, "learning_objectives": course.learning_objectives}
        serializer = self.get_serializer(course, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()
        log_audit(
            action="COURSE_UPDATED",
            target_type="Course",
            target_id=updated.id,
            before_data=before,
            after_data={"title": updated.title, "description": updated.description},
            request=request,
        )
        return Response(serializer.data)

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        course = _lock_and_assert_course_editable(kwargs.get("pk") or self.get_object().id, request.user)
        course_id = course.id
        course.delete()
        log_audit(
            action="COURSE_DELETED",
            target_type="Course",
            target_id=course_id,
            request=request,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def duplicate(self, request, pk=None):
        """Clone an existing (possibly locked) course into a new editable course."""
        source = get_object_or_404(Course.objects.prefetch_related("topics__subtopics"), id=pk)
        tutor_batches = set(get_tutor_active_batch_ids(request.user))
        assigned_batches = set(source.batch_assignments.values_list("batch_id", flat=True))
        if source.created_by_id != request.user.id and not (tutor_batches & assigned_batches):
            raise PermissionDenied("You do not have permission to duplicate this course.")

        new_course = Course.objects.create(
            title=f"{source.title} (Copy)",
            description=source.description,
            learning_objectives=source.learning_objectives,
            created_by=request.user,
        )
        for topic in source.topics.all().order_by("order_index", "created_at"):
            new_topic = CourseTopic.objects.create(
                course=new_course,
                title=topic.title,
                description=topic.description,
                learning_content=topic.learning_content,
                order_index=topic.order_index,
            )
            for sub in topic.subtopics.all().order_by("order_index", "created_at"):
                CourseSubtopic.objects.create(
                    topic=new_topic,
                    title=sub.title,
                    content=sub.content,
                    order_index=sub.order_index,
                )

        log_audit(
            action="COURSE_DUPLICATED",
            target_type="Course",
            target_id=new_course.id,
            after_data={"source_course_id": str(source.id), "title": new_course.title},
            request=request,
        )
        return Response(CourseSerializer(new_course).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="topics")
    @transaction.atomic
    def add_topic(self, request, pk=None):
        course = _lock_and_assert_course_editable(pk, request.user)
        serializer = CourseTopicSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order_index = serializer.validated_data.get("order_index")
        if order_index is None:
            order_index = course.topics.count()
        topic = serializer.save(course=course, order_index=order_index)
        return Response(CourseTopicSerializer(topic).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["patch", "delete"], url_path="topics/(?P<topic_id>[^/.]+)")
    @transaction.atomic
    def manage_topic(self, request, pk=None, topic_id=None):
        course = _lock_and_assert_course_editable(pk, request.user)
        topic = get_object_or_404(CourseTopic, id=topic_id, course=course)
        if request.method == "DELETE":
            topic.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        serializer = CourseTopicSerializer(topic, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    @action(detail=True, methods=["post"], url_path="reorder-topics")
    @transaction.atomic
    def reorder_topics(self, request, pk=None):
        course = _lock_and_assert_course_editable(pk, request.user)
        topic_ids = request.data.get("topic_ids")
        if not isinstance(topic_ids, list):
            return Response(
                {"error": {"code": "invalid_payload", "message": "Provide topic_ids as an ordered list.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        existing_ids = set(str(t.id) for t in course.topics.all())
        if set(str(x) for x in topic_ids) != existing_ids:
            return Response(
                {"error": {"code": "invalid_topics", "message": "topic_ids must include all topics in this course.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        for idx, tid in enumerate(topic_ids):
            CourseTopic.objects.filter(id=tid, course=course).update(order_index=idx)
        return Response(CourseSerializer(self.get_object()).data)

    @action(detail=True, methods=["post"], url_path="topics/(?P<topic_id>[^/.]+)/subtopics")
    @transaction.atomic
    def add_subtopic(self, request, pk=None, topic_id=None):
        course = _lock_and_assert_course_editable(pk, request.user)
        topic = get_object_or_404(CourseTopic, id=topic_id, course=course)
        serializer = CourseSubtopicSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order_index = serializer.validated_data.get("order_index")
        if order_index is None:
            order_index = topic.subtopics.count()
        sub = serializer.save(topic=topic, order_index=order_index)
        return Response(CourseSubtopicSerializer(sub).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["patch", "delete"], url_path="topics/(?P<topic_id>[^/.]+)/subtopics/(?P<subtopic_id>[^/.]+)")
    @transaction.atomic
    def manage_subtopic(self, request, pk=None, topic_id=None, subtopic_id=None):
        course = _lock_and_assert_course_editable(pk, request.user)
        topic = get_object_or_404(CourseTopic, id=topic_id, course=course)
        sub = get_object_or_404(CourseSubtopic, id=subtopic_id, topic=topic)
        if request.method == "DELETE":
            sub.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        serializer = CourseSubtopicSerializer(sub, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    @action(detail=True, methods=["post"], url_path="topics/(?P<topic_id>[^/.]+)/reorder-subtopics")
    @transaction.atomic
    def reorder_subtopics(self, request, pk=None, topic_id=None):
        course = _lock_and_assert_course_editable(pk, request.user)
        topic = get_object_or_404(CourseTopic, id=topic_id, course=course)
        subtopic_ids = request.data.get("subtopic_ids")
        if not isinstance(subtopic_ids, list):
            return Response(
                {"error": {"code": "invalid_payload", "message": "Provide subtopic_ids as an ordered list.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        existing_ids = set(str(s.id) for s in topic.subtopics.all())
        if set(str(x) for x in subtopic_ids) != existing_ids:
            return Response(
                {"error": {"code": "invalid_subtopics", "message": "subtopic_ids must include all subtopics in this topic.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        for idx, sid in enumerate(subtopic_ids):
            CourseSubtopic.objects.filter(id=sid, topic=topic).update(order_index=idx)
        return Response(CourseTopicSerializer(topic).data)

    @action(detail=True, methods=["post"], url_path="assign-batch")
    @transaction.atomic
    def assign_batch(self, request, pk=None):
        import uuid

        try:
            course_uuid = uuid.UUID(str(pk))
        except (ValueError, TypeError):
            return Response(
                {"error": {"code": "invalid_course", "message": "Invalid course identifier.", "details": None}},
                status=status.HTTP_404_NOT_FOUND,
            )

        course = get_object_or_404(Course.objects.select_for_update(), id=course_uuid)
        tutor_batch_ids = set(str(b) for b in get_tutor_active_batch_ids(request.user))
        # Must be creator or assigned to an already-linked batch of this course
        if course.created_by_id != request.user.id and not BatchCourseAssignment.objects.filter(
            course=course, batch_id__in=tutor_batch_ids
        ).exists():
            raise PermissionDenied("You do not have permission to assign this course.")

        serializer = BatchCourseAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        batch_id = serializer.validated_data["batch_id"]

        if str(batch_id) not in tutor_batch_ids:
            return Response(
                {"error": {"code": "forbidden_batch", "message": "You can only assign courses to batches assigned to you.", "details": None}},
                status=status.HTTP_403_FORBIDDEN,
            )
        batch = get_object_or_404(Batch.objects.select_related("college"), id=batch_id)
        if batch.lifecycle_status in (Batch.LifecycleStatus.COMPLETED, Batch.LifecycleStatus.CANCELLED):
            return Response(
                {
                    "error": {
                        "code": "batch_unavailable",
                        "message": f"Courses cannot be assigned to a {batch.lifecycle_status.lower()} batch.",
                        "details": None,
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not course.topics.exists():
            return Response(
                {"error": {"code": "empty_course", "message": "Add at least one topic before assigning the course to a batch.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if BatchCourseAssignment.objects.filter(course=course, batch=batch).exists():
            return Response(
                {"error": {"code": "duplicate_assignment", "message": "This course is already assigned to the selected batch.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )

        assignment = BatchCourseAssignment.objects.create(
            course=course,
            batch=batch,
            assigned_by=request.user,
            is_active=True,
        )
        sync_assignment_batch_topics(assignment)
        log_audit(
            action="COURSE_ASSIGNED_TO_BATCH",
            target_type="BatchCourseAssignment",
            target_id=assignment.id,
            college_id=batch.college_id,
            batch_id=batch.id,
            after_data={"course_id": str(course.id), "course_title": course.title, "batch_code": batch.code},
            request=request,
        )
        return Response(BatchCourseAssignmentSummarySerializer(assignment).data, status=status.HTTP_201_CREATED)


class TutorTopicApprovalListView(generics.ListAPIView):
    permission_classes = [IsTutorRole]
    serializer_class = StudentTopicProgressSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["status", "assignment__batch", "assignment__course", "student"]
    search_fields = ["student__user__full_name", "student__registration_number", "topic__title", "assignment__course__title"]
    ordering_fields = ["submitted_at", "status"]

    def get_queryset(self):
        batch_ids = get_tutor_active_batch_ids(self.request.user)
        return (
            StudentTopicProgress.objects.filter(assignment__batch_id__in=batch_ids)
            .exclude(status=StudentTopicProgress.Status.NOT_STARTED)
            .select_related(
                "student__user",
                "assignment__batch",
                "assignment__course",
                "topic",
                "reviewed_by",
                "locked_by",
            )
            .prefetch_related("review_history__actor")
            .order_by("-submitted_at")
        )


class TutorTopicAcquireLockView(APIView):
    permission_classes = [IsTutorRole]

    @transaction.atomic
    def post(self, request, pk):
        batch_ids = get_tutor_active_batch_ids(request.user)
        progress = get_object_or_404(
            StudentTopicProgress.objects.select_for_update(),
            id=pk,
            assignment__batch_id__in=batch_ids,
        )
        if progress.status != StudentTopicProgress.Status.PENDING_APPROVAL:
            return Response(
                {"error": {"code": "not_pending", "message": f"Topic request is already {progress.status}.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )
        now_utc = timezone.now()
        if (
            progress.locked_by_id
            and progress.locked_by_id != request.user.id
            and progress.lock_expires_at
            and progress.lock_expires_at > now_utc
        ):
            return Response(
                {"error": {"code": "review_locked", "message": f"Currently being reviewed by {progress.locked_by.full_name}.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )
        progress.locked_by = request.user
        progress.locked_at = now_utc
        progress.lock_expires_at = now_utc + timedelta(minutes=settings.REVIEW_LOCK_MINUTES)
        progress.save(update_fields=["locked_by", "locked_at", "lock_expires_at", "updated_at"])
        return Response(StudentTopicProgressSerializer(progress).data)


class TutorTopicReleaseLockView(APIView):
    permission_classes = [IsTutorRole]

    @transaction.atomic
    def post(self, request, pk):
        batch_ids = get_tutor_active_batch_ids(request.user)
        progress = get_object_or_404(
            StudentTopicProgress.objects.select_for_update(),
            id=pk,
            assignment__batch_id__in=batch_ids,
        )
        if progress.locked_by_id == request.user.id:
            progress.locked_by = None
            progress.locked_at = None
            progress.lock_expires_at = None
            progress.save(update_fields=["locked_by", "locked_at", "lock_expires_at", "updated_at"])
        return Response(StudentTopicProgressSerializer(progress).data)


class TutorTopicApprovalReviewView(APIView):
    permission_classes = [IsTutorRole]

    @transaction.atomic
    def post(self, request, pk):
        batch_ids = get_tutor_active_batch_ids(request.user)
        progress = get_object_or_404(
            StudentTopicProgress.objects.select_for_update().select_related(
                "assignment__batch__college", "topic"
            ),
            id=pk,
            assignment__batch_id__in=batch_ids,
        )
        serializer = TopicApprovalDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        decision = serializer.validated_data["decision"]
        feedback = serializer.validated_data.get("feedback", "").strip()

        if progress.status != StudentTopicProgress.Status.PENDING_APPROVAL:
            return Response(
                {"error": {"code": "already_reviewed", "message": f"Cannot review topic in {progress.status} state.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )
        now_utc = timezone.now()
        lock_err = validate_active_review_lock(progress, request.user, now_utc)
        if lock_err is not None:
            return lock_err

        progress.status = decision
        progress.reviewed_by = request.user
        progress.reviewed_at = now_utc
        progress.tutor_feedback = feedback
        progress.locked_by = None
        progress.locked_at = None
        progress.lock_expires_at = None
        progress.save()

        TopicReviewHistory.objects.create(
            progress=progress,
            event_type=(
                TopicReviewHistory.EventType.APPROVED
                if decision == StudentTopicProgress.Status.COMPLETED
                else TopicReviewHistory.EventType.CHANGES_REQUESTED
            ),
            actor=request.user,
            notes=feedback,
        )
        sync_batch_topic_completion(progress.assignment, progress.topic, actor=request.user)
        log_audit(
            action=f"COURSE_TOPIC_{decision}",
            target_type="StudentTopicProgress",
            target_id=progress.id,
            college_id=progress.assignment.batch.college_id,
            batch_id=progress.assignment.batch_id,
            before_data={"status": StudentTopicProgress.Status.PENDING_APPROVAL},
            after_data={"status": decision, "topic_id": str(progress.topic_id), "feedback": feedback},
            request=request,
        )
        return Response(StudentTopicProgressSerializer(progress).data)


def _calculate_student_course_stats(
    student,
    assignment: BatchCourseAssignment,
    progress_rows: list[StudentTopicProgress] | None = None,
    batch_completed_topic_ids: set | None = None,
) -> dict:
    topics = list(assignment.course.topics.all())
    total_topics = len(topics)
    if progress_rows is None:
        progress_rows = list(StudentTopicProgress.objects.filter(student=student, assignment=assignment))
    if batch_completed_topic_ids is None:
        batch_completed_topic_ids = set(
            BatchTopicCompletion.objects.filter(
                assignment=assignment, status=BatchTopicCompletion.Status.COMPLETED
            ).values_list("topic_id", flat=True)
        )
    status_map = {p.topic_id: p for p in progress_rows}

    approved = sum(
        1
        for t in topics
        if (t.id in batch_completed_topic_ids)
        or (t.id in status_map and status_map[t.id].status == StudentTopicProgress.Status.COMPLETED)
    )
    pending = sum(
        1
        for t in topics
        if t.id not in batch_completed_topic_ids
        and t.id in status_map
        and status_map[t.id].status == StudentTopicProgress.Status.PENDING_APPROVAL
    )
    changes = sum(
        1
        for t in topics
        if t.id not in batch_completed_topic_ids
        and t.id in status_map
        and status_map[t.id].status == StudentTopicProgress.Status.CHANGES_REQUESTED
    )
    not_started = total_topics - (approved + pending + changes)
    completion_pct = round((approved / total_topics) * 100, 1) if total_topics > 0 else 0.0

    return {
        "total_topics": total_topics,
        "approved_topics": approved,
        "pending_approvals": pending,
        "changes_requested": changes,
        "not_started_topics": not_started,
        "official_completion_percentage": completion_pct,
    }


def build_student_courses_summary(student) -> list[dict]:
    """Batch-load student course assignments, topic progress, and course completion approvals without N+1 queries."""
    assignments = list(
        BatchCourseAssignment.objects.filter(batch=student.batch, is_active=True)
        .select_related("course__created_by", "assigned_by")
        .prefetch_related("course__topics")
    )
    progress_by_assign: dict = {}
    for p in StudentTopicProgress.objects.filter(student=student, assignment__in=assignments):
        progress_by_assign.setdefault(p.assignment_id, []).append(p)

    batch_completed_by_assign: dict = {}
    for assign_id, topic_id in BatchTopicCompletion.objects.filter(
        assignment__in=assignments,
        status=BatchTopicCompletion.Status.COMPLETED,
    ).values_list("assignment_id", "topic_id"):
        batch_completed_by_assign.setdefault(assign_id, set()).add(topic_id)

    completions_by_assign = {
        c.assignment_id: c
        for c in StudentCourseCompletion.objects.filter(student=student, assignment__in=assignments)
        .select_related("reviewed_by", "approved_by")
    }

    data = []
    for assignment in assignments:
        stats = _calculate_student_course_stats(
            student,
            assignment,
            progress_rows=progress_by_assign.get(assignment.id, []),
            batch_completed_topic_ids=batch_completed_by_assign.get(assignment.id, set()),
        )
        comp = completions_by_assign.get(assignment.id)
        data.append(
            {
                "assignment_id": str(assignment.id),
                "course_id": str(assignment.course_id),
                "title": assignment.course.title,
                "description": assignment.course.description,
                "learning_objectives": assignment.course.learning_objectives,
                "created_by_name": assignment.course.created_by.full_name,
                "assigned_at": assignment.assigned_at,
                "completion_status": comp.status if comp else StudentCourseCompletion.Status.IN_PROGRESS,
                "completion_request_id": str(comp.id) if comp else None,
                "completion_submitted_at": comp.submitted_at if comp else None,
                "completion_approved_at": comp.approved_at if comp else None,
                "completion_approved_by_name": comp.approved_by.full_name if (comp and comp.approved_by) else None,
                "completion_feedback": comp.tutor_feedback if comp else "",
                **stats,
            }
        )
    return data


class StudentCourseListView(APIView):
    permission_classes = [IsStudentRole]

    def get(self, request):
        return Response(build_student_courses_summary(request.user.student_profile))


class StudentCourseDetailView(APIView):
    permission_classes = [IsStudentRole]

    def get(self, request, assignment_id):
        student = request.user.student_profile
        assignment = get_object_or_404(
            BatchCourseAssignment.objects.select_related("course__created_by").prefetch_related(
                "course__topics__subtopics"
            ),
            id=assignment_id,
            batch=student.batch,
            is_active=True,
        )
        progress_qs = list(
            StudentTopicProgress.objects.filter(student=student, assignment=assignment)
            .select_related("reviewed_by")
            .prefetch_related("review_history__actor")
        )
        prog_map = {p.topic_id: p for p in progress_qs}
        batch_topic_map = {
            b.topic_id: b
            for b in BatchTopicCompletion.objects.filter(assignment=assignment).select_related("approved_by")
        }
        batch_completed_ids = {
            tid for tid, btc in batch_topic_map.items() if btc.status == BatchTopicCompletion.Status.COMPLETED
        }
        completion = (
            StudentCourseCompletion.objects.filter(student=student, assignment=assignment)
            .select_related("reviewed_by", "approved_by")
            .prefetch_related("history__actor")
            .first()
        )

        topics_payload = []
        for topic in assignment.course.topics.all().order_by("order_index", "created_at"):
            prog = prog_map.get(topic.id)
            btc = batch_topic_map.get(topic.id)
            topics_payload.append(
                {
                    "id": str(topic.id),
                    "title": topic.title,
                    "description": topic.description,
                    "learning_content": topic.learning_content,
                    "order_index": topic.order_index,
                    "subtopics": CourseSubtopicSerializer(
                        topic.subtopics.all().order_by("order_index", "created_at"), many=True
                    ).data,
                    "batch_completion": (
                        {
                            "status": btc.status,
                            "submitted_students_count": btc.submitted_students_count,
                            "total_students_count": btc.total_students_count,
                            "completion_percentage": float(btc.completion_percentage),
                            "approved_by_name": btc.approved_by.full_name if btc.approved_by else None,
                            "approved_at": btc.approved_at,
                        }
                        if btc
                        else {
                            "status": BatchTopicCompletion.Status.AWAITING_THRESHOLD,
                            "submitted_students_count": 0,
                            "total_students_count": 0,
                            "completion_percentage": 0.0,
                            "approved_by_name": None,
                            "approved_at": None,
                        }
                    ),
                    "progress": {
                        "id": str(prog.id) if prog else None,
                        "status": prog.status if prog else StudentTopicProgress.Status.NOT_STARTED,
                        "student_notes": prog.student_notes if prog else "",
                        "submitted_at": prog.submitted_at if prog else None,
                        "reviewed_at": prog.reviewed_at if prog else None,
                        "reviewed_by_name": prog.reviewed_by.full_name if (prog and prog.reviewed_by) else None,
                        "tutor_feedback": prog.tutor_feedback if prog else "",
                        "review_history": TopicReviewHistorySerializer(prog.review_history.all(), many=True).data if prog else [],
                    },
                }
            )

        return Response(
            {
                "assignment_id": str(assignment.id),
                "course_id": str(assignment.course_id),
                "title": assignment.course.title,
                "description": assignment.course.description,
                "learning_objectives": assignment.course.learning_objectives,
                "created_by_name": assignment.course.created_by.full_name,
                "assigned_at": assignment.assigned_at,
                "stats": _calculate_student_course_stats(
                    student,
                    assignment,
                    progress_rows=progress_qs,
                    batch_completed_topic_ids=batch_completed_ids,
                ),
                "completion_request": (
                    {
                        "id": str(completion.id),
                        "status": completion.status,
                        "student_notes": completion.student_notes,
                        "submitted_at": completion.submitted_at,
                        "reviewed_at": completion.reviewed_at,
                        "reviewed_by_name": completion.reviewed_by.full_name if completion.reviewed_by else None,
                        "approved_at": completion.approved_at,
                        "approved_by_name": completion.approved_by.full_name if completion.approved_by else None,
                        "tutor_feedback": completion.tutor_feedback,
                        "history": CourseCompletionHistorySerializer(completion.history.all(), many=True).data,
                    }
                    if completion
                    else {
                        "id": None,
                        "status": StudentCourseCompletion.Status.IN_PROGRESS,
                        "student_notes": "",
                        "submitted_at": None,
                        "reviewed_at": None,
                        "reviewed_by_name": None,
                        "approved_at": None,
                        "approved_by_name": None,
                        "tutor_feedback": "",
                        "history": [],
                    }
                ),
                "topics": topics_payload,
            }
        )


class StudentCourseCompletionRequestView(APIView):
    """Submit or resubmit an overall course completion request once all topics are completed or submitted."""

    permission_classes = [IsStudentRole]

    @transaction.atomic
    def post(self, request, assignment_id):
        student = request.user.student_profile
        assignment = get_object_or_404(
            BatchCourseAssignment.objects.select_related("batch__college", "course").prefetch_related("course__topics"),
            id=assignment_id,
            batch=student.batch,
            is_active=True,
        )
        progress_rows = list(StudentTopicProgress.objects.filter(student=student, assignment=assignment))
        stats = _calculate_student_course_stats(student, assignment, progress_rows=progress_rows)
        if stats["total_topics"] == 0:
            return Response(
                {"error": {"code": "empty_course", "message": "Course has no topics configured.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if stats["not_started_topics"] > 0 or stats["changes_requested"] > 0:
            return Response(
                {
                    "error": {
                        "code": "incomplete_topics",
                        "message": "Complete all required course topics before submitting a course completion request.",
                        "details": stats,
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        completion, _ = StudentCourseCompletion.objects.select_for_update().get_or_create(
            student=student,
            assignment=assignment,
            defaults={"status": StudentCourseCompletion.Status.IN_PROGRESS},
        )
        if completion.status == StudentCourseCompletion.Status.COMPLETED:
            return Response(
                {"error": {"code": "already_completed", "message": "This course has already been approved and completed.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if completion.status == StudentCourseCompletion.Status.PENDING_TUTOR_APPROVAL:
            return Response(
                {"error": {"code": "already_pending", "message": "Course completion request is already awaiting tutor approval.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        notes = (request.data.get("student_notes") or "").strip()
        event_type = (
            CourseCompletionHistory.EventType.RESUBMITTED
            if completion.status == StudentCourseCompletion.Status.CHANGES_REQUESTED
            else CourseCompletionHistory.EventType.REQUESTED
        )
        now_utc = timezone.now()
        completion.status = StudentCourseCompletion.Status.PENDING_TUTOR_APPROVAL
        completion.student_notes = notes
        completion.submitted_at = now_utc
        completion.locked_by = None
        completion.locked_at = None
        completion.lock_expires_at = None
        completion.save()

        CourseCompletionHistory.objects.create(
            completion=completion,
            event_type=event_type,
            actor=request.user,
            notes=notes,
        )
        log_audit(
            action="COURSE_COMPLETION_REQUESTED",
            target_type="StudentCourseCompletion",
            target_id=completion.id,
            college_id=student.batch.college_id,
            batch_id=student.batch_id,
            after_data={"course_id": str(assignment.course_id), "event": event_type, "status": completion.status},
            request=request,
        )
        return Response(StudentCourseCompletionSerializer(completion).data, status=status.HTTP_200_OK)


class TutorCourseCompletionListView(generics.ListAPIView):
    """List course-level completion requests scoped strictly to the tutor's active batches."""

    permission_classes = [IsTutorRole]
    serializer_class = StudentCourseCompletionSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["status", "assignment__batch", "assignment__course", "student"]
    search_fields = ["student__user__full_name", "student__registration_number", "assignment__course__title"]
    ordering_fields = ["submitted_at", "status"]

    def get_queryset(self):
        batch_ids = get_tutor_active_batch_ids(self.request.user)
        return (
            StudentCourseCompletion.objects.filter(assignment__batch_id__in=batch_ids)
            .select_related(
                "student__user",
                "assignment__batch",
                "assignment__course",
                "reviewed_by",
                "approved_by",
                "locked_by",
            )
            .prefetch_related("assignment__course__topics", "history__actor")
            .order_by("-submitted_at")
        )

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        batch_ids = get_tutor_active_batch_ids(self.request.user)
        progress_map: dict = {}
        for p in StudentTopicProgress.objects.filter(assignment__batch_id__in=batch_ids):
            progress_map.setdefault((p.student_id, p.assignment_id), []).append(p)
        ctx["progress_map"] = progress_map
        return ctx


class TutorCourseCompletionDetailView(APIView):
    """Detailed course completion review view with completed/pending topics and history."""

    permission_classes = [IsTutorRole]

    def get(self, request, pk):
        batch_ids = get_tutor_active_batch_ids(request.user)
        completion = get_object_or_404(
            StudentCourseCompletion.objects.select_related(
                "student__user",
                "assignment__batch__college",
                "assignment__course",
                "reviewed_by",
                "approved_by",
                "locked_by",
            ).prefetch_related("assignment__course__topics", "history__actor"),
            id=pk,
            assignment__batch_id__in=batch_ids,
        )
        progress_rows = list(
            StudentTopicProgress.objects.filter(student=completion.student, assignment=completion.assignment)
            .select_related("topic", "reviewed_by")
        )
        prog_by_topic = {p.topic_id: p for p in progress_rows}

        completed_topics = []
        pending_topics = []
        changes_topics = []
        not_started_topics = []

        for topic in completion.assignment.course.topics.all().order_by("order_index", "created_at"):
            prog = prog_by_topic.get(topic.id)
            item = {
                "topic_id": str(topic.id),
                "title": topic.title,
                "status": prog.status if prog else StudentTopicProgress.Status.NOT_STARTED,
                "submitted_at": prog.submitted_at if prog else None,
                "reviewed_at": prog.reviewed_at if prog else None,
            }
            if prog and prog.status == StudentTopicProgress.Status.COMPLETED:
                completed_topics.append(item)
            elif prog and prog.status == StudentTopicProgress.Status.PENDING_APPROVAL:
                pending_topics.append(item)
            elif prog and prog.status == StudentTopicProgress.Status.CHANGES_REQUESTED:
                changes_topics.append(item)
            else:
                not_started_topics.append(item)

        stats = _calculate_student_course_stats(
            completion.student, completion.assignment, progress_rows=progress_rows
        )
        serialized = StudentCourseCompletionSerializer(completion).data
        return Response(
            {
                **serialized,
                "completed_topics": completed_topics,
                "pending_topics": pending_topics,
                "changes_requested_topics": changes_topics,
                "not_started_topics": not_started_topics,
                "overall_completion_percentage": (
                    100.0 if completion.status == StudentCourseCompletion.Status.COMPLETED else stats["official_completion_percentage"]
                ),
                "stats": stats,
            }
        )


class TutorCourseCompletionAcquireLockView(APIView):
    permission_classes = [IsTutorRole]

    @transaction.atomic
    def post(self, request, pk):
        batch_ids = get_tutor_active_batch_ids(request.user)
        completion = get_object_or_404(
            StudentCourseCompletion.objects.select_for_update(),
            id=pk,
            assignment__batch_id__in=batch_ids,
        )
        if completion.status != StudentCourseCompletion.Status.PENDING_TUTOR_APPROVAL:
            return Response(
                {"error": {"code": "not_pending", "message": f"Course completion request is already {completion.status}.", "details": None}},
                status=status.HTTP_409_CONFLICT,
            )
        now_utc = timezone.now()
        if (
            completion.locked_by_id
            and completion.locked_by_id != request.user.id
            and completion.lock_expires_at
            and completion.lock_expires_at > now_utc
        ):
            return Response(
                {
                    "error": {
                        "code": "review_locked",
                        "message": f"Currently being reviewed by {completion.locked_by.full_name}.",
                        "details": None,
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )
        completion.locked_by = request.user
        completion.locked_at = now_utc
        completion.lock_expires_at = now_utc + timedelta(minutes=settings.REVIEW_LOCK_MINUTES)
        completion.save(update_fields=["locked_by", "locked_at", "lock_expires_at", "updated_at"])
        return Response(StudentCourseCompletionSerializer(completion).data)


class TutorCourseCompletionReleaseLockView(APIView):
    permission_classes = [IsTutorRole]

    @transaction.atomic
    def post(self, request, pk):
        batch_ids = get_tutor_active_batch_ids(request.user)
        completion = get_object_or_404(
            StudentCourseCompletion.objects.select_for_update(),
            id=pk,
            assignment__batch_id__in=batch_ids,
        )
        if completion.locked_by_id == request.user.id:
            completion.locked_by = None
            completion.locked_at = None
            completion.lock_expires_at = None
            completion.save(update_fields=["locked_by", "locked_at", "lock_expires_at", "updated_at"])
        return Response(StudentCourseCompletionSerializer(completion).data)


class TutorCourseCompletionReviewView(APIView):
    permission_classes = [IsTutorRole]

    @transaction.atomic
    def post(self, request, pk):
        batch_ids = get_tutor_active_batch_ids(request.user)
        completion = get_object_or_404(
            StudentCourseCompletion.objects.select_for_update().select_related(
                "assignment__batch__college", "assignment__course", "student"
            ),
            id=pk,
            assignment__batch_id__in=batch_ids,
        )
        serializer = CourseCompletionDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        decision = serializer.validated_data["decision"]
        feedback = serializer.validated_data.get("feedback", "").strip()

        if completion.status != StudentCourseCompletion.Status.PENDING_TUTOR_APPROVAL:
            return Response(
                {
                    "error": {
                        "code": "already_reviewed",
                        "message": f"Cannot review course completion in {completion.status} state.",
                        "details": None,
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )

        now_utc = timezone.now()
        lock_err = validate_active_review_lock(completion, request.user, now_utc)
        if lock_err is not None:
            return lock_err

        completion.status = decision
        completion.reviewed_by = request.user
        completion.reviewed_at = now_utc
        completion.tutor_feedback = feedback
        if decision == StudentCourseCompletion.Status.COMPLETED:
            completion.approved_by = request.user
            completion.approved_at = now_utc
            # Approve any remaining pending topic approvals cleanly when the course itself is approved
            pending_topics = list(
                StudentTopicProgress.objects.select_for_update().filter(
                    student=completion.student,
                    assignment=completion.assignment,
                    status=StudentTopicProgress.Status.PENDING_APPROVAL,
                )
            )
            for p in pending_topics:
                p.status = StudentTopicProgress.Status.COMPLETED
                p.reviewed_by = request.user
                p.reviewed_at = now_utc
                p.locked_by = None
                p.locked_at = None
                p.lock_expires_at = None
                p.save()
                TopicReviewHistory.objects.create(
                    progress=p,
                    event_type=TopicReviewHistory.EventType.APPROVED,
                    actor=request.user,
                    notes=feedback or "Approved via overall course completion.",
                )

        completion.locked_by = None
        completion.locked_at = None
        completion.lock_expires_at = None
        completion.save()

        CourseCompletionHistory.objects.create(
            completion=completion,
            event_type=(
                CourseCompletionHistory.EventType.APPROVED
                if decision == StudentCourseCompletion.Status.COMPLETED
                else CourseCompletionHistory.EventType.REJECTED
            ),
            actor=request.user,
            notes=feedback,
        )
        log_audit(
            action=(
                "COURSE_COMPLETION_APPROVED"
                if decision == StudentCourseCompletion.Status.COMPLETED
                else "COURSE_COMPLETION_REJECTED"
            ),
            target_type="StudentCourseCompletion",
            target_id=completion.id,
            college_id=completion.assignment.batch.college_id,
            batch_id=completion.assignment.batch_id,
            before_data={"status": StudentCourseCompletion.Status.PENDING_TUTOR_APPROVAL},
            after_data={"status": decision, "course_id": str(completion.assignment.course_id), "feedback": feedback},
            request=request,
        )
        return Response(StudentCourseCompletionSerializer(completion).data)


class StudentTopicCompleteRequestView(APIView):
    permission_classes = [IsStudentRole]

    @transaction.atomic
    def post(self, request, assignment_id, topic_id):
        student = request.user.student_profile
        assignment = get_object_or_404(
            BatchCourseAssignment.objects.select_related("batch__college", "course"),
            id=assignment_id,
            batch=student.batch,
            is_active=True,
        )
        topic = get_object_or_404(CourseTopic, id=topic_id, course=assignment.course)
        notes = (request.data.get("student_notes") or "").strip()

        progress, _ = StudentTopicProgress.objects.select_for_update().get_or_create(
            student=student,
            assignment=assignment,
            topic=topic,
            defaults={"status": StudentTopicProgress.Status.NOT_STARTED},
        )
        batch_btc = BatchTopicCompletion.objects.filter(
            assignment=assignment, topic=topic, status=BatchTopicCompletion.Status.COMPLETED
        ).first()
        if batch_btc is not None or progress.status == StudentTopicProgress.Status.COMPLETED:
            return Response(
                {"error": {"code": "already_completed", "message": "This topic has already been approved.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if progress.status == StudentTopicProgress.Status.PENDING_APPROVAL:
            return Response(
                {"error": {"code": "already_pending", "message": "Completion request is already awaiting tutor approval.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        event_type = (
            TopicReviewHistory.EventType.RESUBMITTED
            if progress.status == StudentTopicProgress.Status.CHANGES_REQUESTED
            else TopicReviewHistory.EventType.REQUESTED
        )
        progress.status = StudentTopicProgress.Status.PENDING_APPROVAL
        progress.student_notes = notes
        progress.submitted_at = timezone.now()
        progress.locked_by = None
        progress.locked_at = None
        progress.lock_expires_at = None
        progress.save()

        TopicReviewHistory.objects.create(
            progress=progress,
            event_type=event_type,
            actor=request.user,
            notes=notes,
        )
        batch_completion = sync_batch_topic_completion(assignment, topic, actor=request.user)
        log_audit(
            action="COURSE_TOPIC_COMPLETION_REQUESTED",
            target_type="StudentTopicProgress",
            target_id=progress.id,
            college_id=student.batch.college_id,
            batch_id=student.batch_id,
            after_data={"course_id": str(assignment.course_id), "topic_id": str(topic.id), "event": event_type},
            request=request,
        )
        payload = StudentTopicProgressSerializer(progress).data
        payload["batch_completion"] = BatchTopicCompletionSerializer(batch_completion).data
        return Response(payload)


class TutorBatchCourseCompletionListView(APIView):
    """List assigned batch-course pairs with topic thresholds & overall completion counts."""

    permission_classes = [IsTutorRole]

    def get(self, request):
        batch_ids = get_tutor_active_batch_ids(request.user)
        assignments = list(
            BatchCourseAssignment.objects.filter(batch_id__in=batch_ids, is_active=True)
            .select_related("batch__college", "course")
            .prefetch_related("course__topics")
            .order_by("batch__name", "course__title")
        )
        student_counts = dict(
            StudentProfile.objects.filter(batch_id__in=batch_ids, user__is_active=True)
            .values("batch_id")
            .annotate(cnt=Count("id"))
            .values_list("batch_id", "cnt")
        )

        rows = []
        for assignment in assignments:
            records = sync_assignment_batch_topics(assignment)
            total_topics = len(records)
            completed_count = sum(1 for r in records if r.status == BatchTopicCompletion.Status.COMPLETED)
            eligible_count = sum(1 for r in records if r.status == BatchTopicCompletion.Status.ELIGIBLE_FOR_APPROVAL)
            awaiting_count = sum(1 for r in records if r.status == BatchTopicCompletion.Status.AWAITING_THRESHOLD)
            overall_pct = round((completed_count / total_topics) * 100, 2) if total_topics > 0 else 0.0

            rows.append(
                {
                    "assignment_id": str(assignment.id),
                    "batch_id": str(assignment.batch_id),
                    "batch_name": assignment.batch.name,
                    "batch_code": assignment.batch.code,
                    "department_name": ", ".join(d.name for d in assignment.batch.departments.all()),
                    "college_name": assignment.batch.college.name,
                    "course_id": str(assignment.course_id),
                    "course_title": assignment.course.title,
                    "course_description": assignment.course.description,
                    "total_students": student_counts.get(assignment.batch_id, 0),
                    "total_topics": total_topics,
                    "topics_completed_count": completed_count,
                    "topics_eligible_count": eligible_count,
                    "topics_awaiting_count": awaiting_count,
                    "overall_course_progress": overall_pct,
                    "is_course_completed": total_topics > 0 and completed_count == total_topics,
                    "threshold_percentage": BATCH_COMPLETION_THRESHOLD,
                }
            )
        return Response(rows)


class TutorBatchCourseCompletionDetailView(APIView):
    """Detailed topic, subtopic, 75% threshold, and student submission breakdown for a batch course assignment."""

    permission_classes = [IsTutorRole]

    def get(self, request, assignment_id):
        batch_ids = get_tutor_active_batch_ids(request.user)
        assignment = get_object_or_404(
            BatchCourseAssignment.objects.select_related("batch__college", "course").prefetch_related(
                "course__topics__subtopics"
            ),
            id=assignment_id,
            batch_id__in=batch_ids,
            is_active=True,
        )
        records = sync_assignment_batch_topics(assignment)
        record_by_topic = {
            r.topic_id: r
            for r in BatchTopicCompletion.objects.filter(assignment=assignment)
            .select_related("approved_by")
            .prefetch_related("history__actor")
        }
        # Preserve original synced list if any record wasn't refetched cleanly
        if not record_by_topic:
            record_by_topic = {r.topic_id: r for r in records}

        active_students = list(
            StudentProfile.objects.filter(batch=assignment.batch, user__is_active=True)
            .select_related("user")
            .order_by("registration_number")
        )
        progress_rows = StudentTopicProgress.objects.filter(
            assignment=assignment, student__in=active_students
        ).select_related("student__user")
        progress_map = {(p.topic_id, p.student_id): p for p in progress_rows}

        topics_payload = []
        completed_topics = 0
        eligible_topics = 0
        awaiting_topics = 0

        for topic in assignment.course.topics.all().order_by("order_index", "created_at"):
            btc = record_by_topic[topic.id]
            if btc.status == BatchTopicCompletion.Status.COMPLETED:
                completed_topics += 1
            elif btc.status == BatchTopicCompletion.Status.ELIGIBLE_FOR_APPROVAL:
                eligible_topics += 1
            else:
                awaiting_topics += 1

            submitted_students = []
            pending_students = []
            for st in active_students:
                prog = progress_map.get((topic.id, st.id))
                st_status = prog.status if prog else StudentTopicProgress.Status.NOT_STARTED
                entry = {
                    "student_id": str(st.id),
                    "full_name": st.user.full_name,
                    "registration_number": st.registration_number,
                    "email": st.user.email,
                    "status": st_status,
                    "submitted_at": prog.submitted_at if prog else None,
                    "student_notes": prog.student_notes if prog else "",
                }
                if st_status in (StudentTopicProgress.Status.PENDING_APPROVAL, StudentTopicProgress.Status.COMPLETED):
                    submitted_students.append(entry)
                else:
                    pending_students.append(entry)

            topics_payload.append(
                {
                    "topic_id": str(topic.id),
                    "title": topic.title,
                    "description": topic.description,
                    "learning_content": topic.learning_content,
                    "order_index": topic.order_index,
                    "subtopics": CourseSubtopicSerializer(
                        topic.subtopics.all().order_by("order_index", "created_at"), many=True
                    ).data,
                    "batch_completion": BatchTopicCompletionSerializer(btc).data,
                    "submitted_students": submitted_students,
                    "pending_students": pending_students,
                }
            )

        total_topics = len(topics_payload)
        return Response(
            {
                "assignment_id": str(assignment.id),
                "batch_id": str(assignment.batch_id),
                "batch_name": assignment.batch.name,
                "batch_code": assignment.batch.code,
                "department_name": ", ".join(d.name for d in assignment.batch.departments.all()),
                "college_name": assignment.batch.college.name,
                "course_id": str(assignment.course_id),
                "course_title": assignment.course.title,
                "course_description": assignment.course.description,
                "total_students": len(active_students),
                "total_topics": total_topics,
                "topics_completed_count": completed_topics,
                "topics_eligible_count": eligible_topics,
                "topics_awaiting_count": awaiting_topics,
                "overall_course_progress": round((completed_topics / total_topics) * 100, 2) if total_topics > 0 else 0.0,
                "is_course_completed": total_topics > 0 and completed_topics == total_topics,
                "threshold_percentage": BATCH_COMPLETION_THRESHOLD,
                "topics": topics_payload,
            }
        )


class TutorBatchTopicApproveView(APIView):
    """Explicit tutor approval marking a batch topic COMPLETED once >= 75% of active batch students submitted."""

    permission_classes = [IsTutorRole]

    @transaction.atomic
    def post(self, request, assignment_id, topic_id):
        batch_ids = get_tutor_active_batch_ids(request.user)
        assignment = get_object_or_404(
            BatchCourseAssignment.objects.select_for_update().select_related("batch__college", "course"),
            id=assignment_id,
            batch_id__in=batch_ids,
            is_active=True,
        )
        topic = get_object_or_404(CourseTopic, id=topic_id, course=assignment.course)

        btc, _ = BatchTopicCompletion.objects.select_for_update().get_or_create(
            assignment=assignment,
            topic=topic,
            defaults={
                "batch": assignment.batch,
                "course": assignment.course,
                "status": BatchTopicCompletion.Status.AWAITING_THRESHOLD,
            },
        )
        if btc.status == BatchTopicCompletion.Status.COMPLETED:
            return Response(
                {
                    "error": {
                        "code": "duplicate_approval",
                        "message": "This topic has already been marked complete for this batch.",
                        "details": None,
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )

        total_students = StudentProfile.objects.filter(batch=assignment.batch, user__is_active=True).count()
        submitted_count = (
            StudentTopicProgress.objects.filter(
                assignment=assignment,
                topic=topic,
                student__batch=assignment.batch,
                student__user__is_active=True,
                status__in=[
                    StudentTopicProgress.Status.PENDING_APPROVAL,
                    StudentTopicProgress.Status.COMPLETED,
                ],
            )
            .values("student_id")
            .distinct()
            .count()
        )
        pct = calculate_batch_completion_percentage(submitted_count, total_students)

        if not is_batch_threshold_met(submitted_count, total_students):
            btc.submitted_students_count = submitted_count
            btc.total_students_count = total_students
            btc.completion_percentage = pct
            btc.status = BatchTopicCompletion.Status.AWAITING_THRESHOLD
            btc.save(
                update_fields=[
                    "submitted_students_count",
                    "total_students_count",
                    "completion_percentage",
                    "status",
                    "updated_at",
                ]
            )
            return Response(
                {
                    "error": {
                        "code": "threshold_not_reached",
                        "message": (
                            f"Batch submission threshold not met ({submitted_count}/{total_students}, {pct}%). "
                            f"At least {BATCH_COMPLETION_THRESHOLD}% is required before tutor approval."
                        ),
                        "details": {
                            "submitted_students_count": submitted_count,
                            "total_students_count": total_students,
                            "completion_percentage": float(pct),
                            "required_percentage": BATCH_COMPLETION_THRESHOLD,
                        },
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        now_utc = timezone.now()
        notes = (request.data.get("notes") or "").strip()
        btc.submitted_students_count = submitted_count
        btc.total_students_count = total_students
        btc.completion_percentage = pct
        btc.status = BatchTopicCompletion.Status.COMPLETED
        btc.approved_by = request.user
        btc.approved_at = now_utc
        btc.notes = notes
        btc.save()

        BatchTopicCompletionHistory.objects.create(
            batch_topic=btc,
            event_type=BatchTopicCompletionHistory.EventType.APPROVED,
            actor=request.user,
            submitted_students_count=submitted_count,
            total_students_count=total_students,
            completion_percentage=pct,
            notes=notes or f"Approved at {pct}% ({submitted_count}/{total_students} students).",
        )
        log_audit(
            action="BATCH_TOPIC_COMPLETION_APPROVED",
            target_type="BatchTopicCompletion",
            target_id=btc.id,
            college_id=assignment.batch.college_id,
            batch_id=assignment.batch_id,
            before_data={"status": BatchTopicCompletion.Status.ELIGIBLE_FOR_APPROVAL},
            after_data={
                "status": BatchTopicCompletion.Status.COMPLETED,
                "course_id": str(assignment.course_id),
                "topic_id": str(topic.id),
                "submitted_students_count": submitted_count,
                "total_students_count": total_students,
                "completion_percentage": float(pct),
            },
            request=request,
        )
        return Response(BatchTopicCompletionSerializer(btc).data, status=status.HTTP_200_OK)
