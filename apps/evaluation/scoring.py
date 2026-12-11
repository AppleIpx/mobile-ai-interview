"""Детерминированная серверная рубрика и строгая валидация ответа модели.

Модель возвращает только уровни 0–2 по четырём критериям и текстовую
обратную связь. Веса, points и итоговый score вычисляет backend; эталон и
альтернативы берутся из сохранённого snapshot, а не из ответа модели.
"""

from __future__ import annotations

from typing import Any

WEIGHTS: dict[str, int] = {
    "correctness": 40,
    "completeness": 30,
    "principles": 20,
    "terminology": 10,
}
MAX_SCORE = 100
LEVELS = {0, 1, 2}
MAX_FEEDBACK_ITEMS = 10
EVIDENCE_MAX_LENGTH = 1000
STRENGTH_MAX_LENGTH = 500
RECOMMENDATION_MAX_LENGTH = 500
MISTAKE_ISSUE_MAX_LENGTH = 500
MISTAKE_EXPLANATION_MAX_LENGTH = 1500

ALLOWED_CRITERION_FIELDS = {"id", "level", "evidence"}
ALLOWED_PAYLOAD_FIELDS = {"criteria", "errors", "strengths", "recommendations"}
ALLOWED_MISTAKE_FIELDS = {"issue", "explanation"}


class EvaluationValidationError(ValueError):
    """Нарушение контрактной формы оценки; клиенту не раскрывается."""


def compute_points(weight: int, level: int) -> int:
    return weight * level // 2


def _require_string(value: Any, field: str, max_length: int | None = None) -> str:
    if not isinstance(value, str):
        raise EvaluationValidationError(f"{field} должен быть строкой")
    if max_length is not None and len(value) > max_length:
        raise EvaluationValidationError(
            f"{field} длиннее {max_length} символов"
        )
    return value


def _require_list(value: Any, field: str, max_items: int | None = None) -> list:
    if not isinstance(value, list):
        raise EvaluationValidationError(f"{field} должен быть списком")
    if max_items is not None and len(value) > max_items:
        raise EvaluationValidationError(
            f"{field} содержит больше {max_items} элементов"
        )
    return value


def validate_criteria(criteria: Any) -> list[dict[str, Any]]:
    """Проверяет ровно четыре разных критерия и возвращает нормализованный вид."""
    if not isinstance(criteria, list) or len(criteria) != 4:
        raise EvaluationValidationError("Ожидается ровно четыре критерия")
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in criteria:
        if not isinstance(raw, dict):
            raise EvaluationValidationError("Критерий должен быть объектом")
        extra = set(raw) - ALLOWED_CRITERION_FIELDS
        if extra:
            raise EvaluationValidationError(
                f"Лишние поля критерия: {sorted(extra)}"
            )
        if "id" not in raw or "level" not in raw:
            raise EvaluationValidationError("У критерия нет id или level")
        criterion_id = raw.get("id")
        if not isinstance(criterion_id, str) or criterion_id not in WEIGHTS:
            raise EvaluationValidationError(f"Неизвестный критерий: {criterion_id!r}")
        if criterion_id in seen:
            raise EvaluationValidationError(f"Дублирующийся критерий: {criterion_id}")
        seen.add(criterion_id)
        level = raw.get("level")
        if isinstance(level, bool) or not isinstance(level, int) or level not in LEVELS:
            raise EvaluationValidationError(
                f"level критерия {criterion_id} должен быть 0, 1 или 2"
            )
        if "evidence" not in raw:
            raise EvaluationValidationError(
                f"У критерия {criterion_id} отсутствует evidence"
            )
        evidence = _require_string(
            raw.get("evidence"), "evidence", EVIDENCE_MAX_LENGTH
        )
        normalized.append(
            {
                "id": criterion_id,
                "level": level,
                "points": compute_points(WEIGHTS[criterion_id], level),
                "evidence": evidence,
            }
        )
    if seen != set(WEIGHTS):
        raise EvaluationValidationError("Набор критериев не совпадает с рубрикой")
    normalized.sort(key=lambda item: list(WEIGHTS).index(item["id"]))
    return normalized


def compute_score(criteria: list[dict[str, Any]]) -> int:
    score = sum(item["points"] for item in criteria)
    if not 0 <= score <= MAX_SCORE:
        raise EvaluationValidationError("Итоговый балл вне диапазона 0–100")
    return score


def validate_mistakes(errors: Any) -> list[dict[str, str]]:
    items = _require_list(errors, "errors", MAX_FEEDBACK_ITEMS)
    normalized: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            raise EvaluationValidationError("Элемент errors должен быть объектом")
        extra = set(item) - ALLOWED_MISTAKE_FIELDS
        if extra:
            raise EvaluationValidationError(
                f"Лишние поля ошибки: {sorted(extra)}"
            )
        if "issue" not in item or "explanation" not in item:
            raise EvaluationValidationError(
                "У ошибки должны быть issue и explanation"
            )
        normalized.append(
            {
                "issue": _require_string(
                    item["issue"], "errors.issue", MISTAKE_ISSUE_MAX_LENGTH
                ),
                "explanation": _require_string(
                    item["explanation"],
                    "errors.explanation",
                    MISTAKE_EXPLANATION_MAX_LENGTH,
                ),
            }
        )
    return normalized


def validate_string_list(value: Any, field: str, max_length: int) -> list[str]:
    items = _require_list(value, field, MAX_FEEDBACK_ITEMS)
    return [
        _require_string(item, f"{field}[]", max_length) for item in items
    ]


def validate_payload(payload: Any) -> dict[str, Any]:
    """Нормализует ответ модели и вычисляет баллы.

    Возвращает только проверенные критерии и обратную связь. Эталон,
    альтернативы, веса и score не принимаются от модели; score считается здесь.
    """
    if not isinstance(payload, dict):
        raise EvaluationValidationError("Ожидается объект оценки")
    extra = set(payload) - ALLOWED_PAYLOAD_FIELDS
    if extra:
        raise EvaluationValidationError(f"Лишние поля оценки: {sorted(extra)}")
    if "criteria" not in payload:
        raise EvaluationValidationError("Отсутствует criteria")
    criteria = validate_criteria(payload["criteria"])
    errors = validate_mistakes(payload.get("errors", []))
    strengths = validate_string_list(
        payload.get("strengths", []), "strengths", STRENGTH_MAX_LENGTH
    )
    recommendations = validate_string_list(
        payload.get("recommendations", []),
        "recommendations",
        RECOMMENDATION_MAX_LENGTH,
    )
    return {
        "criteria": criteria,
        "score": compute_score(criteria),
        "errors": errors,
        "strengths": strengths,
        "recommendations": recommendations,
    }
