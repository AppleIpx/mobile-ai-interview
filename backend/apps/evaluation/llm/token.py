"""OAuth-токен GigaChat: process-wide кеш, Refresh и явные бюджеты.

Токен и credentials никогда не логируются. Перед каждым физическим OAuth
вызывается callback резервирования; при исчерпании бюджета сеть не вызывается.
"""

from __future__ import annotations

import random
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

from apps.evaluation.llm.config import GigaChatConfig
from apps.evaluation.llm.errors import (
    LLMAuthError,
    LLMConfigError,
    LLMRetryAfterTooLong,
    LLMTransientError,
)


@dataclass(frozen=True)
class AccessToken:
    access_token: str = field(repr=False)
    expires_at_ms: int = 0

    def usable(self, *, now_ms: int, buffer_seconds: int) -> bool:
        return self.expires_at_ms > now_ms + buffer_seconds * 1000


def parse_retry_after(headers: httpx.Headers | None) -> float | None:
    """Прочитать Retry-After в секундах или HTTP-date. Неверное значение → None."""
    if not headers:
        return None
    raw = headers.get("retry-after")
    if raw is None:
        return None
    raw = raw.strip()
    if not raw:
        return None
    try:
        seconds = float(raw)
    except ValueError:
        try:
            moment = parsedate_to_datetime(raw)
        except (TypeError, ValueError, OverflowError):
            return None
        if moment is None:
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        seconds = (moment - datetime.now(timezone.utc)).total_seconds()
    if seconds < 0:
        return 0.0
    return seconds


class _TokenCache:
    """Кеш токенов по (auth_url, scope, sha256(credentials))."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._values: dict[tuple[str, str, str], AccessToken] = {}
        self._locks: dict[tuple[str, str, str], threading.Lock] = {}

    def lock_for(self, key: tuple[str, str, str]) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(key, threading.Lock())

    def get(self, key: tuple[str, str, str]) -> AccessToken | None:
        with self._guard:
            return self._values.get(key)

    def set(self, key: tuple[str, str, str], token: AccessToken) -> None:
        with self._guard:
            self._values[key] = token

    def drop(self, key: tuple[str, str, str]) -> None:
        with self._guard:
            self._values.pop(key, None)

    def clear(self) -> None:
        with self._guard:
            self._values.clear()


CACHE = _TokenCache()


class GigaChatTokenManager:
    """Один OAuth-клиент на конфигурацию; кеш разделяется процессами потока."""

    def __init__(
        self,
        config: GigaChatConfig,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep=time.sleep,
    ) -> None:
        self._config = config
        self._transport = transport
        self._sleep = sleep
        self._key = (
            config.auth_url,
            config.scope,
            config.credentials_fingerprint,
        )

    @property
    def key(self) -> tuple[str, str, str]:
        return self._key

    def invalidate(self) -> None:
        CACHE.drop(self._key)

    def get_token(self, reserve_attempt) -> AccessToken:
        """Вернуть валидный токен; перед физическим OAuth вызвать reserve_attempt."""
        self._config.validate()
        with CACHE.lock_for(self._key):
            token = CACHE.get(self._key)
            now_ms = int(time.time() * 1000)
            if token is not None and token.usable(
                now_ms=now_ms,
                buffer_seconds=self._config.token_expiry_buffer_seconds,
            ):
                return token

            attempts = 0
            last_error: Exception | None = None
            while attempts < self._config.max_oauth_attempts:
                attempts += 1
                reserve_attempt()
                try:
                    token = self._request_token()
                except LLMAuthError:
                    self.invalidate()
                    raise
                except LLMTransientError as exc:
                    last_error = exc
                    if attempts >= self._config.max_oauth_attempts:
                        raise
                    delay = self._retry_delay(attempts, exc.retry_after)
                    self._sleep(delay)
                    continue
                CACHE.set(self._key, token)
                return token
            raise LLMTransientError(
                "OAuth GigaChat недоступен",
                retry_after=getattr(last_error, "retry_after", None),
            )

    def _retry_delay(self, attempts: int, retry_after: float | None) -> float:
        base = float(2 ** (attempts - 1))
        delay = max(base + random.random() * 0.5, retry_after or 0.0)
        if (
            retry_after is not None
            and retry_after > self._config.max_retry_after_seconds
        ):
            raise LLMRetryAfterTooLong(
                "OAuth GigaChat просит слишком долгую паузу", retry_after=retry_after
            )
        if delay > self._config.max_retry_after_seconds:
            raise LLMRetryAfterTooLong(
                "Пауза OAuth GigaChat превышает лимит", retry_after=delay
            )
        return delay

    def _request_token(self) -> AccessToken:
        headers = {
            "Authorization": f"Basic {self._config.credentials}",
            "RqUID": str(uuid.uuid4()),
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        }
        kwargs: dict = {
            "headers": headers,
            "timeout": self._config.timeout_seconds,
            "trust_env": False,
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        else:
            kwargs["verify"] = self._config.ssl_context()
        try:
            with httpx.Client(**kwargs) as client:
                response = client.post(
                    self._config.auth_url, data={"scope": self._config.scope}
                )
        except httpx.TimeoutException as exc:
            raise LLMTransientError("OAuth GigaChat: таймаут") from exc
        except httpx.TransportError as exc:
            raise LLMTransientError("OAuth GigaChat: сеть недоступна") from exc

        if response.status_code in (401, 403):
            raise LLMAuthError("OAuth GigaChat отклонил credentials")
        if response.status_code == 429 or response.status_code >= 500:
            raise LLMTransientError(
                "OAuth GigaChat временно недоступен",
                retry_after=parse_retry_after(response.headers),
            )
        if response.status_code != 200:
            raise LLMConfigError("OAuth GigaChat вернул неожиданный статус")

        try:
            payload = response.json()
        except ValueError as exc:
            raise LLMConfigError("OAuth GigaChat вернул некорректный JSON") from exc
        if not isinstance(payload, dict):
            raise LLMConfigError("OAuth GigaChat вернул некорректный JSON")
        access_token = payload.get("access_token")
        expires_at = payload.get("expires_at")
        if not isinstance(access_token, str) or not access_token:
            raise LLMConfigError("OAuth GigaChat не вернул access_token")
        if isinstance(expires_at, bool) or not isinstance(expires_at, int):
            raise LLMConfigError("OAuth GigaChat не вернул expires_at")
        return AccessToken(access_token=access_token, expires_at_ms=expires_at)
