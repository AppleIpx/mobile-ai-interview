"""Настройки Django, Celery и интеграций из окружения проекта."""

from __future__ import annotations

import os
from pathlib import Path

from apps.evaluation.llm.config import (
    DEFAULT_AUTH_URL,
    DEFAULT_BASE_URL,
    DEFAULT_CA_RELATIVE,
)

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name: str, default: str | None = None, *, required: bool = False) -> str:
    value = os.environ.get(name, default)
    if required and (value is None or value == ""):
        raise RuntimeError(f"Не задана обязательная переменная окружения {name}")
    return "" if value is None else value


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in env(name, default).split(",") if item.strip()]


DEBUG = env("DJANGO_DEBUG", "0") == "1"
SECRET_KEY = env("DJANGO_SECRET_KEY", required=True)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "rest_framework",
    "apps.common",
    "apps.accounts",
    "apps.catalog",
    "apps.interviews",
    "apps.evaluation",
    "apps.analytics",
    "apps.health",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.common.middleware.RequestIDMiddleware",
    "apps.common.middleware.RequestSizeErrorMiddleware",
    "apps.common.middleware.SchemaGateMiddleware",
    "django.middleware.common.CommonMiddleware",
]

AUTH_USER_MODEL = "accounts.User"

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
]

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 8},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.accounts.authentication.AccessTokenAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "EXCEPTION_HANDLER": "apps.common.errors.error_exception_handler",
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": [
        "rest_framework.parsers.JSONParser",
        "rest_framework.parsers.MultiPartParser",
    ],
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}

ACCESS_TOKEN_TTL_SECONDS = int(env("ACCESS_TOKEN_TTL_SECONDS", "900"))
REFRESH_TOKEN_TTL_DAYS = int(env("REFRESH_TOKEN_TTL_DAYS", "7"))
CONSENT_VERSION = env("CONSENT_VERSION", "2026-12-04")

# Авторизация: атомарные лимиты в Redis (см. apps/common/rate_limit.py).
RATE_LIMIT_ENABLED = env("RATE_LIMIT_ENABLED", "1") == "1"
LOGIN_FAILURE_LIMIT = int(env("LOGIN_FAILURE_LIMIT", "5"))
LOGIN_REQUEST_LIMIT = int(env("LOGIN_REQUEST_LIMIT", "30"))
LOGIN_RATE_WINDOW_SECONDS = int(env("LOGIN_RATE_WINDOW_SECONDS", "900"))
RATE_LIMIT_KEY_PREFIX = env("RATE_LIMIT_KEY_PREFIX", "aiinterview:ratelimit")

# Клиентский IP доверяется только из заголовка, который перезаписывает наш
# reverse proxy. X-Forwarded-For приложением не читается.
TRUST_REAL_IP_HEADER = env("TRUST_REAL_IP_HEADER", "1") == "1"

# Документированные лимиты: 20 MiB файл плюс запас на multipart-обвязку.
DATA_UPLOAD_MAX_MEMORY_SIZE = int(
    env("DATA_UPLOAD_MAX_MEMORY_SIZE", str(21 * 1024 * 1024))
)
FILE_UPLOAD_MAX_MEMORY_SIZE = int(
    env("FILE_UPLOAD_MAX_MEMORY_SIZE", str(21 * 1024 * 1024))
)

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES: list[dict] = []

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "aiinterview"),
        "USER": env("POSTGRES_USER", "aiinterview"),
        "PASSWORD": env("POSTGRES_PASSWORD", required=True),
        "HOST": env("POSTGRES_HOST", "postgres"),
        "PORT": env("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 0,
        "OPTIONS": {"connect_timeout": 3},
    }
}

REDIS_HOST = env("REDIS_HOST", "redis")
REDIS_PORT = int(env("REDIS_PORT", "6379"))
REDIS_PASSWORD = env("REDIS_PASSWORD", required=True)
REDIS_DB = int(env("REDIS_DB", "0"))

PRIVATE_MEDIA_ROOT = Path(env("PRIVATE_MEDIA_ROOT", str(BASE_DIR / "private-media")))

# Приватный аудиоvolume: staging, срок жизни осиротевших файлов и лимиты
# задания STT. Значения не содержат секретов и переопределяются env.
AUDIO_STAGING_WINDOW_SECONDS = int(env("AUDIO_STAGING_WINDOW_SECONDS", "3600"))
JOB_LEASE_SECONDS = int(env("JOB_LEASE_SECONDS", "300"))
# Processing deadline: the whole stage budget measured from the first
# successful claim. Retries and recovery reuse it instead of resetting it.
JOB_DEADLINE_SECONDS = int(env("JOB_DEADLINE_SECONDS", "1800"))
# Queue deadline: how long a job may wait for its first claim, measured from
# the originally scheduled start. Re-publication never extends it.
JOB_QUEUE_DEADLINE_SECONDS = int(env("JOB_QUEUE_DEADLINE_SECONDS", "3600"))
JOB_HEARTBEAT_SECONDS = int(env("JOB_HEARTBEAT_SECONDS", "30"))
JOB_MAX_PHYSICAL_ATTEMPTS = int(env("JOB_MAX_PHYSICAL_ATTEMPTS", "3"))
JOB_RECOVERY_INTERVAL_SECONDS = int(env("JOB_RECOVERY_INTERVAL_SECONDS", "60"))
OUTBOX_DISPATCH_INTERVAL_SECONDS = int(env("OUTBOX_DISPATCH_INTERVAL_SECONDS", "5"))
# Grace before a still-pending job is considered "published but lost". Must be
# noticeably larger than the dispatcher interval so normal publication is not
# raced. Re-publication is itself bounded by JOB_MAX_REPUBLICATIONS.
JOB_PENDING_RECOVERY_GRACE_SECONDS = int(
    env("JOB_PENDING_RECOVERY_GRACE_SECONDS", "90")
)
JOB_MAX_REPUBLICATIONS = int(env("JOB_MAX_REPUBLICATIONS", "3"))

