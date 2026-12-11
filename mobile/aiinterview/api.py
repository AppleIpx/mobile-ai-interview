"""Асинхронный HTTP-клиент API v1 с TLS, refresh-ротацией и идемпотентностью."""

from __future__ import annotations

import asyncio
import json
import math
import time
import random
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Protocol

from .config import api_base_url, health_url, normalize_base_url
from .errors import (
    ActiveInterviewExists,
    ApiError,
    AuthExpired,
    ConsentRequired,
    NetworkError,
    NotFound,
    RateLimited,
    TlsError,
    ValidationError,
    fields_to_errors,
    message_for_code,
)
from .models import (
    ActionResult,
    Answer,
    Catalog,
    ConsentReceipt,
    Deletion,
    Interview,
    InterviewPage,
    Me,
    Statistics,
    Tokens,
    User,
)
from .tokens import TokenStore
from .validators import audio_content_type, validate_audio_file, validate_text


@dataclass(frozen=True)
class HttpRequest:
    method: str
    url: str
    headers: dict[str, str]
    params: dict[str, Any] | None = None
    json_body: Any | None = None
    data: dict[str, Any] | None = None
    files: dict[str, Any] | None = None
    timeout: tuple[float, float] = (5.0, 30.0)


@dataclass(frozen=True)
class HttpResponse:
    status_code: int
    headers: dict[str, str]
    content: bytes = b""

    def json(self) -> Any:
        if not self.content:
            return None
        return json.loads(self.content.decode("utf-8"))


class HttpTransport(Protocol):
    def send(self, request: HttpRequest) -> HttpResponse: ...


class RequestsTransport:
    """``requests`` с обязательной проверкой сертификата локальным CA."""

    def __init__(self, verify: str) -> None:
        if not verify:
            raise ValueError("CA bundle path is required")
        self.verify = verify
        import requests  # локальный импорт: unit-тесты используют fake transport

        self._requests = requests
        self._session = requests.Session()

    def send(self, request: HttpRequest) -> HttpResponse:
        kwargs: dict[str, Any] = {}
        if request.json_body is not None:
            kwargs["json"] = request.json_body
        if request.data is not None:
            kwargs["data"] = request.data
        if request.files is not None:
            kwargs["files"] = request.files
        try:
            response = self._session.request(
                request.method,
                request.url,
                headers=request.headers,
                params=request.params,
                timeout=request.timeout,
                verify=self.verify,  # verify=False запрещён
                **kwargs,
            )
        except self._requests.exceptions.SSLError as exc:
            raise TlsError(
                "Сертификат сервера не прошёл проверку. Используйте локальный CA "
                "проекта и адрес из SAN сертификата."
            ) from exc
        except self._requests.exceptions.Timeout as exc:
            raise NetworkError("Сервер не ответил вовремя") from exc
        except self._requests.exceptions.RequestException as exc:
            raise NetworkError(
                "Нет соединения с сервером. Проверьте сеть и адрес backend."
            ) from exc
        headers = {str(key).lower(): str(value) for key, value in response.headers.items()}
        return HttpResponse(
            status_code=response.status_code,
            headers=headers,
            content=response.content or b"",
        )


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
        details = error.get("details") if isinstance(error.get("details"), dict) else None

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


