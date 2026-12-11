"""Единый формат ошибок ``{"error": {...}}`` для всего API v1."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import (
    APIException,
    AuthenticationFailed,
    NotAuthenticated,
    NotFound,
    PermissionDenied,
    Throttled,
    ValidationError,
)
from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger(__name__)

INVALID_INPUT = "INVALID_INPUT"
UNAUTHENTICATED = "UNAUTHENTICATED"
CONSENT_REQUIRED = "CONSENT_REQUIRED"
NOT_FOUND = "NOT_FOUND"
STATE_CONFLICT = "STATE_CONFLICT"
IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
ACTIVE_INTERVIEW = "ACTIVE_INTERVIEW"
FILE_TOO_LARGE = "FILE_TOO_LARGE"
RATE_LIMITED = "RATE_LIMITED"
SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"

STATUS_CODE_MAP = {
    status.HTTP_400_BAD_REQUEST: INVALID_INPUT,
    status.HTTP_401_UNAUTHORIZED: UNAUTHENTICATED,
    status.HTTP_403_FORBIDDEN: CONSENT_REQUIRED,
    status.HTTP_404_NOT_FOUND: NOT_FOUND,
    status.HTTP_409_CONFLICT: STATE_CONFLICT,
    status.HTTP_413_REQUEST_ENTITY_TOO_LARGE: FILE_TOO_LARGE,
    status.HTTP_429_TOO_MANY_REQUESTS: RATE_LIMITED,
    status.HTTP_503_SERVICE_UNAVAILABLE: SERVICE_UNAVAILABLE,
}


class APIError(APIException):
    """Доменная ошибка с явным HTTP статусом и документированным кодом."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(detail=message, code=code)
        self.status_code = status_code
        self.error_code = code
        self.details = details


def conflict(message: str, code: str = STATE_CONFLICT) -> APIError:
    return APIError(status.HTTP_409_CONFLICT, code, message)


def not_found(message: str = "Ресурс не найден") -> APIError:
    return APIError(status.HTTP_404_NOT_FOUND, NOT_FOUND, message)


def invalid(message: str, details: dict[str, Any] | None = None) -> APIError:
    return APIError(status.HTTP_400_BAD_REQUEST, INVALID_INPUT, message, details)


def error_response(
    status_code: int,
    code: str,
    message: str,
    request_id: str,
    details: dict[str, Any] | None = None,
    *,
    headers: dict[str, str] | None = None,
) -> Response:
    payload: dict[str, Any] = {
        "error": {
            "code": code,
            "message": message,
            "request_id": request_id,
        }
    }
    if details:
        payload["error"]["details"] = details
    return Response(payload, status=status_code, headers=headers)


def _flatten_validation(detail: Any) -> dict[str, Any]:
    if isinstance(detail, dict):
        flattened: dict[str, Any] = {}
        for field, messages in detail.items():
            if isinstance(messages, (list, tuple)):
                flattened[str(field)] = [str(item) for item in messages]
            elif isinstance(messages, dict):
                flattened[str(field)] = _flatten_validation(messages)
            else:
                flattened[str(field)] = [str(messages)]
        return flattened
    if isinstance(detail, (list, tuple)):
        return {"non_field_errors": [str(item) for item in detail]}
    return {"non_field_errors": [str(detail)]}


def _request_id(request) -> str:
    return getattr(request, "request_id", None) or str(uuid.uuid4())


def error_exception_handler(exc, context):
    """Формирует ``Error`` для DRF-исключений и неожиданных ошибок.

    Неожиданное исключение не раскрывает traceback клиенту; оно логируется.
    """
    request = context.get("request")
    request_id = _request_id(request)

    if isinstance(exc, APIError):
        return error_response(
            exc.status_code,
            exc.error_code,
            str(exc.detail),
            request_id,
            exc.details,
        )

    if isinstance(exc, (Http404, NotFound)):
        return error_response(
            status.HTTP_404_NOT_FOUND, NOT_FOUND, "Ресурс не найден", request_id
        )

    response = exception_handler(exc, context)
    if response is None:
        logger.exception("Необработанная ошибка API", exc_info=exc)
        return error_response(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            SERVICE_UNAVAILABLE,
            "Внутренняя ошибка сервера",
            request_id,
        )

    code = STATUS_CODE_MAP.get(response.status_code, INVALID_INPUT)
    message = "Неверный запрос"
    details = None

    if isinstance(exc, ValidationError):
        message = "Неверный запрос"
        details = {"fields": _flatten_validation(exc.detail)}
    elif isinstance(exc, (NotAuthenticated, AuthenticationFailed)):
        message = "Нет или истёк токен"
    elif isinstance(exc, PermissionDenied):
        message = "Доступ запрещён"
    elif isinstance(exc, Throttled):
        message = "Превышен лимит"
    else:
        detail = getattr(exc, "detail", None)
        if isinstance(detail, str):
            message = detail
        elif isinstance(detail, dict) and "detail" in detail:
            message = str(detail["detail"])

    headers: dict[str, str] = {}
    www = response.headers.get("WWW-Authenticate")
    if www:
        headers["WWW-Authenticate"] = www
    if isinstance(exc, Throttled) and exc.wait is not None:
        headers["Retry-After"] = str(int(exc.wait) or 1)
    return error_response(
        response.status_code, code, message, request_id, details, headers=headers
    )
