"""Чтение интервью и ответов с проверкой владельца."""

from datetime import datetime
from uuid import UUID

from django.db.models import Q, QuerySet

from apps.accounts.models import User
from apps.common.errors import not_found
from apps.common.pagination import encode_cursor
from apps.interviews.models import Answer, Interview, InterviewState


def _interview_queryset() -> QuerySet[Interview]:
    return Interview.objects.select_related("specialization").prefetch_related(
        "topics", "items__answers", "items__evaluation"
    )


def load_interview(interview_id: UUID) -> Interview:
    """Загружает результат только что выполненной операции."""
    return _interview_queryset().get(pk=interview_id)


def get_interview(user: User, interview_id: UUID) -> Interview:
    interview = _interview_queryset().filter(owner=user, pk=interview_id).first()
    if interview is None:
        raise not_found("Интервью не найдено")
    return interview


def get_active_interview(user: User) -> Interview:
    interview = (
        _interview_queryset().filter(owner=user, state=InterviewState.ACTIVE).first()
    )
    if interview is None:
        raise not_found("Активное интервью не найдено")
    return interview


def list_interviews(
    user: User, *, limit: int, cursor: tuple[datetime, UUID] | None
) -> tuple[list[Interview], str | None]:
    queryset = _interview_queryset().filter(owner=user)
    if cursor is not None:
        created_at, object_id = cursor
        queryset = queryset.filter(
            Q(created_at__lt=created_at) | Q(created_at=created_at, pk__lt=object_id)
        )
    rows = list(queryset.order_by("-created_at", "-id")[: limit + 1])
    page = rows[:limit]
    next_cursor = (
        encode_cursor(page[-1].created_at, page[-1].pk)
        if len(rows) > limit and page
        else None
    )
    return page, next_cursor


def get_answer(user: User, answer_id: UUID) -> Answer:
    answer = Answer.objects.filter(pk=answer_id, item__interview__owner=user).first()
    if answer is None:
        raise not_found("Ответ не найден")
    return answer
