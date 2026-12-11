"""Состояние экранов приложения."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..errors import (
    AppError,
)
from ..flows import (
    setup_available_count,
)
from ..models import (
    Catalog,
    Interview,
)


@dataclass(frozen=True)
class Route:
    name: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class SetupState:
    mode: str = "training"
    level: str = "junior"
    specialization_id: str | None = None
    topic_ids: list[str] = field(default_factory=list)
    question_count: int = 5
    catalog: Catalog | None = None
    loading: bool = False
    error: str | None = None
    conflict: bool = False

    @property
    def available_count(self) -> int:
        return setup_available_count(
            self.catalog, self.specialization_id, self.topic_ids
        )


@dataclass
class HistoryState:
    items: list[Interview] = field(default_factory=list)
    next_cursor: str | None = None
    loading: bool = False
    loading_more: bool = False
    error: AppError | None = None
    state_filter: str = "all"
    loaded: bool = False

    @property
    def filtered(self) -> list[Interview]:
        if self.state_filter == "all":
            return list(self.items)
        return [item for item in self.items if item.state == self.state_filter]


@dataclass
class ProcessingState:
    interview_id: str
    item_id: str
    kind: str = "main"
    expect: str = "result"
    message: str = "Обрабатываем ответ…"
    failed: bool = False
    action_retry: bool = False
    interview: Interview | None = None
