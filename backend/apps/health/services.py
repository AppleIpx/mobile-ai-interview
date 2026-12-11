"""Проверки PostgreSQL, Redis и схемы БД."""

from __future__ import annotations

from django.conf import settings
from django.db import connections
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


def check_readiness() -> tuple[bool, dict[str, str]]:
    checks = {
        "database": _database_status(),
        "redis": _redis_status(),
        "migrations": _migrations_status(),
    }
    return all(state == "ok" for state in checks.values()), checks
