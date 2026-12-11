from __future__ import annotations

import asyncio
import threading
import time
import wave
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

import pytest

from aiinterview.api import (
    AsyncApiClient,
    HttpRequest,
    HttpResponse,
    error_from_response,
    parse_retry_after,
)
from aiinterview.errors import (
    ApiError,
    AuthExpired,
    NetworkError,
    NotFound,
    RateLimited,
    ValidationError,
)
from aiinterview.tokens import InMemoryTokenStore
from conftest import FakeSleep, FakeTransport, json_response


def make_client(
    transport,
    store: InMemoryTokenStore,
    *,
    sleep: FakeSleep | None = None,
    jitter=lambda: 0.0,
    max_auto_retry_after: float = 10.0,
) -> AsyncApiClient:
    client = AsyncApiClient(
        "https://localhost:18766",
        "/tmp/ca.crt",
        store,
        transport=transport,
        sleep=sleep or FakeSleep(),
        jitter=jitter,
        max_auto_retry_after=max_auto_retry_after,
    )
    client.set_tokens(store.tokens)
    return client


USER = {"id": "u-1", "email": "a@b.c", "name": "Имя", "theme": "system"}
ME = {"user": USER, "consent_version": None}
ANSWER = {
    "id": "a-1",
    "kind": "main",
    "input_type": "text",
    "state": "submitted",
    "transcript": "текст",
    "error": None,
}
TOKENS = {"access": "access-new", "refresh": "refresh-new", "expires_in": 900}


async def test_login_saves_tokens_and_uses_no_auth_idempotency(token_store) -> None:
    transport = FakeTransport([json_response(200, TOKENS)])
    client = make_client(transport, token_store)
    tokens = await client.login("a@b.c", "secret")
    assert tokens.access == "access-new"
    assert token_store.tokens.access == "access-new"
    request = transport.requests[0]
    assert request.url.endswith("/api/v1/auth/login")
    assert "Authorization" not in request.headers
    assert "Idempotency-Key" not in request.headers


async def test_authenticated_get_and_error_parsing(token_store) -> None:
    error = {
        "error": {
            "code": "NOT_FOUND",
            "message": "Интервью не найдено",
            "request_id": "req-1",
            "details": {"fields": {"email": ["Плохой email"]}},
        }
    }
    transport = FakeTransport([json_response(404, error)])
    client = make_client(transport, token_store)
    with pytest.raises(NotFound) as exc:
        await client.get_interview("i-1")
    assert exc.value.request_id == "req-1"
    assert exc.value.details["fields"]["email"] == ["Плохой email"]
    assert transport.requests[0].headers["Authorization"] == "Bearer access-old"


async def test_validation_error_fields_mapping(token_store) -> None:
    payload = {
        "error": {
            "code": "INVALID_INPUT",
            "message": "Неверный запрос",
            "request_id": "req-2",
            "details": {"fields": {"email": ["Email уже зарегистрирован"]}},
        }
    }
    transport = FakeTransport([json_response(400, payload)])
    client = make_client(transport, token_store)
    with pytest.raises(ValidationError) as exc:
        await client.register("a@b.c", "password123", "Имя")
    assert exc.value.field_errors == {"email": "Email уже зарегистрирован"}


async def test_single_flight_refresh(token_store) -> None:
    refresh_calls = 0
    lock = threading.Lock()

    def responder(request: HttpRequest) -> HttpResponse:
        nonlocal refresh_calls
        if request.url.endswith("/auth/refresh"):
            with lock:
                refresh_calls += 1
            time.sleep(0.02)
            return json_response(200, TOKENS)
        if request.headers.get("Authorization") == "Bearer access-old":
            return json_response(
                401,
                {
                    "error": {
                        "code": "UNAUTHENTICATED",
                        "message": "Нет или истёк токен",
                        "request_id": "r",
                    }
                },
            )
        return json_response(200, ME)

    transport = FakeTransport(responder)
    client = make_client(transport, token_store)
    first, second = await asyncio.gather(client.get_me(), client.get_me())
    assert first.user.id == "u-1"
    assert second.user.id == "u-1"
    assert refresh_calls == 1
    assert token_store.tokens.access == "access-new"
    refreshed = [r for r in transport.requests if r.url.endswith("/auth/refresh")]
    assert len(refreshed) == 1


