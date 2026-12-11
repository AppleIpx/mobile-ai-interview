"""Идемпотентность небезопасных методов API по ``Idempotency-Key``.

Один ключ действует на ``owner + method + path`` 24 часа. Повтор с тем же
нормализованным телом возвращает сохранённые статус и тело, с другим телом —
409 ``IDEMPOTENCY_CONFLICT``. Запись результата и доменный эффект выполняются
в одной транзакции; ответы 5xx не кешируются.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import timedelta
from functools import wraps

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from apps.common.errors import (
    IDEMPOTENCY_CONFLICT,
    UNAUTHENTICATED,
    APIError,
    invalid,
    not_found,
)
from apps.common.models import IdempotencyRecord

IDEMPOTENCY_TTL = timedelta(hours=24)
IDEMPOTENCY_HEADER = "Idempotency-Key"


def _hash_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _canonical(value) -> str:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str
    )


def request_fingerprint(request) -> str:
    """Хэш нормализованного тела; для multipart включает байты файлов."""
    material: dict = {"query": sorted(request.query_params.lists())}
    if request.method in {"POST", "PUT", "PATCH"}:
        if request.content_type and request.content_type.startswith("multipart/"):
            parts: dict = {}
            for key, value in request.data.items():
                if hasattr(value, "read"):
                    try:
                        parts[key] = _hash_bytes(value.read())
                    finally:
                        try:
                            value.seek(0)
                        except (AttributeError, ValueError):
                            pass
                elif isinstance(value, (list, tuple)):
                    parts[key] = [_canonical(item) for item in value]
                else:
                    parts[key] = _canonical(value)
            material["multipart"] = parts
        else:
            material["json"] = _canonical(request.data)
    return _hash_bytes(_canonical(material).encode("utf-8"))


def _render_body(response: Response):
    if response.data is None:
        return None
    return json.loads(JSONRenderer().render(response.data))


def _cached_response(record: IdempotencyRecord) -> Response:
    return Response(record.response_body, status=record.status_code)


def _ensure_replay_access(request) -> None:
    """Повтор не должен отдавать результат, если ресурс уже недоступен владельцу."""
    match = getattr(request, "resolver_match", None)
    kwargs = getattr(match, "kwargs", None) or {}
    owner_id = request.user.pk
    if "interview_id" in kwargs:
        from apps.interviews.models import Interview

        if not Interview.objects.filter(
            pk=kwargs["interview_id"], owner_id=owner_id
        ).exists():
            raise not_found("Интервью не найдено")
    if "item_id" in kwargs:
        from apps.interviews.models import InterviewItem

        if not InterviewItem.objects.filter(
            pk=kwargs["item_id"], interview__owner_id=owner_id
        ).exists():
            raise not_found("Вопрос не найден")
    if "answer_id" in kwargs:
        from apps.interviews.models import Answer

        if not Answer.objects.filter(
            pk=kwargs["answer_id"], item__interview__owner_id=owner_id
        ).exists():
            raise not_found("Ответ не найден")


def _lock_request_principal(request):
    """Блокирует User → DeviceSession и перепроверяет активность/сессию.

    Вызывается до IdempotencyRecord, чтобы удаление аккаунта и отзыв сессии
    всегда побеждали replay. После блокировки request.user/auth указывают на
    актуальные строки.
    """
    from apps.accounts.models import DeviceSession, User

    user = User.objects.select_for_update().filter(pk=request.user.pk).first()
    if user is None or not user.is_active:
        raise APIError(
            401, UNAUTHENTICATED, "Нет или истёк токен"
        )
    session_id = getattr(request.auth, "pk", None)
    if session_id is None:
        raise APIError(401, UNAUTHENTICATED, "Нет или истёк токен")
    session = (
        DeviceSession.objects.select_for_update()
        .filter(pk=session_id, user=user)
        .first()
    )
    if (
        session is None
        or session.revoked_at is not None
        or session.expires_at <= timezone.now()
    ):
        raise APIError(401, UNAUTHENTICATED, "Нет или истёк токен")
    request.user = user
    request.auth = session
    return user, session


def _key_from_request(request) -> uuid.UUID:
    raw = request.headers.get(IDEMPOTENCY_HEADER)
    if not raw:
        raise invalid(f"Требуется заголовок {IDEMPOTENCY_HEADER}")
    try:
        return uuid.UUID(raw)
    except (ValueError, TypeError, AttributeError):
        raise invalid(f"{IDEMPOTENCY_HEADER} должен быть UUID")


def run_idempotent(request, action):
    key = _key_from_request(request)

    with transaction.atomic():
        _lock_request_principal(request)
        fingerprint = request_fingerprint(request)
        now = timezone.now()
        lookup = {
            "owner": request.user,
            "method": request.method,
            "path": request.path,
            "key": key,
        }

        record = (
            IdempotencyRecord.objects.select_for_update().filter(**lookup).first()
        )
        if record is not None and record.is_expired(now):
            record.delete()
            record = None

        if record is None:
            try:
                with transaction.atomic():
                    record = IdempotencyRecord.objects.create(
                        **lookup,
                        request_hash=fingerprint,
                        expires_at=now + IDEMPOTENCY_TTL,
                    )
            except IntegrityError:
                # Конкурентный запрос с тем же ключом успел вставить запись.
                record = (
                    IdempotencyRecord.objects.select_for_update()
                    .filter(**lookup)
                    .first()
                )
                if record is None:  # pragma: no cover - защита от гонки удаления
                    raise APIError(
                        409,
                        IDEMPOTENCY_CONFLICT,
                        "Не удалось согласовать идемпотентный запрос",
                    )

        if record.status_code is not None:
            if record.request_hash != fingerprint:
                raise APIError(
                    409,
                    IDEMPOTENCY_CONFLICT,
                    "Ключ идемпотентности уже использован с другим телом",
                )
            _ensure_replay_access(request)
            return _cached_response(record)

        # Плейсхолдер принадлежит текущему запросу; отличающееся тело — конфликт.
        if record.request_hash != fingerprint:
            raise APIError(
                409,
                IDEMPOTENCY_CONFLICT,
                "Ключ идемпотентности уже используется с другим телом",
            )

        response = action()
        if response.status_code >= 500 or response.status_code == 429:
            # Временный отказ не кешируем и откатываем любой частичный эффект,
            # даже если представление вернуло Response вместо исключения.
            transaction.set_rollback(True)
        else:
            record.status_code = response.status_code
            record.response_body = _render_body(response)
            record.save(update_fields=["status_code", "response_body"])
        return response


def idempotent(method):
    """Декорирует метод DRF-представления, требуя ``Idempotency-Key``."""

    @wraps(method)
    def wrapper(self, request, *args, **kwargs):
        return run_idempotent(
            request, lambda: method(self, request, *args, **kwargs)
        )

    return wrapper