# Внутренний native STT: только loopback/доверенный маршрут из Docker.
STT_HOST = env("AIINTERVIEW_STT_HOST", "host.docker.internal")
STT_PORT = int(env("AIINTERVIEW_STT_PORT", "18767"))
STT_TOKEN = env("STT_TOKEN", "")
STT_URL = env("AIINTERVIEW_STT_URL", f"http://{STT_HOST}:{STT_PORT}/v1/transcriptions")
STT_CONNECT_TIMEOUT_SECONDS = int(env("STT_CONNECT_TIMEOUT_SECONDS", "5"))
STT_READ_TIMEOUT_SECONDS = int(env("STT_READ_TIMEOUT_SECONDS", "600"))

# GigaChat.
GIGACHAT_CREDENTIALS = env("GIGACHAT_CREDENTIALS", "")
GIGACHAT_SCOPE = env("GIGACHAT_SCOPE", "GIGACHAT_API_PERS")
GIGACHAT_MODEL = env("GIGACHAT_MODEL", "GigaChat-3-Ultra")
GIGACHAT_BASE_URL = env("GIGACHAT_BASE_URL", DEFAULT_BASE_URL)
GIGACHAT_AUTH_URL = env("GIGACHAT_AUTH_URL", DEFAULT_AUTH_URL)
GIGACHAT_CA_BUNDLE = env("GIGACHAT_CA_BUNDLE", str(BASE_DIR / DEFAULT_CA_RELATIVE))
GIGACHAT_TIMEOUT_SECONDS = int(env("GIGACHAT_TIMEOUT_SECONDS", "30"))
GIGACHAT_TOKEN_EXPIRY_BUFFER_SECONDS = int(
    env("GIGACHAT_TOKEN_EXPIRY_BUFFER_SECONDS", "30")
)

# Бюджеты LLM-стадий. Физические вызовы резервируются до сети и не
# возвращаются при падении/redelivery.
LLM_MAX_GENERATION_ATTEMPTS = int(env("LLM_MAX_GENERATION_ATTEMPTS", "3"))
LLM_MAX_OAUTH_ATTEMPTS = int(env("LLM_MAX_OAUTH_ATTEMPTS", "2"))
LLM_MAX_SCHEMA_RETRIES = int(env("LLM_MAX_SCHEMA_RETRIES", "1"))
LLM_MAX_RETRY_AFTER_SECONDS = int(env("LLM_MAX_RETRY_AFTER_SECONDS", "30"))
LLM_MAX_PROMPT_CHARS = int(env("LLM_MAX_PROMPT_CHARS", "24000"))
LLM_MAX_OUTPUT_TOKENS = int(env("LLM_MAX_OUTPUT_TOKENS", "1200"))
LLM_PROVIDER_FACTORY = env(
    "LLM_PROVIDER_FACTORY", "apps.evaluation.llm.factory.build_provider"
)

# Celery использует тот же Redis, что rate limiting. Результаты задач не
# сохраняются: источник истины — PostgreSQL. Payload — только job_id/generation.
CELERY_BROKER_URL = env(
    "CELERY_BROKER_URL",
    f"redis://:{REDIS_PASSWORD}@{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}",
)
CELERY_RESULT_BACKEND = None
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_DEFAULT_QUEUE = "default"
CELERY_TASK_QUEUES = {
    "default": {"exchange": "default", "routing_key": "default"},
    "transcription": {"exchange": "transcription", "routing_key": "transcription"},
}
CELERY_TASK_DEFAULT_EXCHANGE = "default"
CELERY_TASK_DEFAULT_ROUTING_KEY = "default"
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_TRACK_STARTED = False

# Production-каталог P3. В контейнере backend BASE_DIR=/app, поэтому дефолт
# указывает на /content; локально — на <repo>/content.
CATALOG_CONTENT_ROOT = Path(
    env("CATALOG_CONTENT_ROOT", str(BASE_DIR.parent / "content"))
)

LANGUAGE_CODE = "ru-ru"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

USE_X_FORWARDED_HOST = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {
            "format": "%(asctime)s %(levelname)s %(name)s %(message)s",
        }
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "plain",
        }
    },
    "root": {"handlers": ["console"], "level": env("DJANGO_LOG_LEVEL", "INFO")},
}
