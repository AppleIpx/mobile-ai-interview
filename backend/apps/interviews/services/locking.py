"""Блокировка пользователя, интервью и ответов в едином порядке."""

from __future__ import annotations

from rest_framework import status

from apps.accounts.models import User
from apps.common.errors import (
    UNAUTHENTICATED,
    APIError,
    not_found,
)
from apps.interviews.models import (
    Answer,
    Interview,
    InterviewItem,
)


def lock_user(user_id) -> User:
    """Блокирует пользователя и проверяет, что удаление ещё не началось."""
    user = User.objects.select_for_update().filter(pk=user_id).first()
    if user is None or not user.is_active:
        raise APIError(
            status.HTTP_401_UNAUTHORIZED,
            UNAUTHENTICATED,
            "Учётная запись недоступна",
        )
    return user


def lock_interview(user_id, interview_id) -> Interview:
    lock_user(user_id)
    interview = (
        Interview.objects.select_for_update()
        .filter(pk=interview_id, owner_id=user_id)
        .first()
    )
    if interview is None:
        raise not_found("Интервью не найдено")
    return interview


def lock_item(user_id, item_id) -> tuple[Interview, InterviewItem]:
    lock_user(user_id)
    base = (
        InterviewItem.objects.filter(pk=item_id, interview__owner_id=user_id)
        .values("interview_id")
        .first()
    )
    if base is None:
        raise not_found("Вопрос не найден")
    interview = (
        Interview.objects.select_for_update()
        .filter(pk=base["interview_id"], owner_id=user_id)
        .first()
    )
    if interview is None:
        raise not_found("Вопрос не найден")
    item = (
        InterviewItem.objects.select_for_update()
        .filter(pk=item_id, interview=interview)
        .first()
    )
    if item is None:
        raise not_found("Вопрос не найден")
    return interview, item


def lock_answer(user_id, answer_id) -> tuple[Interview, InterviewItem, Answer]:
    lock_user(user_id)
    base = (
        Answer.objects.filter(pk=answer_id, item__interview__owner_id=user_id)
        .values("item_id")
        .first()
    )
    if base is None:
        raise not_found("Ответ не найден")
    item_base = (
        InterviewItem.objects.filter(pk=base["item_id"]).values("interview_id").first()
    )
    if item_base is None:
        raise not_found("Ответ не найден")
    interview = (
        Interview.objects.select_for_update()
        .filter(pk=item_base["interview_id"], owner_id=user_id)
        .first()
    )
    if interview is None:
        raise not_found("Ответ не найден")
    item = (
        InterviewItem.objects.select_for_update()
        .filter(pk=base["item_id"], interview=interview)
        .first()
    )
    if item is None:
        raise not_found("Ответ не найден")
    answer = Answer.objects.select_for_update().filter(pk=answer_id, item=item).first()
    if answer is None:
        raise not_found("Ответ не найден")
    return interview, item, answer
