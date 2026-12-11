from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable

import pytest

MOBILE_ROOT = Path(__file__).resolve().parents[1]
if str(MOBILE_ROOT) not in sys.path:
    sys.path.insert(0, str(MOBILE_ROOT))

from aiinterview.api import HttpRequest, HttpResponse  # noqa: E402
from aiinterview.models import Tokens  # noqa: E402
from aiinterview.tokens import InMemoryTokenStore  # noqa: E402


def json_response(
    status: int,
    payload: Any = None,
    *,
    headers: dict[str, str] | None = None,
) -> HttpResponse:
    content = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode()
    return HttpResponse(
        status_code=status,
        headers={key.lower(): value for key, value in (headers or {}).items()},
        content=content,
    )


class FakeTransport:
    """Скриптованный транспорт: ответы по порядку, без сети."""

    def __init__(self, responses: list[Any] | Callable[[HttpRequest], Any]) -> None:
        self.responses = responses
        self.requests: list[HttpRequest] = []

    def send(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        if callable(self.responses):
            result = self.responses(request)
        else:
            if not self.responses:
                raise AssertionError("FakeTransport: no responses left")
            result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        if callable(result):
            result = result(request)
        if isinstance(result, Exception):
            raise result
        return result


class FakeSleep:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)


@pytest.fixture
def tokens() -> Tokens:
    return Tokens(access="access-old", refresh="refresh-old", expires_in=900)


@pytest.fixture
def token_store(tokens: Tokens) -> InMemoryTokenStore:
    return InMemoryTokenStore(tokens)
