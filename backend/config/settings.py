import os
import sys
import warnings
from datetime import timedelta
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "dev-insecure-change-me-before-production-csl-2026")
DEBUG = os.getenv("DJANGO_DEBUG", "False").lower() in ("1", "true", "yes")

if not DEBUG and SECRET_KEY.startswith("dev-insecure-"):
    raise RuntimeError("DJANGO_SECRET_KEY must be set to a secure random value when DJANGO_DEBUG is False.")

ALLOWED_HOSTS = [
    h.strip() for h in os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third-party
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "django_filters",
    "drf_spectacular",
    # Local apps
    "apps.accounts",
    "apps.audit",
    "apps.organisations",
    "apps.students",
    "apps.tutors",
    "apps.coding",
    "apps.courses",
    "apps.projects",
    "apps.imports",
    "apps.analytics",
    "apps.attendance",
    "apps.assessments",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.rls.RLSContextMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# Database configuration
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
USE_SQLITE_DEV = os.getenv("USE_SQLITE_DEV", "False").lower() in ("1", "true", "yes")
RUNNING_TESTS = "test" in sys.argv

if DATABASE_URL and not USE_SQLITE_DEV:
    DATABASES = {
        "default": dj_database_url.parse(
            DATABASE_URL,
            conn_max_age=600,
            conn_health_checks=True,
        )
    }
    if DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql":
        DATABASES["default"].setdefault("OPTIONS", {})
        DATABASES["default"]["OPTIONS"].setdefault("options", "-c statement_timeout=15000")
elif DEBUG or USE_SQLITE_DEV or RUNNING_TESTS:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }
else:
    raise RuntimeError("DATABASE_URL must be configured for production PostgreSQL.")

AUTH_USER_MODEL = "accounts.User"

PASSWORD_HASHERS = [
    "apps.accounts.hashers.TunedArgon2PasswordHasher",
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.getenv("DEFAULT_ORG_TIMEZONE", "Asia/Kolkata")
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# Neon Object Storage (S3-compatible private bucket)
NEON_STORAGE_ENDPOINT_URL = os.getenv("NEON_STORAGE_ENDPOINT_URL", "").strip()
NEON_STORAGE_ACCESS_KEY_ID = os.getenv("NEON_STORAGE_ACCESS_KEY_ID", "").strip()
NEON_STORAGE_SECRET_ACCESS_KEY = os.getenv("NEON_STORAGE_SECRET_ACCESS_KEY", "").strip()
NEON_STORAGE_BUCKET_NAME = os.getenv("NEON_STORAGE_BUCKET_NAME", "").strip()
NEON_STORAGE_REGION = os.getenv("NEON_STORAGE_REGION", "auto").strip() or "auto"
ATTENDANCE_PHOTO_RETENTION_HOURS = int(os.getenv("ATTENDANCE_PHOTO_RETENTION_HOURS", "36"))
ATTENDANCE_PHOTO_PRESIGNED_TTL_SECONDS = int(os.getenv("ATTENDANCE_PHOTO_PRESIGNED_TTL_SECONDS", "300"))
ATTENDANCE_PHOTO_MAX_SIZE_MB = int(os.getenv("ATTENDANCE_PHOTO_MAX_SIZE_MB", "5"))

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# CORS & CSRF
CORS_ALLOWED_ORIGINS = [
    o.strip() for o in os.getenv("CORS_ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()
]
CORS_ALLOW_CREDENTIALS = True
CSRF_TRUSTED_ORIGINS = [
    o.strip() for o in os.getenv("CSRF_TRUSTED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()
]

# Security Headers for Production
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = os.getenv("SECURE_SSL_REDIRECT", "True").lower() in ("1", "true", "yes")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_CONTENT_TYPE_NOSNIFF = True

# DRF & SimpleJWT
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "apps.accounts.authentication.ActiveUserJWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": (
        "rest_framework.permissions.IsAuthenticated",
    ),
    "DEFAULT_PAGINATION_CLASS": "config.pagination.StandardResultsPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_FILTER_BACKENDS": (
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ),
    "DEFAULT_THROTTLE_CLASSES": (
        "rest_framework.throttling.ScopedRateThrottle",
    ),
    "DEFAULT_THROTTLE_RATES": {
        "auth_login": os.getenv("THROTTLE_AUTH_LOGIN", "15/min"),
        "auth_refresh": os.getenv("THROTTLE_AUTH_REFRESH", "30/min"),
        "auth_reset": os.getenv("THROTTLE_AUTH_RESET", "10/hour"),
    },
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "config.exceptions.custom_exception_handler",
}

if RUNNING_TESTS and os.getenv("ENABLE_TEST_THROTTLE", "False").lower() != "true":
    REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"] = {
        "auth_login": "10000/min",
        "auth_refresh": "10000/min",
        "auth_reset": "10000/min",
    }

JWT_ACCESS_TOKEN_MINUTES = int(os.getenv("JWT_ACCESS_TOKEN_MINUTES", "15"))
JWT_REFRESH_TOKEN_DAYS = int(os.getenv("JWT_REFRESH_TOKEN_DAYS", "7"))
JWT_SIGNING_KEY = os.getenv("JWT_SIGNING_KEY", "").strip() or SECRET_KEY

if not DEBUG and len(JWT_SIGNING_KEY.encode("utf-8")) < 32:
    warnings.warn(
        "JWT signing key is shorter than 32 bytes; configure JWT_SIGNING_KEY (or DJANGO_SECRET_KEY) with >= 32 random bytes.",
        UserWarning,
        stacklevel=1,
    )

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=JWT_ACCESS_TOKEN_MINUTES),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=JWT_REFRESH_TOKEN_DAYS),
    "SIGNING_KEY": JWT_SIGNING_KEY,
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
}

