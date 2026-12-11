"""Детерминированный fake LLM-провайдер для тестов P5 (без сети)."""

from __future__ import annotations

import json
from typing import Any

from apps.evaluation.llm.errors import LLMError
from apps.evaluation.llm.gigachat import GenerationResult

CURRENT = None


class FakeProvider:
    """Очередь ответов/исключений; записывает промпты и OAuth-резервирования."""

    def __init__(
        self,
        responses: list[Any] | None = None,
        *,
        oauth_reservations: int = 0,
        pre_generation_exception: BaseException | None = None,
        before_generation_attempt=None,
        model: str = "GigaChat-Fake",
        before_generate=None,
    ) -> None:
        self.responses = list(responses or [])
        self.oauth_reservations = oauth_reservations
        self.pre_generation_exception = pre_generation_exception
        self.before_generation_attempt = before_generation_attempt
        self.model = model
        self.before_generate = before_generate
        self.calls: list[dict[str, Any]] = []
        self.oauth_calls = 0
        self.generation_http_calls = 0
        self.closed = False

    def generate(
        self,
        messages,
        *,
        schema,
        on_oauth_attempt,
        on_generation_attempt=None,
        **kwargs,
    ):
        self.calls.append({"messages": messages, "schema": schema})
        for _ in range(self.oauth_reservations):
            on_oauth_attempt()
            self.oauth_calls += 1
        if self.pre_generation_exception is not None:
            raise self.pre_generation_exception
        if self.before_generation_attempt is not None:
            self.before_generation_attempt()
        if on_generation_attempt is not None:
            on_generation_attempt()
        self.generation_http_calls += 1
        if self.before_generate is not None:
            self.before_generate()
        if not self.responses:
            raise AssertionError("FakeProvider: нет заготовленного ответа")
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        if callable(item):
            item = item()
        if isinstance(item, dict):
            return GenerationResult(
                content=json.dumps(item, ensure_ascii=False),
                finish_reason="stop",
                model=self.model,
            )
        return GenerationResult(
            content=str(item), finish_reason="stop", model=self.model
        )

    def close(self) -> None:
        self.closed = True


def factory():
    if CURRENT is None:
        raise LLMError("FakeProvider не настроен")
    return CURRENT
