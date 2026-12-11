"""Строгая валидация decision/evaluation и snapshot-рубрики.

Модель возвращает только уровни и текстовую обратную связь; веса, points и
итоговый балл считает сервер. Все поля с неизвестными ключами отклоняются.
"""

from __future__ import annotations

import json
import re
from typing import Any

from apps.evaluation.llm.errors import LLMSchemaError
from apps.evaluation.scoring import (
    WEIGHTS,
    EvaluationValidationError,
    validate_payload,
)

DECISION_FIELDS = {
    "need_clarification",
    "criterion_id",
    "uncertainty",
    "question",
    "evaluation",
}
DECISION_REQUIRED = ("need_clarification", "criterion_id", "uncertainty", "question")

MAX_UNCERTAINTY_LENGTH = 500
MAX_QUESTION_LENGTH = 300

# Точка/восклицание/вопрос + пробел + заглавная буква означает новое
# предложение. Десятичные числа и сокращения без пробела (``т.е.``) не
# затрагиваются, потому что после знака нет пробела или следующая буква строчная.
_SENTENCE_BOUNDARY = re.compile(r"[.!?]\s+[A-ZА-ЯЁ]")


def extract_json_object(content: str) -> dict[str, Any]:
    """Извлечь JSON-объект из ответа модели, допуская ```-обёртку."""
    cleaned = content.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    try:
        payload = json.loads(cleaned)
    except (TypeError, ValueError) as exc:
        raise LLMSchemaError(
            "Ответ модели не является JSON", schema_errors=["invalid_json"]
        ) from exc
    if not isinstance(payload, dict):
        raise LLMSchemaError(
            "Корень ответа модели не объект", schema_errors=["root_not_object"]
        )
    return payload


def validate_snapshot_rubric(rubric: Any) -> None:
    """Проверить, что snapshot-рубрика содержит ровно 4 критерия 40/30/20/10."""
    if not isinstance(rubric, dict):
        raise LLMSchemaError("Рубрика snapshot отсутствует", schema_errors=["rubric"])
    criteria = rubric.get("criteria")
    if not isinstance(criteria, list) or len(criteria) != 4:
        raise LLMSchemaError(
            "Рубрика snapshot должна содержать четыре критерия",
            schema_errors=["rubric.criteria"],
        )
    seen: dict[str, int] = {}
    for item in criteria:
        if not isinstance(item, dict):
            raise LLMSchemaError("Критерий рубрики не объект", schema_errors=["rubric"])
        criterion_id = item.get("id")
        weight = item.get("weight")
        if not isinstance(criterion_id, str) or criterion_id not in WEIGHTS:
            raise LLMSchemaError(
                "Неизвестный критерий snapshot-рубрики",
                schema_errors=["rubric.criteria.id"],
            )
        if criterion_id in seen:
            raise LLMSchemaError(
                "Дублирующийся критерий snapshot-рубрики",
                schema_errors=["rubric.criteria.id"],
            )
        if isinstance(weight, bool) or not isinstance(weight, int):
            raise LLMSchemaError(
                "Вес критерия snapshot-рубрики не целый",
                schema_errors=["rubric.criteria.weight"],
            )
        seen[criterion_id] = weight
    if seen != WEIGHTS:
        raise LLMSchemaError(
            "Веса snapshot-рубрики не совпадают с 40/30/20/10",
            schema_errors=["rubric.criteria.weight"],
        )
    max_score = rubric.get("max_score", 100)
    if (
        isinstance(max_score, bool)
        or not isinstance(max_score, int)
        or max_score != 100
    ):
        raise LLMSchemaError(
            "max_score snapshot-рубрики должен быть 100",
            schema_errors=["rubric.max_score"],
        )


