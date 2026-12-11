"""Готовность схемы БД: применены ли все миграции.

Readiness и gate бизнес-API используют один и тот же источник истины, поэтому
backend и будущие worker/очереди не начинают обработку на неполной схеме.
"""

from __future__ import annotations

import time

from django.db import connections
from django.db.migrations.executor import MigrationExecutor


class SchemaStatus:
    """Результат проверки схемы без исключений наружу."""

    def __init__(self, current: bool, pending: list[str] | None = None) -> None:
        self.current = current
        self.pending = pending or []


def schema_status(using: str = "default") -> SchemaStatus:
    connection = connections[using]
    try:
        connection.ensure_connection()
        executor = MigrationExecutor(connection)
        plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    except Exception:
        return SchemaStatus(False, ["database_unavailable"])
    pending = [f"{migration.app_label}.{migration.name}" for migration, _ in plan]
    return SchemaStatus(not pending, pending)


_cache: dict[str, tuple[float, SchemaStatus]] = {}
_CACHE_TTL_SECONDS = 2.0


def schema_status_cached(using: str = "default") -> SchemaStatus:
    """Кэширует результат на короткое время, чтобы не планировать миграции на каждом запросе."""
    now = time.monotonic()
    cached = _cache.get(using)
    if cached is not None and now - cached[0] < _CACHE_TTL_SECONDS:
        return cached[1]
    status = schema_status(using)
    _cache[using] = (now, status)
    return status


def clear_schema_cache() -> None:
    _cache.clear()
