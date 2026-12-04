from rest_framework import serializers

from apps.courses.models import (
    BatchCourseAssignment,
    Course,
    CourseSubtopic,
    CourseTopic,
    StudentTopicProgress,
    TopicReviewHistory,
)


class CourseSubtopicSerializer(serializers.ModelSerializer):
    class Meta:
        model = CourseSubtopic
        fields = ["id", "topic", "title", "content", "order_index", "created_at", "updated_at"]
        read_only_fields = ["id", "topic", "created_at", "updated_at"]


class CourseTopicSerializer(serializers.ModelSerializer):
    subtopics = CourseSubtopicSerializer(many=True, read_only=True)

    class Meta:
        model = CourseTopic
        fields = ["id", "course", "title", "description", "learning_content", "order_index", "subtopics", "created_at", "updated_at"]
        read_only_fields = ["id", "course", "created_at", "updated_at"]


class BatchCourseAssignmentSummarySerializer(serializers.ModelSerializer):
    batch_name = serializers.CharField(source="batch.name", read_only=True)
    batch_code = serializers.CharField(source="batch.code", read_only=True)
    assigned_by_name = serializers.CharField(source="assigned_by.full_name", read_only=True)

    class Meta:
        model = BatchCourseAssignment
        fields = ["id", "batch", "batch_name", "batch_code", "assigned_by_name", "assigned_at", "is_active"]


class CourseSerializer(serializers.ModelSerializer):
    created_by_name = serializers.CharField(source="created_by.full_name", read_only=True)
    is_locked = serializers.BooleanField(read_only=True)
    topics_count = serializers.IntegerField(source="topics.count", read_only=True)
    topics = CourseTopicSerializer(many=True, read_only=True)
    batch_assignments = BatchCourseAssignmentSummarySerializer(many=True, read_only=True)

    class Meta:
        model = Course
        fields = [
            "id",
            "title",
            "description",
            "learning_objectives",
            "created_by",
            "created_by_name",
            "is_locked",
            "topics_count",
            "topics",
            "batch_assignments",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_by", "is_locked", "created_at", "updated_at"]


class CourseListSerializer(serializers.ModelSerializer):
    created_by_name = serializers.CharField(source="created_by.full_name", read_only=True)
    is_locked = serializers.SerializerMethodField()
    topics_count = serializers.IntegerField(read_only=True, default=0)
    assignments_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Course
        fields = [
            "id",
            "title",
            "description",
            "learning_objectives",
            "created_by",
            "created_by_name",
            "is_locked",
            "topics_count",
            "assignments_count",
            "created_at",
            "updated_at",
        ]

    def get_is_locked(self, obj):
        return getattr(obj, "assignments_count", 0) > 0 or obj.is_locked


class TopicReviewHistorySerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.full_name", read_only=True)
    actor_role = serializers.CharField(source="actor.role", read_only=True)

    class Meta:
        model = TopicReviewHistory
        fields = ["id", "event_type", "actor_name", "actor_role", "notes", "created_at"]


class StudentTopicProgressSerializer(serializers.ModelSerializer):
    student_id = serializers.UUIDField(source="student.id", read_only=True)
    student_name = serializers.CharField(source="student.user.full_name", read_only=True)
    registration_number = serializers.CharField(source="student.registration_number", read_only=True)
    batch_id = serializers.UUIDField(source="assignment.batch_id", read_only=True)
    batch_name = serializers.CharField(source="assignment.batch.name", read_only=True)
    course_id = serializers.UUIDField(source="assignment.course_id", read_only=True)
    course_title = serializers.CharField(source="assignment.course.title", read_only=True)
    topic_title = serializers.CharField(source="topic.title", read_only=True)
    reviewed_by_name = serializers.CharField(source="reviewed_by.full_name", read_only=True, default=None)
    locked_by_name = serializers.CharField(source="locked_by.full_name", read_only=True, default=None)
    review_history = TopicReviewHistorySerializer(many=True, read_only=True)

    class Meta:
        model = StudentTopicProgress
        fields = [
            "id",
            "student_id",
            "student_name",
            "registration_number",
            "batch_id",
            "batch_name",
            "course_id",
            "course_title",
            "topic",
            "topic_title",
            "status",
            "student_notes",
            "submitted_at",
            "reviewed_by",
            "reviewed_by_name",
            "reviewed_at",
            "tutor_feedback",
            "locked_by",
            "locked_by_name",
            "lock_expires_at",
            "review_history",
        ]


class TopicApprovalDecisionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(
        choices=[StudentTopicProgress.Status.COMPLETED, StudentTopicProgress.Status.CHANGES_REQUESTED]
    )
    feedback = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs):
        if attrs["decision"] == StudentTopicProgress.Status.CHANGES_REQUESTED and not attrs["feedback"].strip():
            raise serializers.ValidationError({"feedback": "Feedback is required when requesting changes."})
        return attrs