def _validate_evaluation(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    try:
        return validate_payload(value)
    except EvaluationValidationError as exc:
        raise LLMSchemaError(
            "Оценка в decision не прошла строгую валидацию",
            schema_errors=[str(exc)],
        ) from exc


def _validate_question(value: Any) -> str:
    if not isinstance(value, str):
        raise LLMSchemaError("question должен быть строкой", schema_errors=["question"])
    question = value.strip()
    if not question:
        raise LLMSchemaError("question пуст", schema_errors=["question"])
    if len(question) > MAX_QUESTION_LENGTH:
        raise LLMSchemaError(
            "question длиннее лимита", schema_errors=["question.length"]
        )
    if not question[:-1].strip():
        raise LLMSchemaError("question пуст", schema_errors=["question"])
    if "\n" in question or "\r" in question:
        raise LLMSchemaError(
            "question содержит перевод строки", schema_errors=["question.newline"]
        )
    if not question.endswith("?"):
        raise LLMSchemaError(
            "question должен заканчиваться на ?", schema_errors=["question.sentence"]
        )
    if question.count("?") != 1:
        raise LLMSchemaError(
            "question должен содержать ровно один ?",
            schema_errors=["question.sentence"],
        )
    if _SENTENCE_BOUNDARY.search(question[:-1]):
        raise LLMSchemaError(
            "question должен быть одним предложением",
            schema_errors=["question.sentence"],
        )
    return question


def validate_decision_payload(payload: Any) -> dict[str, Any]:
    """Валидировать decision; вернуть нормализованный вид без лишних полей."""
    if not isinstance(payload, dict):
        raise LLMSchemaError(
            "Decision должен быть объектом", schema_errors=["decision"]
        )
    extra = set(payload) - DECISION_FIELDS
    if extra:
        raise LLMSchemaError(
            "Лишние поля decision", schema_errors=[f"extra:{sorted(extra)}"]
        )
    missing = [name for name in DECISION_REQUIRED if name not in payload]
    if missing:
        raise LLMSchemaError(
            "Отсутствуют обязательные поля decision",
            schema_errors=[f"missing:{missing}"],
        )
    need = payload["need_clarification"]
    if not isinstance(need, bool):
        raise LLMSchemaError(
            "need_clarification должен быть bool", schema_errors=["need_clarification"]
        )

    evaluation = _validate_evaluation(payload.get("evaluation"))
    if need:
        criterion_id = payload.get("criterion_id")
        if not isinstance(criterion_id, str) or criterion_id not in WEIGHTS:
            raise LLMSchemaError(
                "criterion_id вне рубрики", schema_errors=["criterion_id"]
            )
        uncertainty = payload.get("uncertainty")
        if not isinstance(uncertainty, str) or not uncertainty.strip():
            raise LLMSchemaError("uncertainty пуст", schema_errors=["uncertainty"])
        if len(uncertainty.strip()) > MAX_UNCERTAINTY_LENGTH:
            raise LLMSchemaError(
                "uncertainty длиннее лимита", schema_errors=["uncertainty.length"]
            )
        question = _validate_question(payload.get("question"))
        return {
            "need_clarification": True,
            "criterion_id": criterion_id,
            "uncertainty": uncertainty.strip(),
            "question": question,
            "evaluation": evaluation,
        }

    criterion_id = payload.get("criterion_id")
    question = payload.get("question")
    uncertainty = payload.get("uncertainty")
    if criterion_id not in (None, ""):
        raise LLMSchemaError(
            "При need_clarification=false criterion_id должен быть null",
            schema_errors=["criterion_id"],
        )
    if question not in (None, ""):
        raise LLMSchemaError(
            "При need_clarification=false question должен быть null",
            schema_errors=["question"],
        )
    if uncertainty is not None:
        if not isinstance(uncertainty, str):
            raise LLMSchemaError(
                "uncertainty должен быть строкой", schema_errors=["uncertainty"]
            )
        if len(uncertainty.strip()) > MAX_UNCERTAINTY_LENGTH:
            raise LLMSchemaError(
                "uncertainty длиннее лимита", schema_errors=["uncertainty.length"]
            )
    return {
        "need_clarification": False,
        "criterion_id": None,
        "uncertainty": (uncertainty or "").strip() or None,
        "question": None,
        "evaluation": evaluation,
    }


def validate_evaluation_payload(payload: Any) -> dict[str, Any]:
    """Строгая валидация финальной оценки через общий scoring-модуль."""
    try:
        return validate_payload(payload)
    except EvaluationValidationError as exc:
        raise LLMSchemaError(
            "Оценка не прошла строгую валидацию", schema_errors=[str(exc)]
        ) from exc


def evaluation_response_schema() -> dict[str, Any]:
    """Плоская JSON Schema оценки без $ref/$defs."""
    return {
        "type": "object",
        "properties": {
            "criteria": {
                "type": "array",
                "minItems": 4,
                "maxItems": 4,
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {
                            "type": "string",
                            "enum": list(WEIGHTS),
                        },
                        "level": {"type": "integer"},
                        "evidence": {"type": "string"},
                    },
                    "required": ["id", "level", "evidence"],
                    "additionalProperties": False,
                },
            },
            "errors": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "issue": {"type": "string"},
                        "explanation": {"type": "string"},
                    },
                    "required": ["issue", "explanation"],
                    "additionalProperties": False,
                },
            },
            "strengths": {"type": "array", "items": {"type": "string"}},
            "recommendations": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["criteria", "errors", "strengths", "recommendations"],
        "additionalProperties": False,
    }


def decision_response_schema() -> dict[str, Any]:
    """Плоская JSON Schema decision; evaluation необязателен."""
    evaluation = evaluation_response_schema()
    return {
        "type": "object",
        "properties": {
            "need_clarification": {"type": "boolean"},
            "criterion_id": {"type": "string"},
            "uncertainty": {"type": "string"},
            "question": {"type": "string"},
            "evaluation": evaluation,
        },
        "required": list(DECISION_REQUIRED),
        "additionalProperties": False,
    }
