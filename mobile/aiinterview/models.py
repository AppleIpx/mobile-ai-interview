"""Типизированные модели ответов API v1.

Сериализация на сервере строгая; клиент читает только документированные поля.
Неизвестные состояния не ломают разбор: они сохраняются строкой и показываются
пользователю по общему правилу.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


@dataclass(frozen=True)
class ErrorInfo:
    code: str = ""
    message: str = ""
    request_id: str | None = None

    @classmethod
    def from_dict(cls, payload: Any) -> "ErrorInfo | None":
        if not isinstance(payload, dict):
            return None
        return cls(
            code=str(payload.get("code") or ""),
            message=str(payload.get("message") or ""),
            request_id=payload.get("request_id"),
        )


@dataclass(frozen=True)
class User:
    id: str
    email: str
    name: str
    theme: str = "system"

    @classmethod
    def from_dict(cls, payload: Any) -> "User":
        data = _dict(payload)
        return cls(
            id=str(data.get("id") or ""),
            email=str(data.get("email") or ""),
            name=str(data.get("name") or ""),
            theme=str(data.get("theme") or "system"),
        )


@dataclass(frozen=True)
class Tokens:
    access: str
    refresh: str
    expires_in: int = 0

    @classmethod
    def from_dict(cls, payload: Any) -> "Tokens":
        data = _dict(payload)
        return cls(
            access=str(data.get("access") or ""),
            refresh=str(data.get("refresh") or ""),
            expires_in=int(data.get("expires_in") or 0),
        )

    def is_complete(self) -> bool:
        return bool(self.access and self.refresh)


@dataclass(frozen=True)
class Me:
    user: User
    consent_version: str | None = None

    @classmethod
    def from_dict(cls, payload: Any) -> "Me":
        data = _dict(payload)
        version = data.get("consent_version")
        return cls(
            user=User.from_dict(data.get("user")),
            consent_version=str(version) if version is not None else None,
        )


@dataclass(frozen=True)
class Technology:
    id: str
    slug: str
    name: str

    @classmethod
    def from_dict(cls, payload: Any) -> "Technology":
        data = _dict(payload)
        return cls(
            id=str(data.get("id") or ""),
            slug=str(data.get("slug") or ""),
            name=str(data.get("name") or ""),
        )


@dataclass(frozen=True)
class Topic:
    id: str
    slug: str
    name: str
    technology: Technology
    available_count: int = 0

    @classmethod
    def from_dict(cls, payload: Any) -> "Topic":
        data = _dict(payload)
        return cls(
            id=str(data.get("id") or ""),
            slug=str(data.get("slug") or ""),
            name=str(data.get("name") or ""),
            technology=Technology.from_dict(data.get("technology")),
            available_count=int(data.get("available_count") or 0),
        )


@dataclass(frozen=True)
class Specialization:
    id: str
    slug: str
    name: str
    topics: tuple[Topic, ...] = ()

    @classmethod
    def from_dict(cls, payload: Any) -> "Specialization":
        data = _dict(payload)
        return cls(
            id=str(data.get("id") or ""),
            slug=str(data.get("slug") or ""),
            name=str(data.get("name") or ""),
            topics=tuple(Topic.from_dict(item) for item in _list(data.get("topics"))),
        )


@dataclass(frozen=True)
class Catalog:
    specializations: tuple[Specialization, ...] = ()
    levels: tuple[str, ...] = ("junior", "middle", "senior")

    @classmethod
    def from_dict(cls, payload: Any) -> "Catalog":
        data = _dict(payload)
        levels = tuple(str(item) for item in _list(data.get("levels"))) or (
            "junior",
            "middle",
            "senior",
        )
        return cls(
            specializations=tuple(
                Specialization.from_dict(item)
                for item in _list(data.get("specializations"))
            ),
            levels=levels,
        )

    def specialization(self, specialization_id: str) -> Specialization | None:
        return next(
            (item for item in self.specializations if item.id == specialization_id),
            None,
        )

    def topic(self, topic_id: str) -> Topic | None:
        for specialization in self.specializations:
            for topic in specialization.topics:
                if topic.id == topic_id:
                    return topic
        return None

    def topic_name(self, topic_id: str) -> str:
        topic = self.topic(topic_id)
        return topic.name if topic else ""

    def technology_name(self, topic_id: str) -> str:
        topic = self.topic(topic_id)
        return topic.technology.name if topic else ""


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
            clarification=(
                str(clarification) if clarification is not None else None
            ),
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
            items=tuple(
                Interview.from_dict(item) for item in _list(data.get("items"))
            ),
            next_cursor=data.get("next_cursor") or None,
        )


@dataclass(frozen=True)
class SeriesPoint:
    interview_id: str
    completed_at: datetime | None
    percentage: float
    specialization_id: str

    @classmethod
    def from_dict(cls, payload: Any) -> "SeriesPoint":
        data = _dict(payload)
        return cls(
            interview_id=str(data.get("interview_id") or ""),
            completed_at=parse_datetime(data.get("completed_at")),
            percentage=float(data.get("percentage") or 0),
            specialization_id=str(data.get("specialization_id") or ""),
        )


@dataclass(frozen=True)
class TopicStats:
    topic_id: str
    technology_id: str
    answers_count: int
    percentage: float | None
    status: str
    recommendations: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, payload: Any) -> "TopicStats":
        data = _dict(payload)
        percentage = data.get("percentage")
        return cls(
            topic_id=str(data.get("topic_id") or ""),
            technology_id=str(data.get("technology_id") or ""),
            answers_count=int(data.get("answers_count") or 0),
            percentage=float(percentage) if percentage is not None else None,
            status=str(data.get("status") or "insufficient_data"),
            recommendations=tuple(
                str(item) for item in _list(data.get("recommendations"))
            ),
        )


@dataclass(frozen=True)
class TechnologyStats:
    technology_id: str
    answers_count: int
    percentage: float | None

    @classmethod
    def from_dict(cls, payload: Any) -> "TechnologyStats":
        data = _dict(payload)
        percentage = data.get("percentage")
        return cls(
            technology_id=str(data.get("technology_id") or ""),
            answers_count=int(data.get("answers_count") or 0),
            percentage=float(percentage) if percentage is not None else None,
        )


@dataclass(frozen=True)
class Statistics:
    completed_interviews: int = 0
    series: tuple[SeriesPoint, ...] = ()
    topics: tuple[TopicStats, ...] = ()
    technologies: tuple[TechnologyStats, ...] = ()

    @classmethod
    def from_dict(cls, payload: Any) -> "Statistics":
        data = _dict(payload)
        return cls(
            completed_interviews=int(data.get("completed_interviews") or 0),
            series=tuple(
                SeriesPoint.from_dict(item) for item in _list(data.get("series"))
            ),
            topics=tuple(
                TopicStats.from_dict(item) for item in _list(data.get("topics"))
            ),
            technologies=tuple(
                TechnologyStats.from_dict(item)
                for item in _list(data.get("technologies"))
            ),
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


@dataclass(frozen=True)
class ConsentReceipt:
    version: str
    accepted_at: datetime | None

    @classmethod
    def from_dict(cls, payload: Any) -> "ConsentReceipt":
        data = _dict(payload)
        return cls(
            version=str(data.get("version") or ""),
            accepted_at=parse_datetime(data.get("accepted_at")),
        )


@dataclass(frozen=True)
class Deletion:
    deletion_id: str
    state: str

    @classmethod
    def from_dict(cls, payload: Any) -> "Deletion":
        data = _dict(payload)
        return cls(
            deletion_id=str(data.get("deletion_id") or ""),
            state=str(data.get("state") or ""),
        )


@dataclass(frozen=True)
class CatalogIndex:
    """Имена специальностей, тем и технологий из каталогов всех уровней."""

    specializations: dict[str, str] = field(default_factory=dict)
    topics: dict[str, str] = field(default_factory=dict)
    technologies: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_catalogs(cls, catalogs: list[Catalog]) -> "CatalogIndex":
        specializations: dict[str, str] = {}
        topics: dict[str, str] = {}
        technologies: dict[str, str] = {}
        for catalog in catalogs:
            for specialization in catalog.specializations:
                specializations[specialization.id] = specialization.name
                for topic in specialization.topics:
                    topics[topic.id] = topic.name
                    technologies[topic.technology.id] = topic.technology.name
        return cls(
            specializations=specializations,
            topics=topics,
            technologies=technologies,
        )
