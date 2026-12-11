"""Текущий вопрос и проверка согласия."""

from __future__ import annotations

from django.conf import settings
from rest_framework import status

from apps.accounts.models import Consent
from apps.common.errors import (
    CONSENT_REQUIRED,
    APIError,
    conflict,
)
from apps.interviews.models import (
    Interview,
    InterviewItem,
    InterviewState,
    ItemState,
)


def current_item(interview: Interview) -> InterviewItem | None:
    return (
        interview.items.exclude(state__in=[ItemState.EVALUATED, ItemState.SKIPPED])
        .order_by("ordinal")
        .first()
    )


def ensure_current(interview: Interview, item: InterviewItem) -> None:
    if interview.state != InterviewState.ACTIVE:
        raise conflict("Интервью уже закрыто")
    current = current_item(interview)
    if current is None or current.pk != item.pk:
        raise conflict("Действие доступно только для текущего вопроса")


def ensure_consent(user) -> None:
    if not Consent.objects.filter(user=user, version=settings.CONSENT_VERSION).exists():
        raise APIError(
            status.HTTP_403_FORBIDDEN,
            CONSENT_REQUIRED,
            "Требуется актуальное согласие",
            {"consent_version": settings.CONSENT_VERSION},
        )
