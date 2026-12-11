"""Fake-зависимости для unit/UI-тестов. В продукт не попадают."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import flet as ft

from aiinterview.app import InterviewApp
from aiinterview.errors import (
    ActiveInterviewExists,
    ApiError,
    AuthExpired,
    ConsentRequired,
    NetworkError,
)
from aiinterview.local_store import LocalStore
from aiinterview.models import (
    ActionResult,
    Answer,
    Catalog,
    ConsentReceipt,
    Deletion,
    Interview,
    InterviewPage,
    Me,
    Statistics,
    Tokens,
    User,
)


def user(name: str = "Тест", theme: str = "system") -> User:
    return User(id="u-1", email="test@example.com", name=name, theme=theme)


def answer(
    *,
    id: str = "a-1",
    kind: str = "main",
    input_type: str = "text",
    state: str = "transcript_ready",
    transcript: str | None = "Черновик",
) -> Answer:
    return Answer(
        id=id,
        kind=kind,
        input_type=input_type,
        state=state,
        transcript=transcript,
        error=None,
    )


def interview(
    *,
    id: str = "i-1",
    mode: str = "training",
    state: str = "active",
    item_state: str = "awaiting_main",
    question_count: int = 1,
    evaluation: bool = False,
) -> Interview:
    evaluation_payload = None
    if evaluation:
        evaluation_payload = {
            "score": 75,
            "max_score": 100,
            "criteria": [
                {"id": "correctness", "level": 2, "points": 40, "evidence": "Верно"},
                {"id": "completeness", "level": 1, "points": 15, "evidence": "Частично"},
                {"id": "principles", "level": 1, "points": 10, "evidence": "Частично"},
                {"id": "terminology", "level": 2, "points": 10, "evidence": "Верно"},
            ],
            "errors": [],
            "strengths": ["Структура"],
            "recommendations": ["Добавить пример"],
            "reference_answer": "Эталон",
            "alternative_answers": ["Альтернатива"],
        }
    items = []
    for index in range(question_count):
        items.append(
            {
                "id": f"{id}-q{index + 1}",
                "ordinal": index + 1,
                "topic_id": "t-1",
                "question": f"Вопрос {index + 1}",
                "state": item_state if index == 0 else "awaiting_main",
                "clarification": None,
                "main_answer": None,
                "clarification_answer": None,
                "evaluation": evaluation_payload if index == 0 and evaluation else None,
            }
        )
    payload = {
        "id": id,
        "mode": mode,
        "specialization_id": "s-1",
        "level": "junior",
        "topic_ids": ["t-1"],
        "question_count": question_count,
        "state": state,
        "created_at": "2026-12-05T10:00:00Z",
        "completed_at": None,
        "clarifications_used": 0,
        "items": items,
        "summary": None,
    }
    if state != "active":
        payload["completed_at"] = "2026-12-05T10:30:00Z"
        payload["summary"] = {
            "score": 75,
            "max_score": 100 if evaluation else 0,
            "percentage": 75.0 if evaluation else None,
            "evaluated_count": 1 if evaluation else 0,
            "skipped_count": 0,
            "failed_count": 0,
            "unanswered_count": 0,
        }
    return Interview.from_dict(payload)


def catalog() -> Catalog:
    return Catalog.from_dict(
        {
            "levels": ["junior", "middle", "senior"],
            "specializations": [
                {
                    "id": "s-1",
                    "slug": "backend",
                    "name": "Backend",
                    "topics": [
                        {
                            "id": "t-1",
                            "slug": "sql",
                            "name": "SQL",
                            "technology": {
                                "id": "tech-1",
                                "slug": "postgresql",
                                "name": "PostgreSQL",
                            },
                            "available_count": 6,
                        },
                        {
                            "id": "t-2",
                            "slug": "redis",
                            "name": "Redis",
                            "technology": {
                                "id": "tech-2",
                                "slug": "redis",
                                "name": "Redis",
                            },
                            "available_count": 3,
                        },
                    ],
                }
            ],
        }
    )


@dataclass
class FakePage:
    controls: list[Any] = field(default_factory=list)
    services: list[Any] = field(default_factory=list)
    overlay: list[Any] = field(default_factory=list)
    dialogs: list[Any] = field(default_factory=list)
    appbar: Any = None
    navigation_bar: Any = None
    theme: Any = None
    dark_theme: Any = None
    theme_mode: Any = None
    padding: Any = None
    spacing: Any = None
    title: str = ""
    platform: Any = "macos"
    on_app_lifecycle_state_change: Any = None
    updates: int = 0

    def add(self, *controls) -> None:
        self.controls.extend(controls)

    def update(self) -> None:
        self.updates += 1

    def run_task(self, handler, *args, **kwargs):
        return asyncio.ensure_future(handler(*args, **kwargs))

    def show_dialog(self, dialog) -> None:
        dialog.open = True
        self.dialogs.append(dialog)

    def pop_dialog(self):
        if self.dialogs:
            return self.dialogs.pop()
        return None


class FakeAudio:
    def __init__(self, local: LocalStore) -> None:
        self.local = local
        self.recording = False
        self.last_error: str | None = None
        self.permission_denied = False
        self.permission_granted = True
        self.path: str | None = None
        self.started_at: float | None = None
        self.played: list[str] = []

    @property
    def elapsed_seconds(self) -> int:
        if self.started_at is None:
            return 0
        return int(time.monotonic() - self.started_at)

    async def request_permission(self) -> bool:
        if self.permission_granted:
            self.permission_denied = False
            self.last_error = None
            return True
        self.permission_denied = True
        self.last_error = "Без разрешения на микрофон запись недоступна."
        return False

    async def start(self) -> bool:
        if not await self.request_permission():
            return False
        path = self.local.new_audio_path(".wav")
        Path(path).write_bytes(b"RIFF" + b"\x00" * 100)
        self.recording = True
        self.path = path
        self.started_at = time.monotonic()
        return True

    async def stop(self) -> str | None:
        self.recording = False
        self.started_at = None
        return self.path

    async def cancel(self) -> None:
        self.recording = False
        self.started_at = None
        if self.path:
            self.local.delete_audio(self.path)
        self.path = None

    async def discard(self, path: str | None) -> None:
        if path:
            self.local.delete_audio(path)
        if self.path == path:
            self.path = None

    async def play(self, path: str) -> None:
        self.played.append(path)

    async def stop_playback(self) -> None:
        return None


class FakeApi:
    """Минимальный сервер для state/UI-тестов. Контракт совпадает с AsyncApiClient."""

    def __init__(self) -> None:
        self.tokens: Tokens | None = None
        self.me = Me(user=user(), consent_version=None)
        self.catalog = catalog()
        self.active: Interview | None = None
        self.created: Interview = interview()
        self.current: Interview | None = None
        self.interview_sequence: list[Interview] = []
        self.interview_errors: list[Exception] = []
        self.statistics = Statistics()
        self.history = InterviewPage(items=[interview(state="completed", evaluation=True)])
        self.calls: list[tuple[str, Any, Any]] = []
        self.session_lost_callback = None
        self.login_error: Exception | None = None
        self.register_error: Exception | None = None
        self.create_error: Exception | None = None
        self.consent_receipt = ConsentReceipt(
            version="2026-12-04", accepted_at=None
        )
        self.consent_error: Exception | None = None
        self.delete_audio_error: Exception | None = None
        self.delete_account_error: Exception | None = None

    def set_session_lost_callback(self, callback) -> None:
        self.session_lost_callback = callback

    async def initialize(self) -> Tokens | None:
        return self.tokens

    async def login(self, email: str, password: str) -> Tokens:
        self.calls.append(("login", email, password))
        if self.login_error:
            raise self.login_error
        self.tokens = Tokens(access="access", refresh="refresh", expires_in=900)
        return self.tokens

    async def register(self, email: str, password: str, name: str) -> User:
        self.calls.append(("register", email, name))
        if self.register_error:
            raise self.register_error
        self.me = Me(user=user(name), consent_version=self.me.consent_version)
        return self.me.user

    async def logout(self) -> None:
        self.calls.append(("logout", None, None))
        self.tokens = None

    async def get_me(self) -> Me:
        self.calls.append(("get_me", None, None))
        if self.me is None:
            raise AuthExpired("expired")
        return self.me

    async def patch_me(self, *, name=None, theme=None, idempotency_key=None) -> User:
        self.calls.append(("patch_me", name, theme))
        current = self.me.user
        self.me = Me(
            user=User(
                id=current.id,
                email=current.email,
                name=name if name is not None else current.name,
                theme=theme if theme is not None else current.theme,
            ),
            consent_version=self.me.consent_version,
        )
        return self.me.user

    async def delete_me(self, *, idempotency_key=None) -> Deletion:
        self.calls.append(("delete_me", idempotency_key, None))
        if self.delete_account_error:
            raise self.delete_account_error
        return Deletion(deletion_id="d-1", state="pending")

    async def accept_consent(self, version: str, *, idempotency_key=None):
        self.calls.append(("accept_consent", version, idempotency_key))
        if self.consent_error:
            raise self.consent_error
        self.me = Me(user=self.me.user, consent_version=version)
        return ConsentReceipt(version=version, accepted_at=None)

    async def get_catalog(self, level: str) -> Catalog:
        self.calls.append(("get_catalog", level, None))
        return self.catalog

    async def create_interview(self, **kwargs) -> Interview:
        self.calls.append(("create_interview", kwargs, None))
        if self.create_error:
            raise self.create_error
        self.created = interview(
            mode=kwargs.get("mode", "training"),
            question_count=kwargs.get("question_count", 1),
        )
        self.active = self.created
        self.current = self.created
        return self.created

    async def list_interviews(self, *, cursor=None, limit=20) -> InterviewPage:
        self.calls.append(("list_interviews", cursor, limit))
        return self.history

    async def get_active_interview(self) -> Interview | None:
        self.calls.append(("get_active_interview", None, None))
        return self.active

    async def get_interview(self, interview_id: str) -> Interview:
        self.calls.append(("get_interview", interview_id, None))
        if self.interview_errors:
            raise self.interview_errors.pop(0)
        if self.interview_sequence:
            if len(self.interview_sequence) > 1:
                return self.interview_sequence.pop(0)
            return self.interview_sequence[0]
        if self.current is not None:
            return self.current
        return interview(id=interview_id)

    async def finish_interview(self, interview_id: str, *, idempotency_key=None) -> Interview:
        self.calls.append(("finish_interview", interview_id, None))
        self.current = interview(id=interview_id, state="partial", item_state="evaluated", evaluation=True)
        self.active = None
        return self.current

    async def skip_item(self, item_id: str, *, idempotency_key=None) -> Interview:
        self.calls.append(("skip_item", item_id, None))
        self.current = interview(id="i-1", item_state="skipped")
        return self.current

    async def create_text_answer(self, item_id, kind, text, *, idempotency_key=None) -> Answer:
        self.calls.append(("create_text_answer", item_id, text))
        return answer()

    async def create_audio_answer(self, item_id, kind, file_path, *, idempotency_key=None) -> Answer:
        self.calls.append(("create_audio_answer", item_id, file_path))
        return answer(input_type="audio", state="transcribing", transcript=None)

    async def patch_answer(self, answer_id, text, *, idempotency_key=None) -> Answer:
        self.calls.append(("patch_answer", answer_id, text))
        return answer(id=answer_id, transcript=text)

    async def submit_answer(self, answer_id, *, idempotency_key=None) -> ActionResult:
        self.calls.append(("submit_answer", answer_id, None))
        state = "evaluation_pending" if self.created.mode == "training" else "decision_pending"
        return ActionResult(answer=answer(id=answer_id, state="submitted"), item_state=state)

    async def retry_answer(self, answer_id, *, idempotency_key=None) -> ActionResult:
        self.calls.append(("retry_answer", answer_id, None))
        return ActionResult(
            answer=answer(id=answer_id, state="submitted"),
            item_state="evaluation_pending",
        )

    async def get_answer(self, answer_id: str) -> Answer:
        return answer(id=answer_id, state="submitted")

    async def get_statistics(self) -> Statistics:
        self.calls.append(("get_statistics", None, None))
        return self.statistics

    async def delete_audio(self, *, idempotency_key=None) -> None:
        self.calls.append(("delete_audio", idempotency_key, None))
        if self.delete_audio_error:
            raise self.delete_audio_error

    async def health(self) -> bool:
        return True

    def reconfigure(self, base_url: str, ca_path: str) -> None:
        self.calls.append(("reconfigure", base_url, ca_path))


def make_app(tmp_path: Path, *, api: FakeApi | None = None, audio: FakeAudio | None = None):
    local = LocalStore(tmp_path / "appdata")
    local.initialize()
    api = api or FakeApi()
    audio = audio or FakeAudio(local)
    runtime = SimpleNamespace(
        api=api,
        local=local,
        audio=audio,
        ca_path=str(tmp_path / "ca.crt"),
        is_android=False,
        platform="macos",
    )
    page = FakePage()
    app = InterviewApp(page, runtime)
    app.refresh = lambda: setattr(page, "updates", page.updates + 1)
    # Тесты состояния не должны запускать фоновый polling с реальными задержками.
    app.start_polling = lambda: None
    return app, api, local, audio, page
