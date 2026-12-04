import logging

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger(__name__)


def custom_exception_handler(exc, context):
    """Return structured, safe JSON errors without exposing stack traces."""
    if isinstance(exc, DjangoValidationError):
        exc = APIException(detail=exc.messages if hasattr(exc, "messages") else str(exc))
        exc.status_code = status.HTTP_400_BAD_REQUEST

    response = exception_handler(exc, context)

    if response is None:
        if isinstance(exc, IntegrityError):
            logger.warning("Database integrity error: %s", exc)
            return Response(
                {
                    "error": {
                        "code": "integrity_error",
                        "message": "A database constraint prevented this operation. Duplicate or conflicting record.",
                        "details": None,
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )
        logger.exception("Unhandled server exception", exc_info=exc)
        return Response(
            {
                "error": {
                    "code": "internal_server_error",
                    "message": "An unexpected error occurred. Please try again later.",
                    "details": None,
                }
            },
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    code = getattr(exc, "default_code", "error")
    detail = response.data
    if isinstance(detail, dict) and "detail" in detail and len(detail) == 1:
        message = str(detail["detail"])
        details = None
    elif isinstance(detail, dict):
        message = "Validation or request error."
        if "non_field_errors" in detail and isinstance(detail["non_field_errors"], list):
            message = str(detail["non_field_errors"][0])
        elif detail:
            first_key = next(iter(detail))
            first_val = detail[first_key]
            if isinstance(first_val, list) and first_val:
                message = f"{first_key}: {first_val[0]}" if first_key != "detail" else str(first_val[0])
            elif isinstance(first_val, str):
                message = first_val
        details = detail
    elif isinstance(detail, list) and detail:
        message = str(detail[0])
        details = detail
    else:
        message = str(detail)
        details = None

    response.data = {
        "error": {
            "code": str(code),
            "message": message,
            "details": details,
        }
    }
    return response
