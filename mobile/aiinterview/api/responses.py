"""Ошибки API и время повторного запроса."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

from ..errors import (
    ActiveInterviewExists,
    ApiError,
    ConsentRequired,
    NotFound,
    RateLimited,
    ValidationError,
    fields_to_errors,
    message_for_code,
)
from .transport import HttpResponse


def parse_retry_after(value: str | None) -> int | None:
    """Секунды из целого Retry-After или HTTP-date."""

    if not value:
        return None
    text = value.strip()
    if text.isdigit():
        return int(text)
    try:
        moment = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    delta = (moment - datetime.now(timezone.utc)).total_seconds()
    return max(0, int(delta + 0.999))


def _fallback_message(status_code: int) -> tuple[str, str]:
    mapping = {
        400: ("INVALID_INPUT", "Проверьте введённые данные."),
        401: ("UNAUTHENTICATED", "Нет или истёк токен."),
        403: ("CONSENT_REQUIRED", "Нужно согласие на обработку данных."),
        404: ("NOT_FOUND", "Данные не найдены."),
        409: ("STATE_CONFLICT", "Действие сейчас недоступно."),
        413: ("FILE_TOO_LARGE", "Файл больше 20 МБ."),
        429: ("RATE_LIMITED", "Слишком много запросов."),
        503: ("SERVICE_UNAVAILABLE", "Сервис временно недоступен."),
    }
    return mapping.get(
        status_code, ("SERVICE_UNAVAILABLE", "Не удалось выполнить действие.")
    )


def error_from_response(response: HttpResponse) -> ApiError:
    """Строит типизированную ошибку из контрактного тела ``Error``."""

    code: str | None = None
    message: str | None = None
    request_id: str | None = None
    details: dict[str, Any] | None = None
    try:
        payload = response.json()
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = None
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        error = payload["error"]
        code = str(error.get("code") or "") or None
        message = str(error.get("message") or "") or None
        request_id = error.get("request_id")
        details = (
            error.get("details") if isinstance(error.get("details"), dict) else None
        )

    fallback_code, fallback_message = _fallback_message(response.status_code)
    code = code or fallback_code
    message = message or message_for_code(code, fallback_message)
    common = {
        "request_id": request_id,
        "details": details,
        "status_code": response.status_code,
    }
    error: ApiError
    if code == "CONSENT_REQUIRED":
        version = details.get("consent_version") if details else None
        error = ConsentRequired(message, version=version, **common)
    elif code == "ACTIVE_INTERVIEW":
        error = ActiveInterviewExists(message, **common)
    elif code == "NOT_FOUND":
        error = NotFound(message, **common)
    elif code == "RATE_LIMITED":
        error = RateLimited(
            message,
            retry_after=parse_retry_after(response.headers.get("retry-after")),
            **common,
        )
    elif code == "INVALID_INPUT" and fields_to_errors(details):
        error = ValidationError(
            message, field_errors=fields_to_errors(details), **common
        )
    else:
        error = ApiError(message, **common)
    error.code = code
    return error
