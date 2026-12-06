from pathlib import Path
from urllib.parse import urlparse

from django.conf import settings
from rest_framework import serializers

from apps.projects.models import Project, ProjectAssignment, ProjectBatchAssignment, ProjectReviewHistory, ProjectSubmission

ALLOWED_PROJECT_EXTENSIONS = {".pdf", ".zip", ".png", ".jpg", ".jpeg", ".md", ".txt"}


class ProjectReviewHistorySerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.full_name", read_only=True)
    actor_role = serializers.CharField(source="actor.role", read_only=True)

    class Meta:
        model = ProjectReviewHistory
        fields = ["id", "event_type", "actor_name", "actor_role", "feedback", "created_at"]


class ProjectSubmissionSerializer(serializers.ModelSerializer):
    reviewed_by_name = serializers.CharField(source="reviewed_by.full_name", read_only=True, default=None)
    locked_by_name = serializers.CharField(source="locked_by.full_name", read_only=True, default=None)
    attachment_name = serializers.SerializerMethodField()
    review_history = ProjectReviewHistorySerializer(many=True, read_only=True)

    class Meta:
        model = ProjectSubmission
        fields = [
            "id",
            "assignment",
            "attempt_number",
            "github_url",
            "live_url",
            "description",
            "attachment",
            "attachment_name",
            "submitted_at",
            "status",
            "reviewed_by",
            "reviewed_by_name",
            "reviewed_at",
            "tutor_feedback",
            "locked_by",
            "locked_by_name",
            "lock_expires_at",
            "review_history",
        ]

    def get_attachment_name(self, obj):
        return Path(obj.attachment.name).name if obj.attachment else None


class ProjectSubmissionCreateSerializer(serializers.Serializer):
    github_url = serializers.URLField(max_length=500, required=False, allow_blank=True, default="")
    live_url = serializers.URLField(max_length=500, required=False, allow_blank=True, default="")
    description = serializers.CharField()
    attachment = serializers.FileField(required=False, allow_null=True)

    def validate(self, attrs):
        github = attrs.get("github_url", "").strip()
        live = attrs.get("live_url", "").strip()
        if not github and not live and not attrs.get("attachment"):
            raise serializers.ValidationError("Provide at least a GitHub repository URL, project URL, or file attachment.")
        if github:
            parsed = urlparse(github)
            host = (parsed.netloc or "").lower().split(":")[0]
            if host not in {"github.com", "www.github.com", "gitlab.com", "www.gitlab.com"}:
                raise serializers.ValidationError({"github_url": "Repository link must be a valid GitHub or GitLab URL."})
        attachment = attrs.get("attachment")
        if attachment:
            ext = Path(attachment.name).suffix.lower()
            if ext not in ALLOWED_PROJECT_EXTENSIONS:
                raise serializers.ValidationError(
                    {"attachment": f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_PROJECT_EXTENSIONS))}."}
                )
            if attachment.size > settings.MAX_UPLOAD_SIZE_BYTES:
                raise serializers.ValidationError(
                    {"attachment": f"File size exceeds {settings.MAX_UPLOAD_SIZE_MB} MB limit."}
                )
        return attrs


class ProjectAssignmentSerializer(serializers.ModelSerializer):
    project_title = serializers.CharField(source="project.title", read_only=True)
    project_description = serializers.CharField(source="project.description", read_only=True)
    project_instructions = serializers.CharField(source="project.instructions", read_only=True)
    reference_url = serializers.URLField(source="project.reference_url", read_only=True)
    due_date = serializers.SerializerMethodField()
    student_id = serializers.UUIDField(source="student.id", read_only=True)
    student_name = serializers.CharField(source="student.user.full_name", read_only=True)
    registration_number = serializers.CharField(source="student.registration_number", read_only=True)
    batch_id = serializers.UUIDField(source="batch.id", read_only=True)
    batch_name = serializers.CharField(source="batch.name", read_only=True)
    assigned_by_name = serializers.CharField(source="assigned_by.full_name", read_only=True)
    submissions = ProjectSubmissionSerializer(many=True, read_only=True)

    class Meta:
        model = ProjectAssignment
        fields = [
            "id",
            "project",
            "project_title",
            "project_description",
            "project_instructions",
            "reference_url",
            "due_date",
            "assignment_scope",
            "batch_assignment",
            "student_id",
            "student_name",
            "registration_number",
            "batch_id",
            "batch_name",
            "assigned_by_name",
            "assigned_at",
            "status",
            "submissions",
        ]

    def get_due_date(self, obj: ProjectAssignment):
        return obj.due_date or obj.project.due_date


class ProjectSerializer(serializers.ModelSerializer):
    created_by_name = serializers.CharField(source="created_by.full_name", read_only=True)
    assignments_count = serializers.IntegerField(source="assignments.count", read_only=True)
    batch_assignments_count = serializers.IntegerField(source="batch_assignments.count", read_only=True)
    assignment_scope = serializers.ChoiceField(
        choices=ProjectAssignment.Scope.choices,
        write_only=True,
        required=False,
        default=ProjectAssignment.Scope.INDIVIDUAL,
    )
    student_id = serializers.UUIDField(write_only=True, required=False, allow_null=True)
    batch_id = serializers.UUIDField(write_only=True, required=False, allow_null=True)

    class Meta:
        model = Project
        fields = [
            "id",
            "title",
            "description",
            "instructions",
            "reference_url",
            "due_date",
            "created_by",
            "created_by_name",
            "assignments_count",
            "batch_assignments_count",
            "assignment_scope",
            "student_id",
            "batch_id",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_by", "created_at", "updated_at"]


class ProjectReviewDecisionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(
        choices=[ProjectSubmission.Status.APPROVED, ProjectSubmission.Status.CHANGES_REQUESTED]
    )
    feedback = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs):
        if attrs["decision"] == ProjectSubmission.Status.CHANGES_REQUESTED and not attrs["feedback"].strip():
            raise serializers.ValidationError({"feedback": "Feedback is required when requesting project changes."})
        return attrs
