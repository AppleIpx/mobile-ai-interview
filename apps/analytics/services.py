"""Агрегация статистики владельца по завершённым оценкам интервью.

Статистика строится только по ``Interview.state`` ``completed``/``partial`` с
заполненным ``completed_at`` и только по ``Evaluation.status == "completed"``.
Одна строка выборки — одна оценка элемента интервью, поэтому уточняющий ответ
не считается отдельным результатом: ``Evaluation`` связана с ``InterviewItem``,
а не с ``Answer``.

Оценки выбираются одним ORM-запросом; источники исторических ревизий — ещё
одним batched-запросом на всё окно. Группировка и окна считаются в Python,
запроса на каждую тему, строку или технологию нет.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from apps.catalog.models import QuestionRevision
from apps.evaluation.models import Evaluation
from apps.interviews.models import InterviewState

WINDOW_SIZE = 20
MIN_ANSWERS_FOR_STATUS = 3
WEAK_PERCENTAGE_THRESHOLD = 60
MAX_RECOMMENDATIONS = 10

ELIGIBLE_INTERVIEW_STATES = (
    InterviewState.COMPLETED,
    InterviewState.PARTIAL,
)


def _average(scores: list[int]) -> float:
    """Средний балл, округлённый до двух знаков в диапазоне 0..100."""
    return round(sum(scores) / len(scores), 2)


def _latest_window(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Последние ``WINDOW_SIZE`` оценок по дате завершения и tie-breaker.

    Порядок от новых к старым: ``completed_at`` desc, ``interview_id`` desc,
    затем ``item.ordinal`` desc. Сортировка выполняется на месте.
    """
    rows.sort(
        key=lambda row: (
            row["item__interview__completed_at"],
            row["item__interview_id"],
            row["item__ordinal"],
        ),
        reverse=True,
    )
    return rows[:WINDOW_SIZE]


def _valid_sources(sources: Any) -> list[dict[str, str]]:
    """Only checked https sources; deduplicate by URL, title may be empty."""
    if not isinstance(sources, list):
        return []
    seen: set[str] = set()
    valid: list[dict[str, str]] = []
    for source in sources:
        if not isinstance(source, dict):
            continue
        url = source.get("url")
        try:
            parsed = urlsplit(url) if isinstance(url, str) else None
            if parsed is None or parsed.scheme != "https" or not parsed.hostname:
                continue
        except ValueError:
            continue
        if url in seen:
            continue
        seen.add(url)
        title = source.get("title")
        valid.append({"title": title if isinstance(title, str) else "", "url": url})
    return valid


def _revision_id(snapshot):
    try:
        return UUID(str(snapshot.get("revision_id")))
    except (ValueError, TypeError, AttributeError):
        return None


def _load_revision_sources(rows):
    needed = {_revision_id(row.get("item__snapshot") or {}) for row in rows
              if not _valid_sources((row.get("item__snapshot") or {}).get("sources"))}
    needed.discard(None)
    if not needed:
        return {}
    return {pk: (question_id, version, sources) for pk, question_id, version, sources
            in QuestionRevision.objects.filter(pk__in=needed, verified=True)
            .values_list("pk", "question_id", "revision", "sources")}


def _row_sources(row, revision_sources):
    snapshot = row.get("item__snapshot") or {}
    stored = _valid_sources(snapshot.get("sources"))
    if stored:
        return stored
    revision = revision_sources.get(_revision_id(snapshot))
    if revision is None:
        return []
    question_id, version, sources = revision
    if "question_id" in snapshot and str(snapshot["question_id"]) != str(question_id):
        return []
    if "revision" in snapshot and snapshot["revision"] != version:
        return []
    return _valid_sources(sources)


