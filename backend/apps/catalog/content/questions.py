"""Проверка формулировок, источников и критериев вопросов."""

from __future__ import annotations

import difflib
import re
from collections import Counter
from typing import Any
from urllib.parse import urlparse

from .loading import _text
from .schema import (
    ACCESSED_RE,
    CRITERIA_WEIGHTS,
    LEVELS,
    QUESTION_ID_RE,
    CatalogContent,
    QuestionData,
)


def normalize_statement(text: str) -> str:
    text = text.lower().replace("ё", "е")
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _validate_rubric(question: QuestionData) -> list[str]:
    qid = question.question_id or "<без id>"
    errors: list[str] = []
    rubric = question.rubric
    if not isinstance(rubric, dict):
        return [f"{qid}: rubric должен быть объектом"]
    if rubric.get("max_score") != 100:
        errors.append(f"{qid}: rubric.max_score должен быть 100")
    criteria = rubric.get("criteria")
    if not isinstance(criteria, list) or len(criteria) != 4:
        errors.append(f"{qid}: в rubric должно быть ровно 4 критерия")
        return errors

    seen: dict[str, dict[str, Any]] = {}
    for criterion in criteria:
        if not isinstance(criterion, dict):
            errors.append(f"{qid}: критерий должен быть объектом")
            continue
        criterion_id = criterion.get("id")
        if criterion_id in seen:
            errors.append(f"{qid}: дубль критерия {criterion_id}")
        if not isinstance(criterion_id, str) or not criterion_id:
            errors.append(f"{qid}: у критерия нет id")
            continue
        seen[criterion_id] = criterion
        if not _text(criterion.get("title")).strip():
            errors.append(f"{qid}: у критерия {criterion_id} пустой title")
        weight = criterion.get("weight")
        expected_weight = CRITERIA_WEIGHTS.get(criterion_id)
        if isinstance(weight, bool) or weight != expected_weight:
            errors.append(
                f"{qid}: вес {criterion_id}={weight!r}, ожидалось {expected_weight}"
            )
        levels = criterion.get("levels")
        if not isinstance(levels, dict):
            errors.append(f"{qid}: критерий {criterion_id} без levels")
            continue
        descriptors: list[str] = []
        scores: dict[str, int] = {}
        for level in ("0", "1", "2"):
            entry = levels.get(level)
            if not isinstance(entry, dict):
                errors.append(
                    f"{qid}: критерий {criterion_id} должен содержать уровень {level}"
                )
                continue
            score = entry.get("score")
            if isinstance(score, bool) or not isinstance(score, int):
                errors.append(
                    f"{qid}: критерий {criterion_id}, уровень {level}: score должен быть int"
                )
            else:
                scores[level] = score
            descriptor = _text(entry.get("descriptor")).strip()
            if not descriptor:
                errors.append(
                    f"{qid}: критерий {criterion_id}, уровень {level}: пустой descriptor"
                )
            descriptors.append(descriptor)
        if len(descriptors) == 3 and len(set(descriptors)) != 3:
            errors.append(
                f"{qid}: критерий {criterion_id}: descriptors 0/1/2 не различаются"
            )
        if "0" in scores and scores["0"] != 0:
            errors.append(
                f"{qid}: критерий {criterion_id}: score уровня 0 должен быть 0"
            )
        if "2" in scores and expected_weight is not None:
            if scores["2"] != expected_weight:
                errors.append(
                    f"{qid}: критерий {criterion_id}: score уровня 2 должен равняться весу"
                )
        if "1" in scores and "2" in scores and scores["1"] > scores["2"]:
            errors.append(
                f"{qid}: критерий {criterion_id}: score уровня 1 больше уровня 2"
            )

    if set(seen) != set(CRITERIA_WEIGHTS):
        errors.append(
            f"{qid}: id критериев {sorted(seen)}, ожидалось {sorted(CRITERIA_WEIGHTS)}"
        )
    else:
        total = 0
        for criterion_id in CRITERIA_WEIGHTS:
            levels = seen[criterion_id].get("levels") or {}
            entry = levels.get("2") if isinstance(levels, dict) else None
            score = entry.get("score") if isinstance(entry, dict) else None
            if isinstance(score, int) and not isinstance(score, bool):
                total += score
        if total != 100:
            errors.append(f"{qid}: сумма score уровня 2 = {total}, ожидалось 100")
    return errors


