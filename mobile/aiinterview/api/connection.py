"""Проверка HTTPS-доступности сервера."""

from __future__ import annotations

import asyncio
import json

from ..config import health_url
from ..errors import (
    ApiError,
)
from .responses import error_from_response
from .transport import HttpRequest, RequestsTransport


async def check_connection(origin: str, ca_path: str, *, timeout: float = 8.0) -> bool:
    """Проверяет ``GET /health/live`` с тем же TLS-доверием, что и API."""

    url = health_url(origin)
    transport = RequestsTransport(ca_path)
    response = await asyncio.to_thread(
        transport.send,
        HttpRequest(
            method="GET",
            url=url,
            headers={"Accept": "application/json"},
            timeout=(5.0, timeout),
        ),
    )
    if response.status_code != 200:
        raise error_from_response(response)
    try:
        payload = response.json()
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ApiError("Сервер вернул неожиданный ответ") from exc
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        raise ApiError("Проверка соединения не прошла")
    return True
