"""Запись, воспроизведение и локальные аудиочерновики."""

from __future__ import annotations

import asyncio

from ..errors import (
    ApiError,
    AppError,
    ValidationError,
)
from ..local_store import Draft
from ..models import (
    Item,
)
from .concurrency import _audio_serialized


class RecordingActions:
    @staticmethod
    def draft_key(item_id: str, kind: str) -> str:
        return f"{kind}:{item_id}"

    def draft(self, item_id: str, kind: str) -> Draft:
        return self.local.load_draft(self.draft_key(item_id, kind)) or Draft()

    def save_text_draft(self, item_id: str, kind: str, text: str) -> None:
        self.local.save_text_draft(self.draft_key(item_id, kind), text)

    def clear_draft(self, item_id: str, kind: str) -> None:
        self.local.clear_draft(self.draft_key(item_id, kind))

    def pending_audio_path(self, item_id: str, kind: str) -> str | None:
        return self.draft(item_id, kind).audio_path

    @_audio_serialized
    async def start_recording(self, item_id: str, kind: str) -> None:
        generation = self._session_generation
        if self._backgrounded or self.audio.recording:
            return
        if self.actions.peek(f"audio:{item_id}:{kind}"):
            self.set_error(ApiError("Сначала повторите отправку предыдущей записи."))
            return
        self.recording_key = (item_id, kind)
        self.recording_seconds = 0
        started = await self.audio.start()
        if not started:
            self.refresh()
            return
        if generation != self._session_generation:
            await self.audio.cancel()
            return
        if self._backgrounded:
            path = await self.audio.stop()
            if path:
                previous = self.pending_audio_path(item_id, kind)
                self.local.save_audio_draft(self.draft_key(item_id, kind), path)
                if previous and previous != path:
                    await self.audio.discard(previous)
            self.refresh()
            return
        self.recording_task = self.page.run_task(self._recording_timer)
        self.refresh()

    async def _recording_timer(self) -> None:
        while self.audio.recording:
            await asyncio.sleep(1)
            self.recording_seconds = self.audio.elapsed_seconds
            if self.recording_seconds >= 180:
                await self.stop_recording(from_timer=True)
                return
            if self.current_route.name == "question":
                self.refresh()

    @_audio_serialized
    async def stop_recording(self, *, from_timer: bool = False) -> None:
        if not self.audio.recording and self.recording_task is None:
            return
        task = self.recording_task
        self.recording_task = None
        if task is not None and not from_timer:
            try:
                task.cancel()
            except Exception:  # noqa: BLE001
                pass
        path = await self.audio.stop()
        if path is not None and self.recording_key is not None:
            item_id, kind = self.recording_key
            previous = self.pending_audio_path(item_id, kind)
            self.local.save_audio_draft(self.draft_key(item_id, kind), path)
            if previous and previous != path:
                await self.audio.discard(previous)
        self.refresh()

    @_audio_serialized
    async def cancel_recording(self) -> None:
        if not self.audio.recording and self.recording_task is None:
            return
        task = self.recording_task
        self.recording_task = None
        if task is not None:
            try:
                task.cancel()
            except Exception:  # noqa: BLE001
                pass
        await self.audio.cancel()
        self.refresh()

    def cancel_recording_if_any(self) -> None:
        if self.audio.recording or self._audio_lock.locked():
            self.page.run_task(self.cancel_recording)
        task = self.recording_task
        self.recording_task = None
        if task is not None:
            try:
                task.cancel()
            except Exception:  # noqa: BLE001
                pass

    async def request_permission(self) -> None:
        await self.audio.request_permission()
        self.refresh()

    async def play_pending_audio(self, item_id: str, kind: str) -> None:
        path = self.pending_audio_path(item_id, kind)
        if path:
            await self.audio.play(path)

    @_audio_serialized
    async def delete_pending_audio(self, item_id: str, kind: str) -> None:
        from pathlib import Path

        path = self.pending_audio_path(item_id, kind)
        action = f"audio:{item_id}:{kind}"
        if path and self.actions.peek(action):
            try:
                if self.current_interview is None:
                    raise ApiError("Не удалось подтвердить загрузку записи")
                fresh = await self.api.get_interview(self.current_interview.id)
                item = fresh.item(item_id)
                if item is None:
                    raise ApiError("Не удалось подтвердить состояние вопроса")
                if item.answer_for(kind) is None:
                    raise ApiError(
                        "Результат загрузки неизвестен. Запись сохранена для повтора."
                    )
                self.current_interview = fresh
            except AppError as exc:
                self.set_error(
                    exc, retry=lambda: self.delete_pending_audio(item_id, kind)
                )
                return
        await self.audio.discard(path)
        if path and Path(path).exists():
            self.set_error(
                ApiError("Не удалось удалить запись. Повторите попытку."),
                retry=lambda: self.delete_pending_audio(item_id, kind),
            )
            return
        self.actions.clear(action)
        self.local.clear_audio_draft(self.draft_key(item_id, kind))
        self.refresh()

    async def upload_pending_audio(self, item: Item, kind: str) -> None:
        path = self.pending_audio_path(item.id, kind)
        if not path:
            self.set_error(ValidationError("Сначала запишите ответ"))
            return
        await self.submit_audio(item, kind, path)

    def audio_error(self) -> str | None:
        return self.audio.last_error
