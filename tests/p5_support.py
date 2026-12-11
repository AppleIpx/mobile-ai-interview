"""Помощники P5: snapshot-рубрика, payload'ы модели и доменные фикстуры."""

from __future__ import annotations

import uuid
from typing import Any

from apps.accounts.models import User
from apps.catalog.models import Specialization, Topic
from apps.evaluation.scoring import WEIGHTS
from apps.interviews.models import (
    Answer,
    AnswerKind,
    AnswerState,
    Interview,
    InterviewItem,
    ItemState,
    Job,
    JobStage,
    JobState,
)

ID_ORDER = ("correctness", "completeness", "principles", "terminology")


def p5_rubric() -> dict[str, Any]:
    titles = {
        "correctness": "Техническая правильность",
        "completeness": "Полнота",
        "principles": "Понимание принципов",
        "terminology": "Терминология",
    }
    criteria = []
    for criterion_id in ID_ORDER:
        weight = WEIGHTS[criterion_id]
        criteria.append(
            {
                "id": criterion_id,
                "title": titles[criterion_id],
                "weight": weight,
                "levels": {
                    "0": {"score": 0, "descriptor": f"{criterion_id}: неверно"},
                    "1": {
                        "score": weight // 2,
                        "descriptor": f"{criterion_id}: частично",
                    },
                    "2": {"score": weight, "descriptor": f"{criterion_id}: верно"},
                },
            }
        )
    return {"max_score": 100, "criteria": criteria}


def p5_snapshot(
    *,
    text: str = "Что такое индекс в базе данных?",
    reference: str = "Индекс ускоряет поиск за счёт дополнительной структуры.",
    alternatives: list[str] | None = None,
    rubric: dict | None = None,
) -> dict[str, Any]:
    return {
        "question_id": str(uuid.uuid4()),
        "revision_id": str(uuid.uuid4()),
        "revision": 1,
        "text": text,
        "reference_answer": reference,
        "accepted_alternatives": alternatives
        if alternatives is not None
        else ["Индекс — это структура для ускорения поиска."],
        "rubric": rubric if rubric is not None else p5_rubric(),
        "max_score": 100,
        "topic_id": str(uuid.uuid4()),
        "technology_id": str(uuid.uuid4()),
        "specialization_id": str(uuid.uuid4()),
        "level": "junior",
    }


def evaluation_payload(
    levels: tuple[int, int, int, int] = (2, 1, 0, 1),
    *,
    ids: tuple[str, str, str, str] = ID_ORDER,
    evidence: str = "evidence",
) -> dict[str, Any]:
    return {
        "criteria": [
            {"id": criterion_id, "level": level, "evidence": evidence}
            for criterion_id, level in zip(ids, levels)
        ],
        "errors": [{"issue": "issue", "explanation": "explanation"}],
        "strengths": ["strength"],
        "recommendations": ["recommendation"],
    }


def decision_payload(
    *,
    need: bool = False,
    criterion_id: Any = None,
    uncertainty: Any = "",
    question: Any = None,
    evaluation: dict | None = None,
) -> dict[str, Any]:
    return {
        "need_clarification": need,
        "criterion_id": criterion_id,
        "uncertainty": uncertainty,
        "question": question,
        "evaluation": evaluation,
    }


def create_user(prefix: str = "p5") -> User:
    from tests.support import PASSWORD

    return User.objects.create_user(
        email=f"{prefix}-{uuid.uuid4().hex[:10]}@example.com", password=PASSWORD
    )


def create_llm_item(
    *,
    user: User,
    specialization: Specialization,
    topic: Topic,
    mode: str = "interview",
    answer_kind: str = AnswerKind.MAIN,
    answer_state: str = AnswerState.SUBMITTED,
    item_state: str = ItemState.DECISION_PENDING,
    snapshot: dict | None = None,
    with_clarification: bool = False,
    clarifying: bool = False,
    question_count: int = 1,
):
    interview = Interview.objects.create(
        owner=user,
        specialization=specialization,
        level="junior",
        mode=mode,
        question_count=question_count,
    )
    item = InterviewItem.objects.create(
        interview=interview,
        ordinal=1,
        topic=topic,
        snapshot=snapshot or p5_snapshot(),
        state=item_state,
        clarification="Уточните, что именно вы имеете в виду?" if with_clarification else None,
    )
    main_state = answer_state
    if answer_kind == AnswerKind.CLARIFICATION:
        main_state = AnswerState.SUBMITTED
    main = Answer.objects.create(
        item=item,
        kind=AnswerKind.MAIN,
        input_type="text",
        state=main_state,
        transcript="Основной ответ кандидата.",
    )
    clarification = None
    if answer_kind == AnswerKind.CLARIFICATION or with_clarification:
        clarification = Answer.objects.create(
            item=item,
            kind=AnswerKind.CLARIFICATION,
            input_type="text",
            state=answer_state if answer_kind == AnswerKind.CLARIFICATION else AnswerState.CANCELLED,
            transcript="Уточняющий ответ кандидата." if clarifying else None,
        )
    return interview, item, main, clarification


def create_job(
    *,
    answer: Answer,
    stage: str,
    generation: int = 0,
    attempt: int = 1,
    state: str = JobState.PENDING,
    **kwargs,
) -> Job:
    return Job.objects.create(
        answer=answer,
        stage=stage,
        attempt=attempt,
        state=state,
        generation=generation,
        **kwargs,
    )
