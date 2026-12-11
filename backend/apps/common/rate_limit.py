"""Атомарные лимиты авторизации в Redis.

Два независимых лимита на окно 15 минут:
* не более 30 запросов login на IP;
* не более 5 неуспешных попыток на нормализованную пару email + IP.

Ключи не содержат email в открытом виде: используется HMAC от нормализованного
email и IP. Инкремент и установка TTL выполняются одним Lua-скриптом, поэтому
конкурентные запросы не теряют счётчик. При недоступности Redis авторизация
закрывается 503, а не пропускается без ограничения.
"""

from __future__ import annotations

import hashlib
import hmac
from functools import lru_cache

from django.conf import settings
from redis import Redis
from rest_framework.exceptions import Throttled

from apps.common.errors import SERVICE_UNAVAILABLE, APIError

_CONSUME_SCRIPT = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end
local ttl = redis.call('TTL', KEYS[1])
if ttl < 0 then
    ttl = tonumber(ARGV[1])
    redis.call('EXPIRE', KEYS[1], ttl)
end
return {current, ttl}
"""

_REFUND_SCRIPT = """
local current = tonumber(redis.call('GET', KEYS[1]) or '0')
if current > 0 then
    return redis.call('DECR', KEYS[1])
end
return 0
"""


class RateLimitUnavailable(Exception):
    """Redis недоступен; вызывающий код обязан закрыть операцию."""


@lru_cache(maxsize=1)
def _client() -> Redis:
    return Redis(
        host=settings.REDIS_HOST,
        port=settings.REDIS_PORT,
        password=settings.REDIS_PASSWORD,
        db=settings.REDIS_DB,
        socket_connect_timeout=2,
        socket_timeout=2,
    )


def client_ip(request) -> str:
    """Адрес TCP-клиента, переданный Gunicorn в WSGI."""
    return request.META.get("REMOTE_ADDR") or "unknown"


def _digest(value: str) -> str:
    secret = settings.SECRET_KEY.encode("utf-8")
    return hmac.new(secret, value.encode("utf-8"), hashlib.sha256).hexdigest()


def normalize_email(email: str) -> str:
    return email.strip().casefold()


def _key(kind: str, value: str) -> str:
    return f"{settings.RATE_LIMIT_KEY_PREFIX}:{kind}:{_digest(value)}"


def _consume(key: str) -> tuple[int, int]:
    try:
        result = _client().eval(
            _CONSUME_SCRIPT, 1, key, settings.LOGIN_RATE_WINDOW_SECONDS
        )
    except Exception as exc:  # noqa: BLE001 - любая ошибка Redis закрывает вход
        raise RateLimitUnavailable(str(exc)) from exc
    return int(result[0]), max(1, int(result[1]))


def _enforce_limit(key: str, limit: int) -> None:
    try:
        count, ttl = _consume(key)
    except RateLimitUnavailable as exc:
        raise APIError(
            503,
            SERVICE_UNAVAILABLE,
            "Сервис ограничения попыток временно недоступен",
        ) from exc
    if count > limit:
        raise Throttled(wait=ttl)


def enforce_login_request_limit(ip: str) -> None:
    if settings.RATE_LIMIT_ENABLED:
        _enforce_limit(_key("login-request", ip), settings.LOGIN_REQUEST_LIMIT)


def reserve_login_failure_slot(email: str, ip: str) -> None:
    """Резервирует попытку до проверки пароля, включая конкурентные запросы."""
    if settings.RATE_LIMIT_ENABLED:
        key = _key("login-failure", f"{normalize_email(email)}|{ip}")
        _enforce_limit(key, settings.LOGIN_FAILURE_LIMIT)


def refund_login_failure_slot(email: str, ip: str) -> None:
    if not settings.RATE_LIMIT_ENABLED:
        return
    key = _key("login-failure", f"{normalize_email(email)}|{ip}")
    try:
        _client().eval(_REFUND_SCRIPT, 1, key)
    except Exception:  # noqa: BLE001 - успешный вход не должен падать из-за refund
        pass