async def test_refresh_failure_clears_tokens_and_notifies_once(token_store) -> None:
    lost: list[bool] = []

    def responder(request: HttpRequest) -> HttpResponse:
        return json_response(
            401,
            {
                "error": {
                    "code": "UNAUTHENTICATED",
                    "message": "Нет или истёк токен",
                    "request_id": "r",
                }
            },
        )

    transport = FakeTransport(responder)
    client = make_client(transport, token_store)
    client.set_session_lost_callback(lambda: lost.append(True))
    with pytest.raises(AuthExpired):
        await client.get_me()
    assert token_store.tokens is None
    assert lost == [True]


async def test_429_retries_same_idempotency_key_and_honours_retry_after(token_store) -> None:
    sleep = FakeSleep()
    rate = {
        "error": {
            "code": "RATE_LIMITED",
            "message": "Слишком много запросов",
            "request_id": "r",
        }
    }
    transport = FakeTransport(
        [
            json_response(429, rate, headers={"Retry-After": "2"}),
            json_response(
                202,
                {"answer": ANSWER, "item_state": "evaluation_pending"},
            ),
        ]
    )
    client = make_client(transport, token_store, sleep=sleep)
    now = [0.0]
    client._clock = lambda: now[0]
    async def advance(delay):
        sleep.delays.append(delay)
        now[0] += delay
    client._sleep = advance
    result = await client.submit_answer("a-1")
    assert result.item_state == "evaluation_pending"
    keys = [r.headers.get("Idempotency-Key") for r in transport.requests]
    assert len(keys) == 2
    assert keys[0] == keys[1]
    assert keys[0]
    assert sleep.delays == [2.0]


async def test_5xx_submit_is_not_retried_without_reconciliation(token_store) -> None:
    transport = FakeTransport([
        json_response(503, {"error": {"code": "SERVICE_UNAVAILABLE", "message": "x"}}),
    ])
    client = make_client(transport, token_store)
    with pytest.raises(ApiError):
        await client.submit_answer("a-1")
    assert len(transport.requests) == 1


async def test_4xx_not_retried(token_store) -> None:
    transport = FakeTransport(
        [
            json_response(
                400,
                {"error": {"code": "INVALID_INPUT", "message": "Плохо", "request_id": "r"}},
            )
        ]
    )
    client = make_client(transport, token_store)
    with pytest.raises(ApiError):
        await client.submit_answer("a-1")
    assert len(transport.requests) == 1


async def test_large_retry_after_surfaces_rate_limit(token_store) -> None:
    transport = FakeTransport(
        [
            json_response(
                429,
                {"error": {"code": "RATE_LIMITED", "message": "Позже", "request_id": "r"}},
                headers={"Retry-After": "120"},
            )
        ]
    )
    client = make_client(transport, token_store)
    with pytest.raises(RateLimited) as exc:
        await client.submit_answer("a-1")
    assert exc.value.retry_after == 120
    assert exc.value.idempotency_key
    assert len(transport.requests) == 1


async def test_network_error_backoff_with_jitter(token_store) -> None:
    sleep = FakeSleep()
    transport = FakeTransport(
        [
            NetworkError("down"),
            NetworkError("down"),
            json_response(200, ME),
        ]
    )
    client = make_client(transport, token_store, sleep=sleep, jitter=lambda: 0.5)
    await client.get_me()
    assert sleep.delays == [0.75, 1.25]


async def test_parse_retry_after_http_date() -> None:
    moment = datetime.now(timezone.utc) + timedelta(seconds=5)
    value = format_datetime(moment, usegmt=True)
    seconds = parse_retry_after(value)
    assert seconds is not None
    assert 3 <= seconds <= 6


