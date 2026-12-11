"""Детерминированный controlled-провайдер для runtime-проверок.

Никаких сетевых вызовов. Поведение задаётся ``CONTROLLED_LLM_BEHAVIOR``:
``ok`` (decision+evaluation), ``clarify`` (decision просит уточнение),
``schema`` (невалидный JSON), ``transient`` (временная ошибка),
``auth`` (отказ авторизации).
"""

from __future__ import annotations

import json
import os
from typing import Any

from apps.evaluation.llm.errors import LLMAuthError, LLMTransientError
from apps.evaluation.llm.gigachat import GenerationResult

# Process-wide, как CACHE в GigaChatTokenManager: один OAuth на процесс worker.
_OAUTH_DONE = False


def _evaluation() -> dict[str, Any]:
    return {
        "criteria": [
            {"id": "correctness", "level": 2, "evidence": "Ответ верен."},
            {"id": "completeness", "level": 2, "evidence": "Ответ полный."},
            {"id": "principles", "level": 1, "evidence": "Принципы объяснены частично."},
            {"id": "terminology", "level": 2, "evidence": "Термины корректны."},
        ],
        "errors": [],
        "strengths": ["Корректный ответ"],
        "recommendations": ["Раскрыть принципы подробнее"],
    }


def _decision(*, clarify: bool) -> dict[str, Any]:
    if clarify:
        return {
            "need_clarification": True,
            "criterion_id": "principles",
            "uncertainty": "Не раскрыто понимание принципов.",
            "question": "Как именно работает механизм, о котором вы говорите?",
        }
    return {
        "need_clarification": False,
        "criterion_id": None,
        "uncertainty": "",
        "question": None,
        "evaluation": _evaluation(),
    }


class ControlledProvider:
    model = "controlled-llm"

    def generate(
        self,
        messages,
        *,
        schema,
        on_oauth_attempt,
        on_generation_attempt=None,
        **kwargs,
    ):
        global _OAUTH_DONE
        behavior = os.environ.get("CONTROLLED_LLM_BEHAVIOR", "ok")
        # OAuth-токен кешируется процессом, как в GigaChatTokenManager.
        if not _OAUTH_DONE:
            on_oauth_attempt()
            _OAUTH_DONE = True
        if behavior == "auth":
            raise LLMAuthError("controlled auth failure")
        if on_generation_attempt is not None:
            on_generation_attempt()
        if behavior == "transient":
            raise LLMTransientError("controlled transient failure")
        if behavior == "schema":
            return GenerationResult(
                content="not-a-json-object",
                finish_reason="stop",
                model=self.model,
            )
        required = set(schema.get("required") or [])
        if "need_clarification" in required:
            payload = _decision(clarify=behavior == "clarify")
        else:
            payload = _evaluation()
        return GenerationResult(
            content=json.dumps(payload, ensure_ascii=False),
            finish_reason="stop",
            model=self.model,
        )

    def close(self) -> None:
        return None


def factory():
    return ControlledProvider()