def _validate_question(
    question: QuestionData,
    spec_slugs: set[str],
    topic_names: dict[tuple[str, str], str],
    links: set[tuple[str, str, str]],
) -> list[str]:
    qid = question.question_id or "<без id>"
    errors: list[str] = []
    if not question.question_id:
        errors.append(f"{qid}: отсутствует question_id")
    else:
        match = QUESTION_ID_RE.fullmatch(question.question_id)
        if not match:
            errors.append(f"{qid}: question_id не соответствует шаблону")
        else:
            expected_prefix = (
                f"q-{question.specialization_slug}-{question.technology_slug}-"
                f"{question.topic_slug}-{question.level}-"
            )
            if not question.question_id.startswith(expected_prefix):
                errors.append(f"{qid}: question_id не совпадает с полями вопроса")
            if match.group("num") not in {"01", "02", "03"}:
                errors.append(f"{qid}: номер вопроса должен быть 01..03")

    if question.specialization_slug not in spec_slugs:
        errors.append(
            f"{qid}: неизвестная специализация {question.specialization_slug!r}"
        )
    if question.level not in LEVELS:
        errors.append(f"{qid}: неизвестный уровень {question.level!r}")
    topic_key = (question.technology_slug, question.topic_slug)
    if topic_key not in topic_names:
        errors.append(
            f"{qid}: неизвестная тема {question.technology_slug}/{question.topic_slug}"
        )
    if question.link not in links:
        errors.append(
            f"{qid}: тема {topic_key} не привязана к {question.specialization_slug}"
        )

    if (
        isinstance(question.version, bool)
        or not isinstance(question.version, int)
        or question.version < 1
    ):
        errors.append(f"{qid}: version должен быть целым >= 1")

    if not 20 <= len(question.statement) <= 600:
        errors.append(
            f"{qid}: statement длиной {len(question.statement)}, ожидалось 20..600"
        )
    if len(question.reference_answer) < 40:
        errors.append(f"{qid}: reference_answer слишком короткий")
    if not question.accepted_alternatives:
        errors.append(f"{qid}: нужна минимум одна accepted_alternative")
    else:
        for index, alternative in enumerate(question.accepted_alternatives, 1):
            if not isinstance(alternative, str) or not alternative.strip():
                errors.append(f"{qid}: альтернатива #{index} пустая")
    if not question.reviewer_evidence.strip():
        errors.append(f"{qid}: reviewer_evidence пуст")

    if not question.sources:
        errors.append(f"{qid}: нужен минимум один источник")
    for index, source in enumerate(question.sources, 1):
        if not source.title.strip():
            errors.append(f"{qid}: источник #{index} без title")
        parsed = urlparse(source.url)
        if parsed.scheme != "https" or not parsed.netloc:
            errors.append(f"{qid}: источник #{index} должен быть https URL")
        if not ACCESSED_RE.fullmatch(source.accessed):
            errors.append(f"{qid}: источник #{index}: accessed должен быть YYYY-MM-DD")

    if question.verification_status not in ("verified", "unverified"):
        errors.append(f"{qid}: verification.status={question.verification_status!r}")
    if not question.verification_method.strip():
        errors.append(f"{qid}: verification.method пуст")
    if (
        question.verification_status == "unverified"
        and not question.verification_note.strip()
    ):
        errors.append(f"{qid}: для unverified нужен verification.note")
    if (
        question.verification_status == "verified"
        and not question.reviewer_evidence.strip()
    ):
        errors.append(f"{qid}: verified-вопрос без reviewer_evidence")

    errors.extend(_validate_rubric(question))
    return errors


def _validate_duplicates(content: CatalogContent) -> list[str]:
    errors: list[str] = []
    ids = Counter(question.question_id for question in content.questions)
    for question_id, count in sorted(ids.items()):
        if count > 1:
            errors.append(f"Дубль question_id: {question_id} ({count})")

    statements = [
        (question.question_id, normalize_statement(question.statement))
        for question in content.questions
        if question.statement
    ]
    for index, (left_id, left) in enumerate(statements):
        for right_id, right in statements[index + 1 :]:
            matcher = difflib.SequenceMatcher(None, left, right)
            # quick_ratio дешевле полного ratio и отсекает заведомо разные
            # формулировки; полное сравнение нужно только у близких пар.
            if matcher.quick_ratio() < 0.9:
                continue
            ratio = matcher.ratio()
            if ratio >= 0.9:
                errors.append(
                    f"Похожие формулировки ({ratio:.2f}): {left_id} и {right_id}"
                )
    return errors
