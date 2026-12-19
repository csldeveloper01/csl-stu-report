import os
import re
import uuid
from datetime import date

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings
from rest_framework.exceptions import ValidationError


class StorageConfigurationError(RuntimeError):
    """Raised when Neon Object Storage credentials or bucket are not configured."""


class StorageOperationError(RuntimeError):
    """Raised when an S3 operation against Neon Object Storage fails."""


ALLOWED_IMAGE_SIGNATURES = (
    ("image/jpeg", "jpg", lambda b: b.startswith(b"\xff\xd8\xff")),
    ("image/png", "png", lambda b: b.startswith(b"\x89PNG\r\n\x1a\n")),
    ("image/webp", "webp", lambda b: len(b) >= 12 and b[:4] == b"RIFF" and b[8:12] == b"WEBP"),
)


def sanitize_filename(raw_name: str) -> str:
    base = os.path.basename(raw_name or "photo")
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base).strip("._")
    return (cleaned[:120] or "photo")


def validate_and_inspect_image(uploaded_file) -> tuple[bytes, str, str, str]:
    """Validate non-empty size and actual magic-byte image signature; never trust client MIME."""
    max_bytes = getattr(settings, "ATTENDANCE_PHOTO_MAX_SIZE_MB", 5) * 1024 * 1024
    if uploaded_file is None:
        raise ValidationError({"photo": "Attendance photograph file is required."})
    if uploaded_file.size == 0:
        raise ValidationError({"photo": "Uploaded photograph file is empty."})
    if uploaded_file.size > max_bytes:
        limit_mb = getattr(settings, "ATTENDANCE_PHOTO_MAX_SIZE_MB", 5)
        raise ValidationError({"photo": f"Photograph exceeds maximum allowed size of {limit_mb} MB."})

    data = uploaded_file.read()
    if len(data) > max_bytes:
        limit_mb = getattr(settings, "ATTENDANCE_PHOTO_MAX_SIZE_MB", 5)
        raise ValidationError({"photo": f"Photograph exceeds maximum allowed size of {limit_mb} MB."})

    detected_mime = None
    detected_ext = None
    for mime, ext, matcher in ALLOWED_IMAGE_SIGNATURES:
        if matcher(data):
            detected_mime = mime
            detected_ext = ext
            break

    if not detected_mime or not detected_ext:
        raise ValidationError({"photo": "Unsupported or invalid image file. Upload a valid JPEG, PNG, or WebP photograph."})

    safe_name = sanitize_filename(getattr(uploaded_file, "name", f"photo.{detected_ext}"))
    return data, detected_mime, detected_ext, safe_name


def build_attendance_object_key(tutor_id, target_date: date, ext: str) -> str:
    return f"attendance-photos/{tutor_id}/{target_date.isoformat()}/{uuid.uuid4().hex}.{ext}"


def get_s3_client():
    endpoint = getattr(settings, "NEON_STORAGE_ENDPOINT_URL", "")
    access_key = getattr(settings, "NEON_STORAGE_ACCESS_KEY_ID", "")
    secret_key = getattr(settings, "NEON_STORAGE_SECRET_ACCESS_KEY", "")
    region = getattr(settings, "NEON_STORAGE_REGION", "auto") or "auto"
    bucket = getattr(settings, "NEON_STORAGE_BUCKET_NAME", "")

    if not (endpoint and access_key and secret_key and bucket):
        raise StorageConfigurationError(
            "Neon Object Storage is not configured. Set NEON_STORAGE_ENDPOINT_URL, "
            "NEON_STORAGE_ACCESS_KEY_ID, NEON_STORAGE_SECRET_ACCESS_KEY, and NEON_STORAGE_BUCKET_NAME."
        )

    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=region,
        config=Config(s3={"addressing_style": "path"}, signature_version="s3v4"),
    )


def upload_private_object(*, key: str, data: bytes, content_type: str) -> str:
    bucket = getattr(settings, "NEON_STORAGE_BUCKET_NAME", "")
    client = get_s3_client()
    try:
        client.put_object(
            Bucket=bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )
    except (BotoCoreError, ClientError) as exc:
        raise StorageOperationError(f"Failed to upload object to Neon Object Storage: {exc}") from exc
    return bucket


def generate_presigned_view_url(*, bucket: str, key: str, expires_in: int | None = None) -> str:
    ttl = expires_in or getattr(settings, "ATTENDANCE_PHOTO_PRESIGNED_TTL_SECONDS", 300)
    client = get_s3_client()
    try:
        return client.generate_presigned_url(
            "get_object",
            Params={"Bucket": bucket, "Key": key},
            ExpiresIn=ttl,
        )
    except (BotoCoreError, ClientError) as exc:
        raise StorageOperationError(f"Failed to generate presigned URL: {exc}") from exc


def delete_object_safely(*, bucket: str, key: str) -> None:
    """Idempotently delete an object from Neon Object Storage."""
    client = get_s3_client()
    try:
        client.delete_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code in ("NoSuchKey", "404", "NotFound"):
            return
        raise StorageOperationError(f"Failed to delete object from Neon Object Storage: {exc}") from exc
    except BotoCoreError as exc:
        raise StorageOperationError(f"Failed to delete object from Neon Object Storage: {exc}") from exc
