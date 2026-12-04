from rest_framework import serializers

from apps.audit.models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditLog
        fields = [
            "id",
            "actor",
            "actor_email",
            "actor_role",
            "action",
            "target_type",
            "target_id",
            "college_id",
            "batch_id",
            "before_data",
            "after_data",
            "request_id",
            "ip_address",
            "created_at",
        ]
        read_only_fields = fields