async def test_non_json_413_maps_to_file_too_large() -> None:
    response = HttpResponse(status_code=413, headers={}, content=b"<html>too large</html>")
    error = error_from_response(response)
    assert error.code == "FILE_TOO_LARGE"


async def test_audio_multipart_and_validation(tmp_path: Path, token_store) -> None:
    path = tmp_path / "answer.wav"
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * 16000)
    transport = FakeTransport(
        [
            json_response(
                202,
                {
                    "id": "a-audio",
                    "kind": "main",
                    "input_type": "audio",
                    "state": "transcribing",
                    "transcript": None,
                    "error": None,
                },
            )
        ]
    )
    client = make_client(transport, token_store)
    answer = await client.create_audio_answer("i-1", "main", str(path))
    assert answer.state == "transcribing"
    request = transport.requests[0]
    assert request.files is not None
    filename, content, content_type = request.files["file"]
    assert filename == "answer.wav"
    assert content_type == "audio/wav"
    assert request.data == {"kind": "main"}
    assert "Content-Type" not in request.headers


def test_text_validation_bounds() -> None:
    from aiinterview.validators import validate_text

    with pytest.raises(ValidationError):
        validate_text("")
    with pytest.raises(ValidationError):
        validate_text("x" * 8001)
    assert validate_text("x" * 8000) == "x" * 8000


def test_audio_size_validation(tmp_path: Path) -> None:
    from aiinterview.validators import MAX_AUDIO_BYTES, validate_audio_file

    path = tmp_path / "big.wav"
    with open(path, "wb") as handle:
        handle.truncate(MAX_AUDIO_BYTES + 1)
    with pytest.raises(ValidationError):
        validate_audio_file(path)


async def test_active_interview_404_returns_none(token_store) -> None:
    transport = FakeTransport(
        [
            json_response(
                404,
                {"error": {"code": "NOT_FOUND", "message": "Нет", "request_id": "r"}},
            )
        ]
    )
    client = make_client(transport, token_store)
    assert await client.get_active_interview() is None


async def test_list_interviews_params(token_store) -> None:
    transport = FakeTransport([json_response(200, {"items": [], "next_cursor": None})])
    client = make_client(transport, token_store)
    await client.list_interviews(cursor="abc", limit=7)
    assert transport.requests[0].params == {"limit": 7, "cursor": "abc"}


async def test_logout_clears_tokens_even_on_error(token_store) -> None:
    transport = FakeTransport(
        [
            json_response(
                401,
                {"error": {"code": "UNAUTHENTICATED", "message": "x", "request_id": "r"}},
            ),
            json_response(401, {"error": {"code": "UNAUTHENTICATED", "message": "x", "request_id": "r"}}),
        ]
    )
    client = make_client(transport, token_store)
    with pytest.raises(AuthExpired):
        await client.logout()
    assert token_store.tokens is None

async def test_uncertain_refresh_keeps_tokens_and_is_not_repeated(token_store) -> None:
    def respond(request):
        if request.url.endswith('/auth/refresh'):
            return json_response(503, {'error': {'code': 'SERVICE_UNAVAILABLE', 'message': 'x'}})
        return json_response(401, {'error': {'code': 'UNAUTHENTICATED', 'message': 'x'}})
    transport = FakeTransport(respond)
    client = make_client(transport, token_store)
    with pytest.raises(ApiError):
        await client.get_me()
    assert client.tokens is not None
    with pytest.raises(NetworkError):
        await client.get_me()
    assert sum(r.url.endswith('/auth/refresh') for r in transport.requests) == 1

async def test_old_401_cannot_drop_new_session(token_store) -> None:
    import asyncio
    from aiinterview.models import Tokens
    transport = FakeTransport([])
    client = make_client(transport, token_store)
    entered, release = asyncio.Event(), asyncio.Event()
    async def send(_request):
        entered.set()
        await release.wait()
        return json_response(401, {'error': {'code': 'UNAUTHENTICATED', 'message': 'expired'}})
    client._send = send
    pending = asyncio.create_task(client.get_me())
    await entered.wait()
    client.invalidate_session()
    fresh = Tokens(access='new-user', refresh='new-refresh')
    await client._save_tokens(fresh)
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await pending
    assert client.tokens == fresh
    assert token_store.tokens == fresh

