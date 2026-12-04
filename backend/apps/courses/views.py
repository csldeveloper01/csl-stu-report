from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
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
    Course,
    CourseSubtopic,
    CourseTopic,
    StudentTopicProgress,
    TopicReviewHistory,
)
from apps.courses.serializers import (
    BatchCourseAssignmentSummarySerializer,
    CourseListSerializer,
    CourseSerializer,
    CourseSubtopicSerializer,
    CourseTopicSerializer,
    StudentTopicProgressSerializer,
    TopicApprovalDecisionSerializer,
    TopicReviewHistorySerializer,
)
from apps.organisations.models import Batch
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
        course = get_object_or_404(Course.objects.select_for_update(), id=pk)
        tutor_batch_ids = set(str(b) for b in get_tutor_active_batch_ids(request.user))
        # Must be creator or assigned to an already-linked batch of this course
        if course.created_by_id != request.user.id and not BatchCourseAssignment.objects.filter(
            course=course, batch_id__in=tutor_batch_ids
        ).exists():
            raise PermissionDenied("You do not have permission to assign this course.")

        batch_id = request.data.get("batch_id")
        if not batch_id:
            return Response(
                {"error": {"code": "missing_batch", "message": "batch_id is required.", "details": None}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if str(batch_id) not in tutor_batch_ids:
            return Response(
                {"error": {"code": "forbidden_batch", "message": "You can only assign courses to batches assigned to you.", "details": None}},
                status=status.HTTP_403_FORBIDDEN,
            )
        batch = get_object_or_404(Batch.objects.select_related("department"), id=batch_id, is_active=True)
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
        log_audit(
            action="COURSE_ASSIGNED_TO_BATCH",
            target_type="BatchCourseAssignment",
            target_id=assignment.id,
            college_id=batch.department.college_id,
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
            StudentTopicProgress.objects.select_for_update().select_related("locked_by"),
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
                "assignment__batch__department", "topic", "locked_by"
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
        log_audit(
            action=f"COURSE_TOPIC_{decision}",
            target_type="StudentTopicProgress",
            target_id=progress.id,
            college_id=progress.assignment.batch.department.college_id,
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
) -> dict:
    topics = list(assignment.course.topics.all())
    total_topics = len(topics)
    if progress_rows is None:
        progress_rows = list(StudentTopicProgress.objects.filter(student=student, assignment=assignment))
    status_map = {p.topic_id: p for p in progress_rows}

    approved = sum(1 for t in topics if t.id in status_map and status_map[t.id].status == StudentTopicProgress.Status.COMPLETED)
    pending = sum(1 for t in topics if t.id in status_map and status_map[t.id].status == StudentTopicProgress.Status.PENDING_APPROVAL)
    changes = sum(1 for t in topics if t.id in status_map and status_map[t.id].status == StudentTopicProgress.Status.CHANGES_REQUESTED)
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
    """Batch-load student course assignments and topic progress without N+1 queries."""
    assignments = list(
        BatchCourseAssignment.objects.filter(batch=student.batch, is_active=True)
        .select_related("course__created_by", "assigned_by")
        .prefetch_related("course__topics")
    )
    progress_by_assign: dict = {}
    for p in StudentTopicProgress.objects.filter(student=student, assignment__in=assignments):
        progress_by_assign.setdefault(p.assignment_id, []).append(p)

    data = []
    for assignment in assignments:
        stats = _calculate_student_course_stats(
            student, assignment, progress_rows=progress_by_assign.get(assignment.id, [])
        )
        data.append(
            {
                "assignment_id": str(assignment.id),
                "course_id": str(assignment.course_id),
                "title": assignment.course.title,
                "description": assignment.course.description,
                "learning_objectives": assignment.course.learning_objectives,
                "created_by_name": assignment.course.created_by.full_name,
                "assigned_at": assignment.assigned_at,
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

        topics_payload = []
        for topic in assignment.course.topics.all().order_by("order_index", "created_at"):
            prog = prog_map.get(topic.id)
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
                "stats": _calculate_student_course_stats(student, assignment, progress_rows=progress_qs),
                "topics": topics_payload,
            }
        )


class StudentTopicCompleteRequestView(APIView):
    permission_classes = [IsStudentRole]

    @transaction.atomic
    def post(self, request, assignment_id, topic_id):
        student = request.user.student_profile
        assignment = get_object_or_404(
            BatchCourseAssignment.objects.select_related("batch__department", "course"),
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
        if progress.status == StudentTopicProgress.Status.COMPLETED:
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
        log_audit(
            action="COURSE_TOPIC_COMPLETION_REQUESTED",
            target_type="StudentTopicProgress",
            target_id=progress.id,
            college_id=student.batch.department.college_id,
            batch_id=student.batch_id,
            after_data={"course_id": str(assignment.course_id), "topic_id": str(topic.id), "event": event_type},
            request=request,
        )
        return Response(StudentTopicProgressSerializer(progress).data)
