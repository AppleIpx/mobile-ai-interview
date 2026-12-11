"""Сетевые запросы, ротация сессии и повторные попытки."""

from __future__ import annotations

import asyncio
import json
import math
import random
import time
import uuid
from typing import Any

from ..config import api_base_url, health_url, normalize_base_url
from ..errors import (
    ApiError,
    AuthExpired,
    NetworkError,
    RateLimited,
    TlsError,
)
from ..models import (
    Tokens,
)
from ..tokens import TokenStore
from .endpoints.answers import AnswerEndpoints
from .endpoints.authentication import AuthenticationEndpoints
from .endpoints.interviews import InterviewEndpoints
from .endpoints.profile import ProfileEndpoints
from .endpoints.queries import QueryEndpoints
from .responses import error_from_response, parse_retry_after
from .transport import HttpRequest, HttpResponse, HttpTransport, RequestsTransport


class AsyncApiClient(
    AuthenticationEndpoints,
    ProfileEndpoints,
    InterviewEndpoints,
    AnswerEndpoints,
    QueryEndpoints,
):
    """Клиент API. Все сетевые вызовы — async; ``requests`` уходит в поток."""

    def __init__(
        self,
        base_url: str,
        ca_path: str,
        token_store: TokenStore,
        *,
        transport: HttpTransport | None = None,
        sleep=None,
        jitter=None,
        on_session_lost=None,
        max_attempts: int = 3,
        max_auto_retry_after: float = 10.0,
    ) -> None:
        self.base_url = normalize_base_url(base_url)
        self.ca_path = ca_path
        self._tokens_store = token_store
        if hasattr(token_store, "set_origin"):
            token_store.set_origin(self.base_url)
        self._transport = transport or RequestsTransport(ca_path)
        self._sleep = sleep or asyncio.sleep
        self._jitter = jitter or random.random
        self._on_session_lost = on_session_lost
        self._max_attempts = max(1, max_attempts)
        self._max_auto_retry_after = max_auto_retry_after
        self._tokens: Tokens | None = None
        self._refresh_lock = asyncio.Lock()
        self._token_lock = asyncio.Lock()
        self._session_epoch = 0
        self._retry_not_before = 0.0
        self._clock = time.monotonic
        self._refresh_uncertain = False
        self._session_lost_notified = False

    # --- lifecycle -----------------------------------------------------
    async def initialize(self) -> Tokens | None:
        epoch = self._session_epoch
        tokens = await self._tokens_store.load()
        pending = False
        if hasattr(self._tokens_store, "is_refresh_pending"):
            pending = await self._tokens_store.is_refresh_pending()
        self._check_epoch(epoch)
        self._tokens = tokens
        self._refresh_uncertain = pending
        return self._tokens

    def set_tokens(self, tokens: Tokens | None) -> None:
        self._tokens = tokens

    def set_session_lost_callback(self, callback) -> None:
        self._on_session_lost = callback

    @property
    def tokens(self) -> Tokens | None:
        return self._tokens

    @property
    def api_root(self) -> str:
        return api_base_url(self.base_url)

    def reconfigure(self, base_url: str, ca_path: str) -> None:
        self.base_url = normalize_base_url(base_url)
        if hasattr(self._tokens_store, "set_origin"):
            self._tokens_store.set_origin(self.base_url)
        self.ca_path = ca_path
        self._transport = RequestsTransport(ca_path)
        self._session_lost_notified = False
        self._retry_not_before = 0.0

    def invalidate_session(self) -> None:
        self._session_epoch += 1
        self._tokens = None

    def _check_epoch(self, epoch: int) -> None:
        if epoch != self._session_epoch:
            raise asyncio.CancelledError("Сессия изменилась")

    async def _save_tokens(
        self, tokens: Tokens | None, *, epoch: int | None = None
    ) -> None:
        async with self._token_lock:
            if epoch is not None:
                self._check_epoch(epoch)
            if tokens is None:
                await self._tokens_store.clear()
            else:
                await self._tokens_store.save(tokens)
            if epoch is not None:
                self._check_epoch(epoch)
            self._tokens = tokens

    async def _set_refresh_pending(self, pending: bool, epoch: int) -> None:
        async with self._token_lock:
            self._check_epoch(epoch)
            if hasattr(self._tokens_store, "set_refresh_pending"):
                await self._tokens_store.set_refresh_pending(pending)
            self._check_epoch(epoch)

    async def _drop_session(self, *, epoch: int | None = None) -> None:
        await self._save_tokens(None, epoch=epoch)
        if not self._session_lost_notified:
            self._session_lost_notified = True
            if self._on_session_lost is not None:
                self._on_session_lost()

    # --- transport -----------------------------------------------------
    def _headers(
        self,
        *,
        auth: bool,
        idempotency_key: str | None,
        json_body: Any | None,
        has_files: bool,
    ) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "Accept-Language": "ru",
            "User-Agent": "AIInterviewMobile/0.1",
        }
        if auth and self._tokens is not None:
            headers["Authorization"] = f"Bearer {self._tokens.access}"
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        if json_body is not None and not has_files:
            headers["Content-Type"] = "application/json; charset=utf-8"
        return headers

    async def _send(self, request: HttpRequest) -> HttpResponse:
        return await asyncio.to_thread(self._transport.send, request)

    def _backoff(self, attempt: int) -> float:
        base = min(8.0, 0.5 * (2**attempt))
        return base + 0.5 * float(self._jitter())

    async def _ensure_refreshed(self, access_used: str | None, epoch: int) -> bool:
        """Single-flight refresh: параллельные 401 не порождают второй refresh."""

        async with self._refresh_lock:
            self._check_epoch(epoch)
            current = self._tokens
            if current is None:
                return False
            if self._refresh_uncertain:
                raise NetworkError(
                    "Результат обновления сессии неизвестен. Войдите снова."
                )
            if access_used is not None and current.access != access_used:
                # Другая корутина уже обновила пару, пока мы ждали блокировку.
                return True
            await self._set_refresh_pending(True, epoch)
            try:
                payload = await self._request(
                    "POST",
                    "/auth/refresh",
                    json_body={"refresh": current.refresh},
                    auth=False,
                    idempotent=False,
                    allow_refresh=False,
                )
            except AuthExpired:
                await self._drop_session(epoch=epoch)
                return False
            except (NetworkError, TlsError):
                self._refresh_uncertain = True
                raise
            except ApiError as exc:
                if exc.status_code == 401:
                    await self._drop_session(epoch=epoch)
                    return False
                if exc.status_code != 429:
                    self._refresh_uncertain = True
                else:
                    await self._set_refresh_pending(False, epoch)
                raise
            self._check_epoch(epoch)
            tokens = Tokens.from_dict(payload)
            if not tokens.is_complete():
                await self._drop_session(epoch=epoch)
                return False
            await self._save_tokens(tokens, epoch=epoch)
            self._refresh_uncertain = False
            await self._set_refresh_pending(False, epoch)
            return True

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any | None = None,
        data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        auth: bool = True,
        idempotent: bool = True,
        idempotency_key: str | None = None,
        timeout: tuple[float, float] = (5.0, 30.0),
        allow_refresh: bool = True,
    ) -> Any:
        epoch = self._session_epoch
        remaining = self._retry_not_before - self._clock()
        if remaining > 0:
            raise RateLimited(
                "Сервер просит подождать перед повтором.",
                retry_after=math.ceil(remaining),
                status_code=429,
            )
        url = f"{self.api_root}{path}"
        key = None
        if idempotent:
            key = idempotency_key or str(uuid.uuid4())

        attempt = 0
        reconcile_before_retry = (
            (method == "PATCH" and path.startswith("/answers/"))
            or (
                method == "POST"
                and path.startswith("/items/")
                and path.endswith("/answers")
            )
            or (
                method == "POST"
                and path.startswith("/answers/")
                and path.endswith("/submit")
            )
        )
        refreshed = False
        while True:
            self._check_epoch(epoch)
            remaining = self._retry_not_before - self._clock()
            if remaining > 0:
                if attempt == 0:
                    raise RateLimited(
                        "Сервер просит подождать перед повтором.",
                        retry_after=math.ceil(remaining),
                        status_code=429,
                    )
                await self._sleep(remaining)
                continue
            access_used = self._tokens.access if self._tokens is not None else None
            headers = self._headers(
                auth=auth,
                idempotency_key=key,
                json_body=json_body,
                has_files=files is not None,
            )
            request = HttpRequest(
                method=method,
                url=url,
                headers=headers,
                params=params,
                json_body=json_body,
                data=data,
                files=files,
                timeout=timeout,
            )
            try:
                response = await self._send(request)
                self._check_epoch(epoch)
            except TlsError:
                self._check_epoch(epoch)
                raise
            except NetworkError:
                self._check_epoch(epoch)
                if (
                    not idempotent
                    or reconcile_before_retry
                    or attempt >= self._max_attempts - 1
                ):
                    raise
                await self._sleep(self._backoff(attempt))
                attempt += 1
                continue

            if response.status_code == 401 and auth:
                if allow_refresh and not refreshed:
                    refreshed = True
                    if await self._ensure_refreshed(access_used, epoch):
                        if path == "/auth/logout" and self._tokens is not None:
                            json_body = {"refresh": self._tokens.refresh}
                        continue
                await self._drop_session(epoch=epoch)
                raise AuthExpired("Сессия истекла. Войдите снова.")

            if 200 <= response.status_code < 300:
                return self._decode(response)

            if response.status_code == 429:
                retry_after = parse_retry_after(response.headers.get("retry-after"))
                if retry_after:
                    self._retry_not_before = max(
                        self._retry_not_before, self._clock() + retry_after
                    )
                can_wait = (
                    retry_after is not None
                    and retry_after <= self._max_auto_retry_after
                )
                if idempotent and can_wait and attempt < self._max_attempts - 1:
                    await self._sleep(max(self._backoff(attempt), float(retry_after)))
                    attempt += 1
                    continue
                error = error_from_response(response)
                if isinstance(error, RateLimited):
                    error.idempotency_key = key
                raise error

            if 500 <= response.status_code < 600:
                retry_after = parse_retry_after(response.headers.get("retry-after"))
                if retry_after:
                    self._retry_not_before = max(
                        self._retry_not_before, self._clock() + retry_after
                    )
                    raise RateLimited(
                        "Сервис временно недоступен.",
                        retry_after=retry_after,
                        status_code=response.status_code,
                        idempotency_key=key,
                    )
                if (
                    idempotent
                    and not reconcile_before_retry
                    and attempt < self._max_attempts - 1
                ):
                    await self._sleep(self._backoff(attempt))
                    attempt += 1
                    continue
                raise error_from_response(response)

            raise error_from_response(response)

    @staticmethod
    def _decode(response: HttpResponse) -> Any:
        if response.status_code == 204 or not response.content:
            return None
        try:
            return response.json()
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ApiError("Сервер вернул неожиданный ответ") from exc

    async def health(self) -> bool:
        response = await self._send(
            HttpRequest(
                method="GET",
                url=health_url(self.base_url),
                headers={"Accept": "application/json"},
                timeout=(5.0, 8.0),
            )
        )
        if response.status_code != 200:
            raise error_from_response(response)
        payload = self._decode(response)
        if not isinstance(payload, dict) or payload.get("status") != "ok":
            raise ApiError("Проверка соединения не прошла")
        return True
