from django.utils import timezone
from rest_framework import serializers

from apps.imports.models import ImportJob, ImportRow
from apps.imports.services import normalize_department_name

STALE_PROCESSING_SECONDS = 180


class ImportRowSerializer(serializers.ModelSerializer):
    department_name = serializers.SerializerMethodField()

    class Meta:
        model = ImportRow
        fields = [
            "id",
            "row_number",
            "full_name",
            "registration_number",
            "email",
            "department_name",
            "status",
            "error_message",
            "created_student",
        ]

    def get_department_name(self, obj: ImportRow) -> str:
        dept_col = (obj.job.column_mapping or {}).get("department", "")
        if not dept_col or not isinstance(obj.raw_data, dict):
            return ""
        return normalize_department_name(obj.raw_data.get(dept_col, ""))


class ImportJobSerializer(serializers.ModelSerializer):
    uploaded_by_name = serializers.CharField(source="uploaded_by.full_name", read_only=True)
    college_name = serializers.CharField(source="college.name", read_only=True, default=None)
    department_name = serializers.CharField(source="department.name", read_only=True, default=None)
    batch_name = serializers.CharField(source="batch.name", read_only=True, default=None)
    batch_code = serializers.CharField(source="batch.code", read_only=True, default=None)
    is_stale_processing = serializers.SerializerMethodField()

    def get_is_stale_processing(self, obj) -> bool:
        if obj.status != ImportJob.Status.PROCESSING:
            return False
        if not obj.processing_started_at:
            return True
        return (timezone.now() - obj.processing_started_at).total_seconds() >= STALE_PROCESSING_SECONDS

    class Meta:
        model = ImportJob
        fields = [
            "id",
            "uploaded_by_name",
            "original_filename",
            "file_type",
            "detected_encoding",
            "detected_delimiter",
            "available_sheets",
            "selected_sheet",
            "headers",
            "column_mapping",
            "college",
            "college_name",
            "department",
            "department_name",
            "batch",
            "batch_name",
            "batch_code",
            "new_batch_name",
            "status",
            "total_rows",
            "valid_rows",
            "created_count",
            "failed_count",
            "skipped_count",
            "created_at",
            "processing_started_at",
            "completed_at",
            "last_error",
            "is_stale_processing",
        ]


class ImportValidateRequestSerializer(serializers.Serializer):
    sheet_name = serializers.CharField(required=False, allow_blank=True, default="")
    column_mapping = serializers.DictField(child=serializers.CharField(allow_blank=True))
    college_id = serializers.UUIDField()
    department_id = serializers.UUIDField(required=False, allow_null=True)
    batch_id = serializers.UUIDField(required=False, allow_null=True)
    new_batch_name = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs):
        if not attrs.get("batch_id") and not attrs.get("new_batch_name", "").strip():
            raise serializers.ValidationError("Select an existing batch or enter a new batch name.")
        return attrs
