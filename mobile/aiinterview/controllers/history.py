"""История, итог интервью и статистика."""

from __future__ import annotations

from ..errors import (
    AppError,
    NetworkError,
)
from ..models import (
    Interview,
)
from .concurrency import _session_task


class HistoryActions:
    @_session_task
    async def load_history(self, reset: bool = False) -> None:
        generation = self._session_generation
        state = self.history
        if state.loading or state.loading_more:
            return
        if reset:
            state.items = []
            state.next_cursor = None
        if not reset and state.next_cursor is None and state.loaded:
            return
        if reset:
            state.loading = True
        else:
            state.loading_more = True
        state.error = None
        self.refresh()
        try:
            page = await self.api.list_interviews(
                cursor=None if reset else state.next_cursor, limit=20
            )
        except AppError as exc:
            state.loading = False
            state.loading_more = False
            state.error = exc
            if isinstance(exc, NetworkError):
                self.offline = True
            self.refresh()
            return
        if generation != self._session_generation:
            return
        state.loading = False
        state.loading_more = False
        state.loaded = True
        if reset:
            state.items = list(page.items)
        else:
            state.items.extend(page.items)
        state.next_cursor = page.next_cursor
        self.offline = False
        self.refresh()

    async def load_more_history(self) -> None:
        await self.load_history(reset=False)

    def set_history_filter(self, value: str) -> None:
        self.history.state_filter = value
        self.refresh()

    @_session_task
    async def open_history_item(self, interview: Interview) -> None:
        if interview.state == "active":
            try:
                fresh = await self.api.get_interview(interview.id)
            except AppError as exc:
                self.set_error(exc)
                return
            await self.open_interview(fresh)
            return
        self.replace_route("history_detail", interview_id=interview.id)

    @_session_task
    async def load_interview(self, interview_id: str) -> Interview | None:
        try:
            interview = await self.api.get_interview(interview_id)
        except AppError as exc:
            self.set_error(exc)
            return None
        if interview.state == "active":
            self.current_interview = interview
        return interview

    @_session_task
    async def load_statistics(self) -> None:
        generation = self._session_generation
        try:
            statistics = await self.api.get_statistics()
            await self.ensure_catalog_index()
        except AppError as exc:
            if generation != self._session_generation:
                return
            self.statistics_error = exc
            if isinstance(exc, NetworkError):
                self.offline = True
            self.refresh()
            return
        if generation != self._session_generation:
            return
        self.statistics = statistics
        self.statistics_error = None
        self.offline = False
        self.refresh()

    def summary_for(self, interview_id: str | None) -> Interview | None:
        if (
            interview_id
            and self.current_interview
            and self.current_interview.id == interview_id
        ):
            return self.current_interview
        return None

    @_session_task
    async def ensure_interview(self, interview_id: str) -> Interview | None:
        if self.current_interview and self.current_interview.id == interview_id:
            if self.current_interview.state != "active":
                return self.current_interview
        interview = await self.load_interview(interview_id)
        if interview is not None:
            self.current_interview = interview
        return interview

    @_session_task
    async def load_interview_for_view(self, interview_id: str) -> None:
        if (
            self.current_interview is not None
            and self.current_interview.id == interview_id
        ):
            return
        if interview_id in self._loading_interviews:
            return
        self._loading_interviews.add(interview_id)
        try:
            interview = await self.load_interview(interview_id)
            if interview is not None:
                self.current_interview = interview
                self.refresh()
        finally:
            self._loading_interviews.discard(interview_id)

    @_session_task
    async def ensure_topic_names(self, interview: Interview) -> None:
        if interview.level in self.catalogs:
            return
        try:
            await self.get_catalog(interview.level)
        except AppError:
            pass