def _rubric_index(snapshot: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rubric = snapshot.get("rubric")
    if not isinstance(rubric, dict):
        return {}
    criteria = rubric.get("criteria")
    if not isinstance(criteria, list):
        return {}
    index: dict[str, dict[str, Any]] = {}
    for criterion in criteria:
        if isinstance(criterion, dict) and criterion.get("id"):
            index[criterion["id"]] = criterion
    return index


def _recommendation_text(
    criterion: dict[str, Any],
    rubric: dict[str, dict[str, Any]],
    sources: list[dict[str, str]],
) -> str:
    criterion_id = criterion.get("id")
    entry = rubric.get(criterion_id) if criterion_id else None
    title = ""
    if isinstance(entry, dict) and isinstance(entry.get("title"), str):
        title = entry["title"].strip()
    if not title:
        title = str(criterion_id or "")
    if not title:
        title = "критерий"

    descriptor = ""
    if isinstance(entry, dict):
        levels = entry.get("levels")
        if isinstance(levels, dict):
            target = levels.get("2")
            if isinstance(target, dict) and isinstance(target.get("descriptor"), str):
                descriptor = target["descriptor"].strip()

    if descriptor:
        text = f"{title}: {descriptor}"
    else:
        text = f"Повторите материал по критерию «{title}»."
    if sources:
        formatted = "; ".join(
            f"{source['title']} — {source['url']}"
            if source["title"]
            else source["url"]
            for source in sources
        )
        text = f"{text} Источники: {formatted}"
    return text


def _collect_recommendations(
    rows: list[dict[str, Any]],
    revision_sources: dict[str, list[dict[str, str]]],
) -> list[str]:
    """Рекомендации по слабым критериям окна от новых к старым, максимум 10.

    ``raw.recommendations`` модели не используется: текст строится из
    сохранённых оценок и проверенной рубрики snapshot, ссылки — только из
    проверенных источников этой ревизии.
    """
    seen: set[str] = set()
    collected: list[str] = []
    for row in rows:
        raw = row.get("raw") or {}
        criteria = raw.get("criteria")
        if not isinstance(criteria, list):
            continue
        snapshot = row.get("item__snapshot") or {}
        rubric = _rubric_index(snapshot)
        sources = _row_sources(row, revision_sources)
        for criterion in criteria:
            if not isinstance(criterion, dict):
                continue
            level = criterion.get("level")
            if (
                isinstance(level, bool)
                or not isinstance(level, int)
                or level >= 2
            ):
                continue
            recommendation = _recommendation_text(criterion, rubric, sources)
            if recommendation in seen:
                continue
            seen.add(recommendation)
            collected.append(recommendation)
            if len(collected) >= MAX_RECOMMENDATIONS:
                return collected
    return collected


def _topic_status(answers_count: int, percentage: float | None) -> str:
    if answers_count < MIN_ANSWERS_FOR_STATUS:
        return "insufficient_data"
    if percentage is not None and percentage < WEAK_PERCENTAGE_THRESHOLD:
        return "weak"
    return "ok"


def _load_rows(user) -> list[dict[str, Any]]:
    return list(
        Evaluation.objects.filter(
            status="completed",
            item__interview__owner=user,
            item__interview__state__in=ELIGIBLE_INTERVIEW_STATES,
            item__interview__completed_at__isnull=False,
        ).values(
            "score",
            "raw",
            "item__snapshot",
            "item__interview_id",
            "item__interview__completed_at",
            "item__interview__specialization_id",
            "item__ordinal",
            "item__topic_id",
            "item__topic__technology_id",
            "item__topic__slug",
            "item__topic__technology__slug",
        )
    )


def _build_series(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_interview: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_interview[row["item__interview_id"]].append(row)

    entries = []
    for interview_id, group in by_interview.items():
        first = group[0]
        entries.append(
            (
                first["item__interview__completed_at"],
                interview_id,
                {
                    "interview_id": str(interview_id),
                    "completed_at": first["item__interview__completed_at"],
                    "percentage": _average([item["score"] for item in group]),
                    "specialization_id": str(
                        first["item__interview__specialization_id"]
                    ),
                },
            )
        )
    entries.sort(key=lambda entry: (entry[0], entry[1]))
    return [entry[2] for entry in entries]


def _build_topics(
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_topic: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_topic[row["item__topic_id"]].append(row)

    windows = {topic_id: _latest_window(group) for topic_id, group in by_topic.items()}
    revision_sources = _load_revision_sources([row for window in windows.values() for row in window])
    entries = []
    for topic_id, window in windows.items():
        first = window[0]
        answers_count = len(window)
        percentage = _average([item["score"] for item in window])
        topic = {
            "topic_id": str(topic_id),
            "technology_id": str(first["item__topic__technology_id"]),
            "answers_count": answers_count,
            "percentage": percentage,
            "status": _topic_status(answers_count, percentage),
            "recommendations": _collect_recommendations(window, revision_sources),
        }
        entries.append(
            (
                first["item__topic__technology__slug"],
                first["item__topic__slug"],
                topic,
            )
        )
    entries.sort(key=lambda entry: (entry[0], entry[1]))
    return [entry[2] for entry in entries]


def _build_technologies(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_technology: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_technology[row["item__topic__technology_id"]].append(row)

    entries = []
    for technology_id, group in by_technology.items():
        window = _latest_window(group)
        first = window[0]
        entries.append(
            (
                first["item__topic__technology__slug"],
                {
                    "technology_id": str(technology_id),
                    "answers_count": len(window),
                    "percentage": _average([item["score"] for item in window]),
                },
            )
        )
    entries.sort(key=lambda entry: entry[0])
    return [entry[1] for entry in entries]


def build_statistics(user) -> dict[str, Any]:
    """Возвращает ответ ``GET /api/v1/statistics`` для владельца ``user``.

    Пустое состояние — ``completed_interviews=0`` и пустые списки. Порядок
    ``series`` хронологический, ``topics``/``technologies`` — по slug для
    детерминированного ответа.
    """
    rows = _load_rows(user)
    return {
        "completed_interviews": len({row["item__interview_id"] for row in rows}),
        "series": _build_series(rows),
        "topics": _build_topics(rows),
        "technologies": _build_technologies(rows),
    }
