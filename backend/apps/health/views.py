"""Liveness и readiness без доменной логики.

Readiness проверяет PostgreSQL, Redis и актуальность схемы миграций с
короткими таймаутами. Наружу возвращаются только безопасные статусы без
строк подключения и исключений.
"""

from __future__ import annotations

from django.conf import settings
from django.db import connections
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from redis import Redis

from apps.common.readiness import schema_status


def _database_status() -> str:
    try:
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        return "unavailable"
    return "ok"


def _migrations_status() -> str:
    return "ok" if schema_status().current else "pending"


def _redis_status() -> str:
    client = Redis(
        host=settings.REDIS_HOST,
        port=settings.REDIS_PORT,
        password=settings.REDIS_PASSWORD,
        db=settings.REDIS_DB,
        socket_connect_timeout=2,
        socket_timeout=2,
    )
    try:
        return "ok" if client.ping() else "unavailable"
    except Exception:
        return "unavailable"
    finally:
        client.close()


@never_cache
def live(request):
    return JsonResponse({"status": "ok"})


@never_cache
def ready(request):
    checks = {
        "database": _database_status(),
        "redis": _redis_status(),
        "migrations": _migrations_status(),
    }
    healthy = all(state == "ok" for state in checks.values())
    return JsonResponse(
        {"status": "ok" if healthy else "degraded", "checks": checks},
        status=200 if healthy else 503,
    )