async def test_retry_after_blocks_other_actions_and_manual_retry(token_store) -> None:
    transport = FakeTransport([json_response(429, {'error': {'code': 'RATE_LIMITED'}}, headers={'Retry-After': '60'})])
    client = make_client(transport, token_store)
    with pytest.raises(RateLimited):
        await client.submit_answer('a-1')
    with pytest.raises(RateLimited):
        await client.get_me()
    with pytest.raises(RateLimited):
        await client.submit_answer('a-1')
    assert len(transport.requests) == 1

async def test_old_login_response_cannot_replace_new_session(token_store) -> None:
    import asyncio
    from aiinterview.models import Tokens
    client = make_client(FakeTransport([]), token_store)
    entered, release = asyncio.Event(), asyncio.Event()
    async def send(_request):
        entered.set()
        await release.wait()
        return json_response(200, TOKENS)
    client._send = send
    old = asyncio.create_task(client.login('old@example.com', 'password'))
    await entered.wait()
    client.invalidate_session()
    fresh = Tokens(access='other-user', refresh='other-refresh')
    await client._save_tokens(fresh)
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await old
    assert client.tokens == token_store.tokens == fresh

async def test_old_tokens_rejected_after_failed_delete_and_origin_change() -> None:
    from aiinterview.tokens import SecureTokenStore
    from aiinterview.models import Tokens
    class Storage:
        def __init__(self): self.values = {}
        async def get(self, key): return self.values.get(key)
        async def set(self, key, value): self.values[key] = value
        async def remove(self, key): raise OSError('secure storage unavailable')
    storage = Storage()
    old = SecureTokenStore(storage)
    old.set_origin('https://old.local')
    await old.save(Tokens(access='old-access', refresh='old-refresh'))
    await old.clear()
    restarted = SecureTokenStore(storage)
    transport = FakeTransport([json_response(200, {"status": "ok"})])
    client = AsyncApiClient('https://new.local', 'ca', restarted, transport=transport)
    assert await client.initialize() is None
    await client.health()
    assert 'Authorization' not in transport.requests[0].headers

async def test_concurrent_retry_after_extension_blocks_early_retry(token_store) -> None:
    import asyncio
    client = make_client(FakeTransport([]), token_store)
    now = [0.0]
    client._clock = lambda: now[0]
    both_started = asyncio.Event()
    second_response = asyncio.Event()
    first_sleep = asyncio.Event()
    wake_first = asyncio.Event()
    wake_rest = asyncio.Event()
    calls = []
    async def send(request):
        calls.append((request.url, now[0]))
        if len(calls) == 1:
            await both_started.wait()
            return json_response(429, {'error': {'code': 'RATE_LIMITED'}}, headers={'Retry-After': '2'})
        if len(calls) == 2:
            both_started.set()
            await second_response.wait()
            return json_response(429, {'error': {'code': 'RATE_LIMITED'}}, headers={'Retry-After': '7'})
        return json_response(200, {'answer': ANSWER, 'item_state': 'evaluated'})
    async def sleep(delay):
        if delay == 2:
            first_sleep.set()
            await wake_first.wait()
        else:
            await wake_rest.wait()
    client._send, client._sleep = send, sleep
    first = asyncio.create_task(client.submit_answer('a'))
    second = asyncio.create_task(client.submit_answer('b'))
    await first_sleep.wait()
    second_response.set()
    await asyncio.sleep(0)
    now[0] = 2
    wake_first.set()
    await asyncio.sleep(0)
    assert len(calls) == 2
    now[0] = 7
    wake_rest.set()
    await asyncio.gather(first, second)
    assert all(t >= 7 for _, t in calls[2:])
