"""Создание интервью, подбор вопросов и снимки формулировок."""

from __future__ import annotations

import random
from collections import defaultdict

from django.db import transaction

from apps.catalog.models import Question, Specialization, SpecializationTopic
from apps.catalog.selection import selectable_questions
from apps.common.errors import (
    ACTIVE_INTERVIEW,
    conflict,
    invalid,
)
from apps.interviews.models import (
    Interview,
    InterviewItem,
    InterviewState,
    InterviewTopic,
    Mode,
)

from .locking import lock_user


def _snapshot_sources(revision) -> list[dict[str, str]]:
    """Verified catalog sources copied into the immutable interview snapshot."""
    if not revision.verified:
        return []
    return [
        {
            "title": str(source.get("title") or ""),
            "url": str(source.get("url") or ""),
            "accessed": str(source.get("accessed") or ""),
        }
        for source in (revision.sources or [])
        if isinstance(source, dict)
    ]


def build_snapshot(question: Question, specialization: Specialization) -> dict:
    revision = question.active_revision
    if revision is None or revision.question_id != question.pk:
        raise ValueError("Активная ревизия не принадлежит вопросу")
    return {
        "question_id": str(question.pk),
        "revision_id": str(revision.pk),
        "revision": revision.revision,
        "text": revision.text,
        "reference_answer": revision.reference_answer,
        "accepted_alternatives": revision.accepted_alternatives,
        "rubric": revision.rubric,
        "sources": _snapshot_sources(revision),
        "max_score": revision.max_score,
        "topic_id": str(question.topic_id),
        "technology_id": str(question.topic.technology_id),
        "specialization_id": str(specialization.pk),
        "level": question.level,
    }


def select_questions(questions: list[Question], question_count: int) -> list[Question]:
    """Равномерно распределяет выбор между темами, случайно внутри темы."""
    by_topic: dict[str, list[Question]] = defaultdict(list)
    for question in questions:
        by_topic[str(question.topic_id)].append(question)

    topic_order = sorted(
        by_topic,
        key=lambda topic_id: (
            by_topic[topic_id][0].topic.technology.slug,
            by_topic[topic_id][0].topic.slug,
        ),
    )
    rng = random.SystemRandom()
    for topic_id in topic_order:
        rng.shuffle(by_topic[topic_id])

    selected: list[Question] = []
    while len(selected) < question_count:
        progressed = False
        for topic_id in topic_order:
            if len(selected) >= question_count:
                break
            if by_topic[topic_id]:
                selected.append(by_topic[topic_id].pop())
                progressed = True
        if not progressed:
            break
    return selected


def create_interview(user, data: dict) -> Interview:
    topic_ids = [str(value) for value in data["topic_ids"]]
    with transaction.atomic():
        lock_user(user.pk)
        if Interview.objects.filter(owner=user, state=InterviewState.ACTIVE).exists():
            raise conflict(
                "У пользователя уже есть активное интервью", ACTIVE_INTERVIEW
            )

        specialization = Specialization.objects.filter(
            pk=data["specialization_id"]
        ).first()
        if specialization is None:
            raise invalid(
                "Специализация не найдена",
                {"fields": {"specialization_id": ["Не найдена"]}},
            )

        links = set(
            SpecializationTopic.objects.filter(
                specialization=specialization,
                topic_id__in=topic_ids,
            ).values_list("topic_id", flat=True)
        )
        if {str(value) for value in links} != set(topic_ids):
            raise invalid(
                "Темы не принадлежат выбранной специальности",
                {"fields": {"topic_ids": ["Недопустимая тема"]}},
            )
        if data["mode"] == Mode.TRAINING and len(topic_ids) != 1:
            raise invalid(
                "Тренировка выбирает ровно одну тему",
                {"fields": {"topic_ids": ["Нужна одна тема"]}},
            )

        questions = list(
            selectable_questions(
                level=data["level"],
                specialization_id=specialization.pk,
                topic_ids=topic_ids,
            )
            .select_related("active_revision", "topic", "topic__technology")
            .order_by("topic__technology__slug", "topic__slug", "id")
        )
        if len(questions) < data["question_count"]:
            raise conflict("Недостаточно проверенных вопросов для выбранных параметров")

        selected = select_questions(questions, data["question_count"])

        interview = Interview.objects.create(
            owner=user,
            specialization=specialization,
            level=data["level"],
            mode=data["mode"],
            question_count=data["question_count"],
        )
        InterviewTopic.objects.bulk_create(
            [
                InterviewTopic(interview=interview, topic_id=topic_id)
                for topic_id in topic_ids
            ]
        )
        InterviewItem.objects.bulk_create(
            [
                InterviewItem(
                    interview=interview,
                    ordinal=index,
                    topic_id=question.topic_id,
                    question=question,
                    snapshot=build_snapshot(question, specialization),
                )
                for index, question in enumerate(selected, start=1)
            ]
        )
        return interview
