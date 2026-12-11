"""Каталог и настройка нового интервью."""

from __future__ import annotations

import asyncio

from ..errors import (
    ActiveInterviewExists,
    AppError,
)
from ..flows import (
    validate_setup,
)
from ..models import (
    Catalog,
    CatalogIndex,
    Interview,
)
from .concurrency import _session_task
from .state import SetupState


class SetupActions:
    @_session_task
    async def get_catalog(self, level: str) -> Catalog:
        cached = self.catalogs.get(level)
        if cached is not None:
            return cached
        catalog = await self.api.get_catalog(level)
        self.catalogs[level] = catalog
        return catalog

    @_session_task
    async def ensure_catalog_index(self) -> CatalogIndex:
        async with self._catalog_lock:
            if self.catalog_index is not None:
                return self.catalog_index
            levels = ("junior", "middle", "senior")
            results = await asyncio.gather(
                *(self.get_catalog(level) for level in levels),
                return_exceptions=True,
            )
            loaded = [item for item in results if isinstance(item, Catalog)]
            self.catalog_index = CatalogIndex.from_catalogs(loaded)
            return self.catalog_index

    def topic_title(self, interview: Interview | None = None) -> str:
        if interview is None:
            interview = self.current_interview
        if interview is None:
            return ""
        catalog = self.catalogs.get(interview.level)
        if catalog is None:
            return "Тема"
        names = [catalog.topic_name(topic_id) for topic_id in interview.topic_ids]
        names = [name for name in names if name]
        return ", ".join(names) if names else "Тема"

    @_session_task
    async def open_setup(self, mode: str = "training") -> None:
        self.setup = SetupState(mode=mode)
        self.replace_route("setup")
        await self.load_setup_catalog()

    @_session_task
    async def load_setup_catalog(self) -> None:
        self.setup.loading = True
        self.setup.error = None
        self.refresh()
        try:
            catalog = await self.get_catalog(self.setup.level)
        except AppError as exc:
            self.setup.loading = False
            self.setup.error = str(exc)
            self.set_error(exc)
            return
        self.setup.loading = False
        self.setup.catalog = catalog
        self._normalize_setup_after_catalog()
        self.refresh()

    def _normalize_setup_after_catalog(self) -> None:
        catalog = self.setup.catalog
        if catalog is None:
            return
        if not catalog.specializations:
            self.setup.specialization_id = None
            self.setup.topic_ids = []
            return
        if self.setup.specialization_id not in {
            item.id for item in catalog.specializations
        }:
            self.setup.specialization_id = catalog.specializations[0].id
            self.setup.topic_ids = []
        specialization = catalog.specialization(self.setup.specialization_id or "")
        valid_topics = (
            {topic.id for topic in specialization.topics} if specialization else set()
        )
        self.setup.topic_ids = [
            topic_id for topic_id in self.setup.topic_ids if topic_id in valid_topics
        ]

    @_session_task
    async def set_setup_level(self, level: str) -> None:
        if level == self.setup.level:
            return
        self.setup.level = level
        self.setup.specialization_id = None
        self.setup.topic_ids = []
        self.setup.conflict = False
        await self.load_setup_catalog()

    def set_setup_mode(self, mode: str) -> None:
        if mode not in ("training", "interview"):
            return
        self.setup.mode = mode
        self.setup.conflict = False
        if mode == "training" and len(self.setup.topic_ids) > 1:
            self.setup.topic_ids = self.setup.topic_ids[:1]
        self.actions.clear("create_interview")
        self.refresh()

    def set_setup_specialization(self, specialization_id: str) -> None:
        self.setup.specialization_id = specialization_id
        self.setup.topic_ids = []
        self.setup.conflict = False
        self.actions.clear("create_interview")
        self.refresh()

    def toggle_setup_topic(self, topic_id: str) -> None:
        if self.setup.mode == "training":
            self.setup.topic_ids = [topic_id]
        elif topic_id in self.setup.topic_ids:
            self.setup.topic_ids = [
                item for item in self.setup.topic_ids if item != topic_id
            ]
        else:
            self.setup.topic_ids = [*self.setup.topic_ids, topic_id]
        self.setup.conflict = False
        self.actions.clear("create_interview")
        self.refresh()

    def set_setup_count(self, value: int) -> None:
        self.setup.question_count = max(1, min(20, int(value)))
        self.actions.clear("create_interview")
        self.refresh()

    def setup_validation_error(self) -> str | None:
        return validate_setup(
            mode=self.setup.mode,
            specialization_id=self.setup.specialization_id,
            level=self.setup.level,
            topic_ids=self.setup.topic_ids,
            question_count=self.setup.question_count,
            available_count=self.setup.available_count,
        )

    @_session_task
    async def create_interview_from_setup(self) -> None:
        error = self.setup_validation_error()
        if error is not None:
            self.setup.error = error
            self.refresh()
            return
        key = self.actions.get("create_interview")
        try:
            interview = await self.api.create_interview(
                mode=self.setup.mode,
                specialization_id=self.setup.specialization_id or "",
                level=self.setup.level,
                topic_ids=list(self.setup.topic_ids),
                question_count=self.setup.question_count,
                idempotency_key=key,
            )
        except ActiveInterviewExists:
            self.setup.conflict = True
            self.setup.error = None
            self.refresh()
            return
        except AppError as exc:
            self.actions.clear("create_interview")
            self.setup.error = str(exc)
            self.set_error(exc)
            return
        self.actions.clear("create_interview")
        self.active_interview = interview
        await self.open_interview(interview)

    def continue_active_from_conflict(self) -> None:
        self.page.run_task(self._continue_active_from_conflict)

    @_session_task
    async def _continue_active_from_conflict(self) -> None:
        try:
            active = await self.api.get_active_interview()
        except AppError as exc:
            self.set_error(exc)
            return
        if active is None:
            self.setup.conflict = False
            self.refresh()
            return
        self.active_interview = active
        await self.open_interview(active)
