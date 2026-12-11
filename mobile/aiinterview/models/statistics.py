"""Статистика и временные ряды."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .parsing import _dict, _list, parse_datetime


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
