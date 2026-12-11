"""Единые правила выбора доступных вопросов каталога.

И ``GET /catalog``, и создание интервью используют этот модуль, поэтому
``available_count`` не может разойтись с фактически доступным набором.
"""

from __future__ import annotations

from django.db.models import Count, F, QuerySet

from apps.catalog.models import Question


def selectable_questions(
    *,
    level: str,
    specialization_id=None,
    topic_ids=None,
) -> QuerySet[Question]:
    """Вопросы с проверенной активной ревизией, принадлежащей этому вопросу."""
    queryset = Question.objects.filter(
        level=level,
        active_revision__isnull=False,
        active_revision__verified=True,
        active_revision__question_id=F("id"),
    )
    if specialization_id is not None:
        queryset = queryset.filter(specialization_id=specialization_id)
    if topic_ids is not None:
        queryset = queryset.filter(topic_id__in=list(topic_ids))
    return queryset


def availability_counts(level: str) -> dict[tuple[str, str], int]:
    """Количество доступных вопросов по паре (specialization, topic)."""
    rows = (
        selectable_questions(level=level)
        .values("specialization_id", "topic_id")
        .annotate(total=Count("id"))
    )
    return {
        (str(row["specialization_id"]), str(row["topic_id"])): row["total"]
        for row in rows
    }
