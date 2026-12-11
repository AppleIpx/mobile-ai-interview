"""Опрос статуса транскрипции и оценки."""

from __future__ import annotations

from ..errors import (
    ApiError,
    AppError,
    AuthExpired,
    ConsentRequired,
    NetworkError,
    RateLimited,
    TlsError,
)
from ..flows import (
    decide_item_flow,
    next_flow,
    processing_message,
)
from ..models import (
    Item,
)
from .concurrency import _session_task
from .state import ProcessingState


class ProcessingActions:
    def start_polling(self) -> None:
        self.cancel_polling()
        self._poll_cancelled = False
        if self.processing is None:
            return
        self.polling_task = self.page.run_task(self._poll_loop)

    def cancel_polling(self) -> None:
        self._poll_cancelled = True
        task = self.polling_task
        self.polling_task = None
        if task is not None:
            try:
                task.cancel()
            except Exception:  # noqa: BLE001
                pass

    @_session_task
    async def _poll_loop(self) -> None:
        generation = self._session_generation
        ps = self.processing
        if ps is None:
            return
        elapsed = 0.0
        interval = 2.0
        deadline = 30 * 60
        while not self._poll_cancelled:
            try:
                interview = await self.api.get_interview(ps.interview_id)
            except (NetworkError, TlsError) as exc:
                self.offline = isinstance(exc, NetworkError)
                ps.message = "Нет соединения. Продолжаем попытки; ответ не потерян."
                if self.current_route.name == "processing":
                    self.refresh()
                elapsed += interval
                if elapsed >= deadline:
                    ps.failed = True
                    ps.action_retry = False
                    ps.message = (
                        "Не удалось получить результат. Проверьте сеть и повторите."
                    )
                    self.refresh()
                    return
                interval = min(15.0, interval + 2.0)
                await self._sleep(interval)
                continue
            except AuthExpired:
                return
            except AppError as exc:
                if isinstance(exc, RateLimited) or (
                    exc.status_code is not None and 500 <= exc.status_code < 600
                ):
                    delay = (
                        max(interval, float(exc.retry_after or 0))
                        if isinstance(exc, RateLimited)
                        else interval
                    )
                    elapsed += delay
                    if elapsed < deadline:
                        ps.message = "Сервис временно недоступен. Продолжаем попытки."
                        self.refresh()
                        await self._sleep(delay)
                        interval = min(15.0, interval + 2.0)
                        continue
                ps.failed = True
                ps.action_retry = False
                ps.message = str(exc)
                self.last_error = exc
                self.retry_action = None
                self.refresh()
                return

            if generation != self._session_generation:
                return
            self.offline = False
            ps.interview = interview
            self.current_interview = interview
            if interview.state != "active":
                self.active_interview = None
                self.processing = None
                self._poll_cancelled = True
                self.replace_route("summary", interview_id=interview.id)
                return
            item = interview.item(ps.item_id) or interview.current_item()
            if item is None:
                self.processing = None
                self._poll_cancelled = True
                self.replace_route("summary", interview_id=interview.id)
                return
            if item.state == "failed":
                ps.failed = True
                ps.action_retry = True
                ps.message = "Обработка не удалась. Ответ сохранён — повторите запрос."
                self.refresh()
                return

            if ps.expect == "transcript":
                answer = item.answer_for(ps.kind)
                if answer is not None and answer.state == "transcript_ready":
                    self.processing = None
                    self._poll_cancelled = True
                    self.replace_route("transcript", item_id=item.id, kind=ps.kind)
                    return
                if answer is not None and answer.state == "failed":
                    ps.failed = True
                    ps.action_retry = True
                    ps.message = "Не удалось распознать аудио. Повторите запрос."
                    self.refresh()
                    return
                if item.state == "awaiting_clarification" and ps.kind == "main":
                    self.processing = None
                    self._poll_cancelled = True
                    self.replace_route("clarification", item_id=item.id)
                    return
            else:
                if item.state == "awaiting_clarification":
                    self.processing = None
                    self._poll_cancelled = True
                    self.replace_route("clarification", item_id=item.id)
                    return
                if item.state in ("evaluated", "skipped"):
                    self.processing = None
                    self._poll_cancelled = True
                    if interview.mode == "training" and item.state == "evaluated":
                        self.replace_route("result", item_id=item.id)
                        return
                    flow = next_flow(interview)
                    current = interview.current_item()
                    await self._enter_flow(flow, interview, current or item)
                    return
                if item.state == "awaiting_main":
                    flow = decide_item_flow(interview, item)
                    if flow.route in ("question", "transcript"):
                        self.processing = None
                        self._poll_cancelled = True
                        await self._enter_flow(flow, interview, item)
                        return

            ps.message = processing_message(item.state) or ps.message
            if self.current_route.name == "processing":
                self.refresh()
            elapsed += interval
            if elapsed >= deadline:
                ps.failed = True
                ps.action_retry = False
                ps.message = (
                    "Обработка занимает слишком много времени. Повторите позже."
                )
                self.refresh()
                return
            await self._sleep(interval)
            interval = min(15.0, interval + 1.0) if elapsed > 30 else 2.0

    async def retry_processing(self) -> None:
        ps = self.processing
        if ps is None:
            return
        if not ps.action_retry:
            ps.failed = False
            ps.message = "Продолжаем ожидание результата…"
            self.start_polling()
            return
        item = self.item_by_id(ps.item_id)
        if item is None:
            self.set_error(ApiError("Не удалось найти вопрос для повтора"))
            return
        await self.retry_item(item)

    def processing_expect(self, item_state: str) -> str:
        if item_state in ("main_processing", "clarification_processing"):
            return "transcript"
        return "result"

    @_session_task
    async def retry_item(self, item: Item) -> None:
        answer = None
        for candidate in (item.main_answer, item.clarification_answer):
            if candidate is not None and candidate.state == "failed":
                answer = candidate
                break
        if answer is None:
            answer = item.main_answer or item.clarification_answer
        if answer is None:
            self.set_error(ApiError("Не найден ответ для повтора"))
            return
        key = self.actions.get(f"retry:{answer.id}")
        try:
            result = await self.api.retry_answer(answer.id, idempotency_key=key)
        except ConsentRequired as exc:
            self.known_consent_version = exc.version or self.known_consent_version
            self.open_consent(
                return_route=self.current_route,
                after=lambda: self.retry_item(item),
            )
            return
        except AppError as exc:
            self.set_error(exc, retry=lambda: self.retry_item(item))
            return
        self.actions.clear(f"retry:{answer.id}")
        self.clear_error()
        kind = answer.kind
        interview_id = (
            self.processing.interview_id
            if self.processing is not None
            else (self.current_interview.id if self.current_interview else "")
        )
        self.processing = ProcessingState(
            interview_id=interview_id,
            item_id=item.id,
            kind=kind,
            expect=self.processing_expect(result.item_state),
            message=processing_message(result.item_state) or "Продолжаем обработку…",
            interview=self.current_interview,
        )
        self.replace_route("processing")
        self.start_polling()

    def _start_after_answer(self, item: Item, kind: str, item_state: str) -> None:
        if self.current_interview is None:
            self.replace_route("home")
            return
        self.processing = ProcessingState(
            interview_id=self.current_interview.id,
            item_id=item.id,
            kind=kind,
            expect="result",
            message=processing_message(item_state) or "Обрабатываем ответ…",
            interview=self.current_interview,
        )
        self.replace_route("processing")
        self.start_polling()
