"""Курсорная пагинация интервью без раскрытия смещения наружу."""

from __future__ import annotations

import base64
import json
import uuid

from django.utils.dateparse import parse_datetime

from apps.common.errors import invalid

DEFAULT_LIMIT = 20
MAX_LIMIT = 100


def parse_limit(raw: str | None) -> int:
    if raw in (None, ""):
        return DEFAULT_LIMIT
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise invalid("limit должен быть целым числом 1–100")
    if not 1 <= value <= MAX_LIMIT:
        raise invalid("limit должен быть в диапазоне 1–100")
    return value


def encode_cursor(created_at, object_id: uuid.UUID) -> str:
    payload = json.dumps({"t": created_at.isoformat(), "id": str(object_id)})
    return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")


def decode_cursor(raw: str | None):
    if not raw:
        return None
    try:
        padded = raw + "=" * (-len(raw) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        created_at = parse_datetime(payload["t"])
        if created_at is None:
            raise ValueError("bad timestamp")
        return created_at, uuid.UUID(payload["id"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise invalid("Некорректный cursor")
