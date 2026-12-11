"""Отправка ответа и восстановление незавершённых запросов."""

from __future__ import annotations

from typing import Awaitable, Callable

from ..errors import (
    ApiError,
    AppError,
    ConsentRequired,
    ValidationError,
)
from ..flows import (
    decide_item_flow,
)
from ..models import (
    Item,
)
from .answer_recovery import recover_submitted_answer, resolve_changed_answer
from .concurrency import _audio_serialized, _single_answer_action
from .state import ProcessingState


class AnswerActions:
    async def submit_from_draft(self, kind_route: str) -> None:
        item = self.current_item()
        if item is None:
            return
        kind = "clarification" if kind_route == "clarification" else "main"
        text = self.draft(item.id, kind).text
        if kind == "clarification":
            await self.submit_text(item, "clarification", text)
        else:
            await self.submit_text(item, "main", text)

    def _consent_retry(
        self, action: Callable[[], Awaitable[None]], exc: ConsentRequired
    ) -> None:
        self.known_consent_version = exc.version or self.known_consent_version
        self.open_consent(return_route=self.current_route, after=action)

    @_single_answer_action
    async def submit_text(self, item: Item, kind: str, text: str) -> None:
        try:
            from ..validators import validate_text

            validate_text(text)
        except ValidationError as exc:
            self.set_error(exc)
            return
        if not self.guard_consent(lambda: self.submit_text(item, kind, text)):
            return
        answer = None
        try:
            item, completed = await resolve_changed_answer(self, item, kind, text)
            if completed:
                return
            existing = item.answer_for(kind)
            if existing and self.actions.peek(f"submit:{existing.id}"):
                self.actions.bind(f"submit:{existing.id}", text.encode())
                if await recover_submitted_answer(self, existing, item, kind):
                    return
            action = f"text:{item.id}:{kind}"
            pending_patch = f"patch:{existing.id}" if existing else None
            if (
                self.actions.peek(action)
                or (pending_patch and self.actions.peek(pending_patch))
            ) and self.current_interview is not None:
                if self.actions.peek(action):
                    self.actions.bind(action, text.encode())
                if pending_patch and self.actions.peek(pending_patch):
                    self.actions.bind(pending_patch, text.encode())
                fresh = await self.api.get_interview(self.current_interview.id)
                fresh_item = fresh.item(item.id)
                if fresh_item is None:
                    raise ApiError("Не удалось подтвердить состояние ответа")
                self.current_interview = fresh
                item = fresh_item
                existing = item.answer_for(kind)
                if (
                    existing
                    and existing.state == "transcript_ready"
                    and existing.transcript != text
                    and not (pending_patch and self.actions.peek(pending_patch))
                ):
                    raise ApiError(
                        "Состояние ответа на сервере изменилось; обновите экран"
                    )
            if existing is not None and existing.state == "transcript_ready":
                if existing.transcript == text:
                    answer = existing
                else:
                    patch_key = self.actions.bind(f"patch:{existing.id}", text.encode())
                    answer = await self.api.patch_answer(
                        existing.id, text, idempotency_key=patch_key
                    )
            elif existing is not None and existing.state not in ("cancelled", "failed"):
                self.actions.clear(f"text:{item.id}:{kind}")
                self.actions.clear(f"patch:{existing.id}")
                self.actions.clear(f"submit:{existing.id}")
                self.clear_draft(item.id, kind)
                self.current_interview = await self.api.get_interview(
                    self.current_interview.id  # type: ignore[union-attr]
                )
                item_now = self.item_by_id(item.id) or item
                await self._enter_flow(
                    decide_item_flow(self.current_interview, item_now),  # type: ignore[arg-type]
                    self.current_interview,  # type: ignore[arg-type]
                    item_now,
                )
                return
            else:
                if existing is not None and existing.state == "failed":
                    await self.retry_item(item)
                    return
                create_key = self.actions.bind(f"text:{item.id}:{kind}", text.encode())
                answer = await self.api.create_text_answer(
                    item.id, kind, text, idempotency_key=create_key
                )
            if await recover_submitted_answer(self, answer, item, kind):
                return
            submit_key = self.actions.bind(f"submit:{answer.id}", text.encode())
            result = await self.api.submit_answer(answer.id, idempotency_key=submit_key)
        except ValueError as exc:
            self.set_error(ValidationError(str(exc)))
            return
        except ConsentRequired as exc:
            self._consent_retry(lambda: self.submit_text(item, kind, text), exc)
            return
        except AppError as exc:
            self.set_error(exc, retry=lambda: self.submit_text(item, kind, text))
            return
        self.actions.clear(f"submit:{answer.id}")
        self.actions.clear(f"patch:{answer.id}")
        self.actions.clear(f"text:{item.id}:{kind}")
        self.clear_error()
        self.clear_draft(item.id, kind)
        self._start_after_answer(item, kind, result.item_state)

    @_single_answer_action
    @_audio_serialized
    async def submit_audio(self, item: Item, kind: str, path: str) -> None:
        try:
            from ..validators import validate_audio_file

            validate_audio_file(path)
        except ValidationError as exc:
            self.set_error(exc)
            return
        existing = item.answer_for(kind)
        pending = f"audio:{item.id}:{kind}"
        if self.actions.peek(pending) and self.current_interview is not None:
            try:
                self.actions.bind(
                    pending, __import__("pathlib").Path(path).read_bytes()
                )
                fresh = await self.api.get_interview(self.current_interview.id)
                fresh_item = fresh.item(item.id)
                if fresh_item is None:
                    raise ApiError("Не удалось подтвердить состояние ответа")
                self.current_interview = fresh
                item = fresh_item
                existing = item.answer_for(kind)
                if existing is not None and existing.state not in (
                    "cancelled",
                    "failed",
                ):
                    self.actions.clear(pending)
                    self.local.delete_audio(path)
                    self.local.clear_audio_draft(self.draft_key(item.id, kind))
                    await self._enter_flow(decide_item_flow(fresh, item), fresh, item)
                    return
            except (ValueError, OSError) as exc:
                self.set_error(ValidationError(str(exc)))
                return
            except AppError as exc:
                self.set_error(exc, retry=lambda: self.submit_audio(item, kind, path))
                return
        if existing is not None and existing.state in (
            "transcribing",
            "transcript_ready",
            "submitted",
        ):
            self.current_interview = await self.api.get_interview(
                self.current_interview.id  # type: ignore[union-attr]
            )
            item_now = self.item_by_id(item.id) or item
            if self.current_interview is not None:
                await self._enter_flow(
                    decide_item_flow(self.current_interview, item_now),
                    self.current_interview,
                    item_now,
                )
            return
        try:
            key = self.actions.bind(
                f"audio:{item.id}:{kind}", __import__("pathlib").Path(path).read_bytes()
            )
        except (ValueError, OSError) as exc:
            self.set_error(ValidationError(str(exc)))
            return
        try:
            answer = await self.api.create_audio_answer(
                item.id, kind, path, idempotency_key=key
            )
        except AppError as exc:
            if exc.status_code == 413:
                self.actions.clear(f"audio:{item.id}:{kind}")
            self.set_error(exc, retry=lambda: self.submit_audio(item, kind, path))
            return
        self.actions.clear(f"audio:{item.id}:{kind}")
        self.clear_error()
        # Локальное аудио удаляется после подтверждённой загрузки.
        self.local.delete_audio(path)
        self.local.clear_audio_draft(self.draft_key(item.id, kind))
        self.processing = ProcessingState(
            interview_id=self.current_interview.id if self.current_interview else "",
            item_id=item.id,
            kind=kind,
            expect="transcript",
            message="Распознаём аудио…",
            interview=self.current_interview,
        )
        self.replace_route("processing")
        self.start_polling()

    @_single_answer_action
    async def submit_transcript(self, item: Item, kind: str, text: str) -> None:
        try:
            from ..validators import validate_text

            validate_text(text)
        except ValidationError as exc:
            self.set_error(exc)
            return
        answer = item.answer_for(kind)
        if answer is None:
            self.set_error(ApiError("Ответ не найден"))
            return
        if not self.guard_consent(lambda: self.submit_transcript(item, kind, text)):
            return
        try:
            item, completed = await resolve_changed_answer(self, item, kind, text)
            if completed:
                return
            answer = item.answer_for(kind)
            if answer is None:
                raise ApiError("Ответ не найден")
            if self.actions.peek(f"submit:{answer.id}"):
                self.actions.bind(f"submit:{answer.id}", text.encode())
                if await recover_submitted_answer(self, answer, item, kind):
                    return
            patch_action = f"patch:{answer.id}"
            if self.actions.peek(patch_action):
                self.actions.bind(patch_action, text.encode())
                answer = await self.api.get_answer(answer.id)
                if answer.state != "transcript_ready":
                    if answer.state != "submitted":
                        raise ApiError("Не удалось подтвердить состояние ответа")
                    if self.current_interview is None:
                        raise ApiError("Не удалось подтвердить состояние ответа")
                    fresh = await self.api.get_interview(self.current_interview.id)
                    fresh_item = fresh.item(item.id)
                    if fresh_item is None:
                        raise ApiError("Не удалось подтвердить состояние ответа")
                    self.current_interview = fresh
                    self.actions.clear(patch_action)
                    self.actions.clear(f"submit:{answer.id}")
                    self.clear_draft(item.id, kind)
                    await self._enter_flow(
                        decide_item_flow(fresh, fresh_item), fresh, fresh_item
                    )
                    return
            if text != (answer.transcript or ""):
                patch_key = self.actions.bind(f"patch:{answer.id}", text.encode())
                answer = await self.api.patch_answer(
                    answer.id, text, idempotency_key=patch_key
                )
            if await recover_submitted_answer(self, answer, item, kind):
                return
            submit_key = self.actions.bind(f"submit:{answer.id}", text.encode())
            result = await self.api.submit_answer(answer.id, idempotency_key=submit_key)
        except ValueError as exc:
            self.set_error(ValidationError(str(exc)))
            return
        except ConsentRequired as exc:
            self._consent_retry(lambda: self.submit_transcript(item, kind, text), exc)
            return
        except AppError as exc:
            self.set_error(exc, retry=lambda: self.submit_transcript(item, kind, text))
            return
        self.actions.clear(f"submit:{answer.id}")
        self.actions.clear(f"patch:{answer.id}")
        self.actions.clear(f"text:{item.id}:{kind}")
        self.clear_error()
        self.clear_draft(item.id, kind)
        self._start_after_answer(item, kind, result.item_state)
