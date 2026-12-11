"""Интервью, ответы и оценка."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .account import ErrorInfo
from .parsing import _dict, _list, parse_datetime


@dataclass(frozen=True)
class Criterion:
    id: str
    level: int
    points: int
    evidence: str = ""

    @classmethod
    def from_dict(cls, payload: Any) -> "Criterion":
        data = _dict(payload)
        return cls(
            id=str(data.get("id") or ""),
            level=int(data.get("level") or 0),
            points=int(data.get("points") or 0),
            evidence=str(data.get("evidence") or ""),
        )


@dataclass(frozen=True)
class Mistake:
    issue: str
    explanation: str

    @classmethod
    def from_dict(cls, payload: Any) -> "Mistake":
        data = _dict(payload)
        return cls(
            issue=str(data.get("issue") or ""),
            explanation=str(data.get("explanation") or ""),
        )


@dataclass(frozen=True)
class Evaluation:
    score: int
    max_score: int = 100
    criteria: tuple[Criterion, ...] = ()
    errors: tuple[Mistake, ...] = ()
    strengths: tuple[str, ...] = ()
    recommendations: tuple[str, ...] = ()
    reference_answer: str = ""
    alternative_answers: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, payload: Any) -> "Evaluation | None":
        if not isinstance(payload, dict):
            return None
        return cls(
            score=int(payload.get("score") or 0),
            max_score=int(payload.get("max_score") or 100),
            criteria=tuple(
                Criterion.from_dict(item) for item in _list(payload.get("criteria"))
            ),
            errors=tuple(
                Mistake.from_dict(item) for item in _list(payload.get("errors"))
            ),
            strengths=tuple(str(item) for item in _list(payload.get("strengths"))),
            recommendations=tuple(
                str(item) for item in _list(payload.get("recommendations"))
            ),
            reference_answer=str(payload.get("reference_answer") or ""),
            alternative_answers=tuple(
                str(item) for item in _list(payload.get("alternative_answers"))
            ),
        )


@dataclass(frozen=True)
class Answer:
    id: str
    kind: str
    input_type: str
    state: str
    transcript: str | None = None
    error: ErrorInfo | None = None

    @classmethod
    def from_dict(cls, payload: Any) -> "Answer":
        data = _dict(payload)
        transcript = data.get("transcript")
        return cls(
            id=str(data.get("id") or ""),
            kind=str(data.get("kind") or ""),
            input_type=str(data.get("input_type") or ""),
            state=str(data.get("state") or ""),
            transcript=str(transcript) if transcript is not None else None,
            error=ErrorInfo.from_dict(data.get("error")),
        )


@dataclass(frozen=True)
class Item:
    id: str
    ordinal: int
    topic_id: str
    question: str
    state: str
    clarification: str | None = None
    main_answer: Answer | None = None
    clarification_answer: Answer | None = None
    evaluation: Evaluation | None = None

    @classmethod
    def from_dict(cls, payload: Any) -> "Item":
        data = _dict(payload)
        main = data.get("main_answer")
        clarification_answer = data.get("clarification_answer")
        clarification = data.get("clarification")
        return cls(
            id=str(data.get("id") or ""),
            ordinal=int(data.get("ordinal") or 0),
            topic_id=str(data.get("topic_id") or ""),
            question=str(data.get("question") or ""),
            state=str(data.get("state") or ""),
            clarification=(str(clarification) if clarification is not None else None),
            main_answer=Answer.from_dict(main) if isinstance(main, dict) else None,
            clarification_answer=(
                Answer.from_dict(clarification_answer)
                if isinstance(clarification_answer, dict)
                else None
            ),
            evaluation=Evaluation.from_dict(data.get("evaluation")),
        )

    def answer_for(self, kind: str) -> Answer | None:
        return self.main_answer if kind == "main" else self.clarification_answer


@dataclass(frozen=True)
class Summary:
    score: int = 0
    max_score: int = 0
    percentage: float | None = None
    evaluated_count: int = 0
    skipped_count: int = 0
    failed_count: int = 0
    unanswered_count: int = 0

    @classmethod
    def from_dict(cls, payload: Any) -> "Summary | None":
        if not isinstance(payload, dict):
            return None
        percentage = payload.get("percentage")
        return cls(
            score=int(payload.get("score") or 0),
            max_score=int(payload.get("max_score") or 0),
            percentage=float(percentage) if percentage is not None else None,
            evaluated_count=int(payload.get("evaluated_count") or 0),
            skipped_count=int(payload.get("skipped_count") or 0),
            failed_count=int(payload.get("failed_count") or 0),
            unanswered_count=int(payload.get("unanswered_count") or 0),
        )


@dataclass(frozen=True)
class Interview:
    id: str
    mode: str
    specialization_id: str
    level: str
    topic_ids: tuple[str, ...]
    question_count: int
    state: str
    created_at: datetime | None = None
    completed_at: datetime | None = None
    clarifications_used: int = 0
    items: tuple[Item, ...] = ()
    summary: Summary | None = None

    @classmethod
    def from_dict(cls, payload: Any) -> "Interview":
        data = _dict(payload)
        return cls(
            id=str(data.get("id") or ""),
            mode=str(data.get("mode") or ""),
            specialization_id=str(data.get("specialization_id") or ""),
            level=str(data.get("level") or ""),
            topic_ids=tuple(str(item) for item in _list(data.get("topic_ids"))),
            question_count=int(data.get("question_count") or 0),
            state=str(data.get("state") or ""),
            created_at=parse_datetime(data.get("created_at")),
            completed_at=parse_datetime(data.get("completed_at")),
            clarifications_used=int(data.get("clarifications_used") or 0),
            items=tuple(Item.from_dict(item) for item in _list(data.get("items"))),
            summary=Summary.from_dict(data.get("summary")),
        )

    @property
    def is_active(self) -> bool:
        return self.state == "active"

    @property
    def is_closed(self) -> bool:
        return self.state in ("completed", "partial", "cancelled")

    def ordered_items(self) -> tuple[Item, ...]:
        return tuple(sorted(self.items, key=lambda item: item.ordinal))

    def current_item(self) -> "Item | None":
        """Первый item без evaluated/skipped; контракт сервера и клиента един."""

        for item in self.ordered_items():
            if item.state not in ("evaluated", "skipped"):
                return item
        return None

    def pending_items(self) -> tuple[Item, ...]:
        return tuple(
            item
            for item in self.ordered_items()
            if item.state not in ("evaluated", "skipped")
        )

    def item(self, item_id: str) -> Item | None:
        return next((item for item in self.items if item.id == item_id), None)


@dataclass(frozen=True)
class InterviewPage:
    items: tuple[Interview, ...] = ()
    next_cursor: str | None = None

    @classmethod
    def from_dict(cls, payload: Any) -> "InterviewPage":
        data = _dict(payload)
        return cls(
            items=tuple(Interview.from_dict(item) for item in _list(data.get("items"))),
            next_cursor=data.get("next_cursor") or None,
        )


@dataclass(frozen=True)
class ActionResult:
    answer: Answer
    item_state: str

    @classmethod
    def from_dict(cls, payload: Any) -> "ActionResult":
        data = _dict(payload)
        return cls(
            answer=Answer.from_dict(data.get("answer")),
            item_state=str(data.get("item_state") or ""),
        )
