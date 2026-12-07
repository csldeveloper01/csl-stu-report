import uuid
from typing import Any

from apps.audit.models import AuditLog

SENSITIVE_KEYS = {
    "password",
    "new_password",
    "confirm_password",
    "current_password",
    "initial_password",
    "generated_initial_password",
    "token",
    "refresh",
    "access",
    "secret",
    "api_key",
}


def _sanitize(data: Any) -> Any:
    if isinstance(data, dict):
        return {
            k: "[REDACTED]" if k.lower() in SENSITIVE_KEYS else _sanitize(v)
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [_sanitize(item) for item in data]
    if isinstance(data, uuid.UUID):
        return str(data)
    return data


def _extract_ip(request) -> str | None:
    if request is None:
        return None
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def log_audit(
    *,
    actor=None,
    action: str,
    target_type: str,
    target_id: Any,
    college_id: Any = None,
    batch_id: Any = None,
    before_data: dict | None = None,
    after_data: dict | None = None,
    request=None,
) -> AuditLog:
    """Create an immutable audit log entry safely without logging credentials."""
    if actor is None and request is not None and getattr(request, "user", None) and request.user.is_authenticated:
        actor = request.user

    req_id = ""
    if request is not None:
        req_id = request.META.get("HTTP_X_REQUEST_ID", "")[:64]

    return AuditLog.objects.create(
        actor=actor if (actor and getattr(actor, "is_authenticated", False)) else None,
        actor_email=(getattr(actor, "email", None) or "") if actor else "",
        actor_role=(getattr(actor, "role", None) or "") if actor else "",
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        college_id=college_id,
        batch_id=batch_id,
        before_data=_sanitize(before_data) if before_data is not None else None,
        after_data=_sanitize(after_data) if after_data is not None else None,
        request_id=req_id,
        ip_address=_extract_ip(request),
    )
