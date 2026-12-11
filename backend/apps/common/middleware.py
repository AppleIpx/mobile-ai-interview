"""Middleware запроса: request_id, JSON для 413 и gate неприменённых миграций."""

from __future__ import annotations

import uuid

from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse

from apps.common.errors import FILE_TOO_LARGE, SERVICE_UNAVAILABLE
from apps.common.readiness import schema_status_cached


class RequestIDMiddleware:
    def __init__(self, get_response) -> None:
        self.get_response = get_response

    def __call__(self, request):
        request.request_id = str(uuid.uuid4())
        response = self.get_response(request)
        response["X-Request-ID"] = request.request_id
        return response


def _error_payload(request, code: str, message: str) -> dict:
    return {
        "error": {
            "code": code,
            "message": message,
            "request_id": getattr(request, "request_id", str(uuid.uuid4())),
        }
    }


class RequestSizeErrorMiddleware:
    """Преобразует RequestDataTooBig в контрактный JSON Error 413."""

    def __init__(self, get_response) -> None:
        self.get_response = get_response

    def __call__(self, request):
        try:
            length = int(request.META.get("CONTENT_LENGTH") or 0)
        except (TypeError, ValueError):
            length = 0
        if length > settings.DATA_UPLOAD_MAX_MEMORY_SIZE:
            return JsonResponse(
                _error_payload(request, FILE_TOO_LARGE, "Превышен размер запроса"),
                status=413,
            )
        try:
            return self.get_response(request)
        except RequestDataTooBig:
            return JsonResponse(
                _error_payload(request, FILE_TOO_LARGE, "Превышен размер запроса"),
                status=413,
            )


class SchemaGateMiddleware:
    """Закрывает бизнес-API, пока не применены все миграции.

    Health endpoints остаются доступными для диагностики. Worker/очереди
    используют тот же ``schema_status`` через management-команду.
    """

    def __init__(self, get_response) -> None:
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/api/"):
            status = schema_status_cached()
            if not status.current:
                return JsonResponse(
                    _error_payload(
                        request,
                        SERVICE_UNAVAILABLE,
                        "База данных ещё не готова: примените миграции",
                    ),
                    status=503,
                )
        return self.get_response(request)
