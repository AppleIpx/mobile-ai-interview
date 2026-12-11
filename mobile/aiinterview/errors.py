"""Пользовательские ошибки клиента без секретов и транскриптов."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Базовая ошибка с безопасным русским сообщением."""

    code = "CLIENT_ERROR"
    request_id: str | None = None
    details: dict[str, Any] | None = None
    status_code: int | None = None

    def __init__(
        self,
        message: str,
        *,
        request_id: str | None = None,
        details: dict[str, Any] | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.request_id = request_id
        self.details = details
        self.status_code = status_code

    def __str__(self) -> str:
        return self.message


class ApiError(AppError):
    code = "API_ERROR"


class ValidationError(AppError):
    code = "INVALID_INPUT"

    def __init__(
        self,
        message: str,
        *,
        field_errors: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(message, **kwargs)
        self.field_errors = field_errors or {}


class RateLimited(ApiError):
    code = "RATE_LIMITED"

    def __init__(
        self,
        message: str,
        *,
        retry_after: int | None = None,
        idempotency_key: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(message, **kwargs)
        self.retry_after = retry_after
        self.idempotency_key = idempotency_key


class AuthExpired(AppError):
    code = "UNAUTHENTICATED"


class TlsError(AppError):
    code = "TLS_ERROR"


class NetworkError(AppError):
    code = "NETWORK_ERROR"


class ConsentRequired(ApiError):
    code = "CONSENT_REQUIRED"

    def __init__(
        self, message: str, *, version: str | None = None, **kwargs: Any
    ) -> None:
        super().__init__(message, **kwargs)
        self.version = version


class ActiveInterviewExists(ApiError):
    code = "ACTIVE_INTERVIEW"


class NotFound(ApiError):
    code = "NOT_FOUND"


CODE_MESSAGES: dict[str, str] = {
    "INVALID_INPUT": "Проверьте введённые данные.",
    "UNAUTHENTICATED": "Сессия истекла. Войдите снова.",
    "CONSENT_REQUIRED": "Нужно согласие на обработку данных.",
    "NOT_FOUND": "Данные не найдены.",
    "STATE_CONFLICT": "Действие сейчас недоступно. Обновите экран и повторите.",
    "IDEMPOTENCY_CONFLICT": "Повтор запроса не совпал с исходным. Начните действие заново.",
    "ACTIVE_INTERVIEW": "У вас уже есть активная сессия.",
    "FILE_TOO_LARGE": "Файл больше 20 МБ.",
    "RATE_LIMITED": "Слишком много запросов. Повторите позже.",
    "SERVICE_UNAVAILABLE": "Сервис временно недоступен. Повторите позже.",
    "AUDIO_UNAVAILABLE": "Аудио удалено, текст и оценка сохранены.",
}


def message_for_code(code: str | None, fallback: str | None = None) -> str:
    if code and code in CODE_MESSAGES:
        return CODE_MESSAGES[code]
    return fallback or "Не удалось выполнить действие. Повторите позже."


def fields_to_errors(details: dict[str, Any] | None) -> dict[str, str]:
    """Достаёт ``details.fields`` из Error в плоский словарь строк."""

    if not details:
        return {}
    fields = details.get("fields")
    if not isinstance(fields, dict):
        return {}
    result: dict[str, str] = {}
    for name, messages in fields.items():
        if isinstance(messages, (list, tuple)) and messages:
            result[str(name)] = str(messages[0])
        elif isinstance(messages, str):
            result[str(name)] = messages
    return result