class AsyncApiClient:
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

    async def _save_tokens(self, tokens: Tokens | None, *, epoch: int | None = None) -> None:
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
                raise NetworkError("Результат обновления сессии неизвестен. Войдите снова.")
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
            raise RateLimited("Сервер просит подождать перед повтором.",
                              retry_after=math.ceil(remaining), status_code=429)
        url = f"{self.api_root}{path}"
        key = None
        if idempotent:
            key = idempotency_key or str(uuid.uuid4())

        attempt = 0
        reconcile_before_retry = (method == "PATCH" and path.startswith("/answers/")) or (method == "POST" and path.startswith("/items/") and path.endswith("/answers")) or (method == "POST" and path.startswith("/answers/") and path.endswith("/submit"))
        refreshed = False
        while True:
            self._check_epoch(epoch)
            remaining = self._retry_not_before - self._clock()
            if remaining > 0:
                if attempt == 0:
                    raise RateLimited("Сервер просит подождать перед повтором.", retry_after=math.ceil(remaining), status_code=429)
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
                if not idempotent or reconcile_before_retry or attempt >= self._max_attempts - 1:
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
                    self._retry_not_before = max(self._retry_not_before, self._clock() + retry_after)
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
                    self._retry_not_before = max(self._retry_not_before, self._clock() + retry_after)
                    raise RateLimited("Сервис временно недоступен.", retry_after=retry_after,
                                      status_code=response.status_code, idempotency_key=key)
                if idempotent and not reconcile_before_retry and attempt < self._max_attempts - 1:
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

    # --- auth ----------------------------------------------------------
    async def register(self, email: str, password: str, name: str) -> User:
        payload = await self._request(
            "POST",
            "/auth/register",
            json_body={"email": email, "password": password, "name": name},
            auth=False,
            idempotent=False,
        )
        return User.from_dict((payload or {}).get("user"))

    async def login(self, email: str, password: str) -> Tokens:
        epoch = self._session_epoch
        payload = await self._request(
            "POST",
            "/auth/login",
            json_body={"email": email, "password": password},
            auth=False,
            idempotent=False,
        )
        tokens = Tokens.from_dict(payload)
        if not tokens.is_complete():
            raise ApiError("Сервер не вернул токены")
        await self._save_tokens(tokens, epoch=epoch)
        self._refresh_uncertain = False
        self._session_lost_notified = False
        await self._set_refresh_pending(False, epoch)
        return tokens

    async def logout(self) -> bool:
        epoch = self._session_epoch
        tokens = self._tokens
        if tokens is None:
            return False
        try:
            await self._request(
                "POST",
                "/auth/logout",
                json_body={"refresh": tokens.refresh},
                auth=True,
                idempotent=False,
                allow_refresh=True,
            )
            return True
        finally:
            await self._save_tokens(None, epoch=epoch)

    # --- profile и согласие -------------------------------------------
    async def get_me(self) -> Me:
        payload = await self._request("GET", "/me")
        return Me.from_dict(payload)

    async def patch_me(
        self,
        *,
        name: str | None = None,
        theme: str | None = None,
        idempotency_key: str | None = None,
    ) -> User:
        body: dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if theme is not None:
            body["theme"] = theme
        payload = await self._request(
            "PATCH",
            "/me",
            json_body=body,
            idempotency_key=idempotency_key,
        )
        return User.from_dict((payload or {}).get("user"))

    async def delete_me(self, *, idempotency_key: str | None = None) -> Deletion:
        payload = await self._request(
            "DELETE", "/me", idempotency_key=idempotency_key
        )
        return Deletion.from_dict(payload)

    async def accept_consent(
        self, version: str, *, idempotency_key: str | None = None
    ) -> ConsentReceipt:
        payload = await self._request(
            "POST",
            "/consents",
            json_body={"version": version},
            idempotency_key=idempotency_key,
        )
        return ConsentReceipt.from_dict(payload)

    # --- каталог и интервью -------------------------------------------
    async def get_catalog(self, level: str) -> Catalog:
        payload = await self._request(
            "GET", "/catalog", params={"level": level}, auth=True, idempotent=False
        )
        return Catalog.from_dict(payload)

    async def create_interview(
        self,
        *,
        mode: str,
        specialization_id: str,
        level: str,
        topic_ids: list[str],
        question_count: int,
        idempotency_key: str | None = None,
    ) -> Interview:
        payload = await self._request(
            "POST",
            "/interviews",
            json_body={
                "mode": mode,
                "specialization_id": specialization_id,
                "level": level,
                "topic_ids": topic_ids,
                "question_count": question_count,
            },
            idempotency_key=idempotency_key,
        )
        return Interview.from_dict(payload)

    async def list_interviews(
        self, *, cursor: str | None = None, limit: int = 20
    ) -> InterviewPage:
        if not 1 <= limit <= 100:
            raise ValueError("limit должен быть 1–100")
        params: dict[str, Any] = {"limit": limit}
        if cursor:
            params["cursor"] = cursor
        payload = await self._request(
            "GET", "/interviews", params=params, auth=True, idempotent=False
        )
        return InterviewPage.from_dict(payload)

    async def get_active_interview(self) -> Interview | None:
        try:
            payload = await self._request(
                "GET", "/interviews/active", auth=True, idempotent=False
            )
        except NotFound:
            return None
        return Interview.from_dict(payload)

    async def get_interview(self, interview_id: str) -> Interview:
        payload = await self._request(
            "GET",
            f"/interviews/{interview_id}",
            auth=True,
            idempotent=False,
        )
        return Interview.from_dict(payload)

    async def finish_interview(
        self, interview_id: str, *, idempotency_key: str | None = None
    ) -> Interview:
        payload = await self._request(
            "POST",
            f"/interviews/{interview_id}/finish",
            json_body={},
            idempotency_key=idempotency_key,
        )
        return Interview.from_dict(payload)

    async def skip_item(
        self, item_id: str, *, idempotency_key: str | None = None
    ) -> Interview:
        payload = await self._request(
            "POST",
            f"/items/{item_id}/skip",
            json_body={},
            idempotency_key=idempotency_key,
        )
        return Interview.from_dict(payload)

    # --- ответы --------------------------------------------------------
    async def create_text_answer(
        self,
        item_id: str,
        kind: str,
        text: str,
        *,
        idempotency_key: str | None = None,
    ) -> Answer:
        validate_text(text)
        payload = await self._request(
            "POST",
            f"/items/{item_id}/answers",
            json_body={"kind": kind, "text": text},
            idempotency_key=idempotency_key,
        )
        return Answer.from_dict(payload)

    async def create_audio_answer(
        self,
        item_id: str,
        kind: str,
        file_path: str,
        *,
        idempotency_key: str | None = None,
    ) -> Answer:
        path = validate_audio_file(file_path)
        content = path.read_bytes()
        payload = await self._request(
            "POST",
            f"/items/{item_id}/answers",
            data={"kind": kind},
            files={
                "file": (
                    path.name,
                    content,
                    audio_content_type(path),
                )
            },
            idempotency_key=idempotency_key,
            timeout=(5.0, 120.0),
        )
        return Answer.from_dict(payload)

    async def patch_answer(
        self, answer_id: str, text: str, *, idempotency_key: str | None = None
    ) -> Answer:
        validate_text(text)
        payload = await self._request(
            "PATCH",
            f"/answers/{answer_id}",
            json_body={"text": text},
            idempotency_key=idempotency_key,
        )
        return Answer.from_dict(payload)

    async def submit_answer(
        self, answer_id: str, *, idempotency_key: str | None = None
    ) -> ActionResult:
        payload = await self._request(
            "POST",
            f"/answers/{answer_id}/submit",
            json_body={},
            idempotency_key=idempotency_key,
        )
        return ActionResult.from_dict(payload)

    async def retry_answer(
        self, answer_id: str, *, idempotency_key: str | None = None
    ) -> ActionResult:
        payload = await self._request(
            "POST",
            f"/answers/{answer_id}/retry",
            json_body={},
            idempotency_key=idempotency_key,
        )
        return ActionResult.from_dict(payload)

    async def get_answer(self, answer_id: str) -> Answer:
        payload = await self._request(
            "GET", f"/answers/{answer_id}", auth=True, idempotent=False
        )
        return Answer.from_dict(payload)

    async def get_statistics(self) -> Statistics:
        payload = await self._request(
            "GET", "/statistics", auth=True, idempotent=False
        )
        return Statistics.from_dict(payload)

    async def delete_audio(self, *, idempotency_key: str | None = None) -> None:
        await self._request(
            "DELETE", "/me/audio", idempotency_key=idempotency_key
        )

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
