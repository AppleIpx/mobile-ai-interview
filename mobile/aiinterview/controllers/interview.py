"""Навигация по вопросам и завершение интервью."""

from __future__ import annotations

from ..errors import (
    AppError,
    ConsentRequired,
    NetworkError,
    TlsError,
)
from ..flows import (
    Flow,
    decide_item_flow,
)
from ..models import (
    Interview,
    Item,
)
from .concurrency import _session_task
from .state import ProcessingState


class InterviewActions:
    @_session_task
    async def reload_active(self) -> None:
        generation = self._session_generation
        if self.user is None:
            return
        try:
            active = await self.api.get_active_interview()
        except (NetworkError, TlsError):
            if generation != self._session_generation:
                return
            self.offline = True
            self.refresh()
            return
        except AppError:
            return
        if generation != self._session_generation:
            return
        self.active_interview = active
        if self.current_route.name == "home":
            self.refresh()

    def current_item(self) -> Item | None:
        if self.processing is not None and self.processing.interview is not None:
            return self.processing.interview.item(self.processing.item_id)
        if self.current_interview is None:
            return None
        if self.processing is not None:
            item = self.current_interview.item(self.processing.item_id)
            if item is not None:
                return item
        return self.current_interview.current_item()

    def item_by_id(self, item_id: str | None) -> Item | None:
        if self.current_interview is None or not item_id:
            return None
        return self.current_interview.item(item_id)

    @_session_task
    async def open_interview(self, interview: Interview) -> None:
        generation = self._session_generation
        self.current_interview = interview
        if interview.state != "active":
            self.active_interview = None
            self.replace_route("summary", interview_id=interview.id)
            return
        self.active_interview = interview
        try:
            await self.get_catalog(interview.level)
        except AppError:
            pass
        if generation != self._session_generation:
            return
        item = interview.current_item()
        if item is None:
            self.replace_route("summary", interview_id=interview.id)
            return
        await self._enter_flow(decide_item_flow(interview, item), interview, item)

    @_session_task
    async def _enter_flow(
        self, flow: Flow, interview: Interview, item: Item | None
    ) -> None:
        if flow.route == "processing":
            self.processing = ProcessingState(
                interview_id=interview.id,
                item_id=item.id if item else "",
                kind=flow.kind,
                expect=flow.expect,
                message=flow.message or "Обрабатываем ответ…",
                interview=interview,
            )
            self.replace_route("processing")
            self.start_polling()
            return
        self.processing = None
        if flow.route == "transcript" and item is not None:
            self.replace_route("transcript", item_id=item.id, kind=flow.kind)
        elif flow.route == "clarification" and item is not None:
            self.input_mode = "text"
            self.replace_route("clarification", item_id=item.id)
        elif flow.route == "question" and item is not None:
            self.input_mode = "text"
            self.replace_route("question", item_id=item.id)
        elif flow.route == "result" and item is not None:
            self.replace_route("result", item_id=item.id)
        elif flow.route == "summary":
            self.replace_route("summary", interview_id=interview.id)
        else:
            self.replace_route("home")

    @_session_task
    async def skip_current_item(self, item: Item, *, reason: str = "main") -> None:
        if item.state == "awaiting_clarification":
            if not self.guard_consent(
                lambda: self.skip_current_item(item, reason=reason)
            ):
                return
        key = self.actions.get(f"skip:{item.id}")
        try:
            interview = await self.api.skip_item(item.id, idempotency_key=key)
        except ConsentRequired as exc:
            self._consent_retry(
                lambda: self.skip_current_item(item, reason=reason), exc
            )
            return
        except AppError as exc:
            self.set_error(
                exc, retry=lambda: self.skip_current_item(item, reason=reason)
            )
            return
        self.actions.clear(f"skip:{item.id}")
        self.clear_error()
        kind = "main" if reason == "main" else "clarification"
        if self.audio.recording and self.recording_key == (item.id, kind):
            await self.cancel_recording()
        await self.delete_pending_audio(item.id, kind)
        self.clear_draft(item.id, kind)
        await self.open_interview(interview)

    @_session_task
    async def finish_current(self) -> None:
        if self.current_interview is None:
            self.replace_route("home")
            return
        key = self.actions.get(f"finish:{self.current_interview.id}")
        try:
            interview = await self.api.finish_interview(
                self.current_interview.id, idempotency_key=key
            )
        except AppError as exc:
            self.set_error(exc, retry=self.finish_current)
            return
        self.actions.clear(f"finish:{self.current_interview.id}")
        self.clear_error()
        self.cancel_polling()
        self.processing = None
        if self.audio.recording:
            await self.cancel_recording()
        async with self._audio_lock:
            self.local.clear_all_audio()
            self.local.prune_missing_audio_refs()
        self.current_interview = interview
        self.active_interview = None
        self.replace_route("summary", interview_id=interview.id)

    def confirm_finish(self) -> None:
        self.confirm(
            "Завершить сессию?",
            "Незавершённые ответы будут отменены, итог сформируется только "
            "по уже оценённым ответам.",
            self.finish_current,
            confirm_label="Завершить",
            danger=True,
        )

    async def next_after_result(self) -> None:
        if self.current_interview is None:
            self.replace_route("home")
            return
        if self.current_interview.state != "active":
            self.replace_route("summary", interview_id=self.current_interview.id)
            return
        item = self.current_interview.current_item()
        if item is None:
            self.replace_route("summary", interview_id=self.current_interview.id)
            return
        await self._enter_flow(
            decide_item_flow(self.current_interview, item),
            self.current_interview,
            item,
        )