JWT_COOKIE_NAME = os.getenv("JWT_COOKIE_NAME", "csl_refresh_token")
JWT_COOKIE_SECURE = os.getenv("JWT_COOKIE_SECURE", "False" if DEBUG else "True").lower() in ("1", "true", "yes")
JWT_COOKIE_SAMESITE = os.getenv("JWT_COOKIE_SAMESITE", "Lax" if DEBUG else "None")
JWT_COOKIE_PATH = "/api/auth/"

SPECTACULAR_SETTINGS = {
    "TITLE": "CSL Academic & Tutor Management Platform API",
    "DESCRIPTION": "REST API for CSL organisational hierarchy, daily coding verification, topic-based courses, individual projects, student imports, and college analytics.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

# Platform Domain Configuration
FRONTEND_BASE_URL = os.getenv("FRONTEND_BASE_URL", "http://localhost:5173").rstrip("/")
DEFAULT_ORG_TIMEZONE = os.getenv("DEFAULT_ORG_TIMEZONE", "Asia/Kolkata")
CODING_DAILY_LEETCODE_TARGET = int(os.getenv("CODING_DAILY_LEETCODE_TARGET", "3"))
CODING_DAILY_HACKERRANK_TARGET = int(os.getenv("CODING_DAILY_HACKERRANK_TARGET", "3"))
CODING_DECAY_DAYS = int(os.getenv("CODING_DECAY_DAYS", "45"))
REVIEW_LOCK_MINUTES = int(os.getenv("REVIEW_LOCK_MINUTES", "10"))
MAX_UPLOAD_SIZE_MB = int(os.getenv("MAX_UPLOAD_SIZE_MB", "10"))
MAX_UPLOAD_SIZE_BYTES = MAX_UPLOAD_SIZE_MB * 1024 * 1024

# Email configuration
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_PROVIDER = os.getenv("EMAIL_PROVIDER", "django").strip().lower()
EMAIL_API_KEY = os.getenv("EMAIL_API_KEY", "").strip()
EMAIL_HOST = os.getenv("EMAIL_HOST", "").strip()
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "True").lower() in ("1", "true", "yes")
EMAIL_USE_SSL = os.getenv("EMAIL_USE_SSL", "False").lower() in ("1", "true", "yes")
EMAIL_FORCE_IPV4 = os.getenv("EMAIL_FORCE_IPV4", "True").lower() in ("1", "true", "yes")
EMAIL_TIMEOUT = int(os.getenv("EMAIL_TIMEOUT", "10"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "noreply@csl-platform.local")
INVITATION_ASYNC_DISPATCH = os.getenv("INVITATION_ASYNC_DISPATCH", "True").lower() in ("1", "true", "yes")

if not DEBUG and not RUNNING_TESTS and EMAIL_PROVIDER == "django" and EMAIL_BACKEND.endswith("console.EmailBackend"):
    warnings.warn(
        "EMAIL_BACKEND is set to console.EmailBackend in production (DEBUG=False); invitation emails will fail until SMTP or HTTPS provider is configured.",
        UserWarning,
        stacklevel=1,
    )

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "structured": {
            "format": "[{asctime}] {levelname} {name}: {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "structured",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
}
