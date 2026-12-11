"""Точка сборки Flet-приложения и его состояния."""

from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

import flet as ft

from .actions import ActionKeys
from .api import check_connection
from .config import (
    DEFAULT_CONSENT_VERSION,
    ConfigError,
    default_base_url,
    normalize_base_url,
)
from .controllers.answers import AnswerActions
from .controllers.connection import ConnectionActions
from .controllers.history import HistoryActions
from .controllers.interview import InterviewActions
from .controllers.presentation import PageActions
from .controllers.processing import ProcessingActions
from .controllers.profile import ProfileActions
from .controllers.recording import RecordingActions
from .controllers.session import SessionActions
from .controllers.setup import SetupActions
from .controllers.state import HistoryState
from .controllers.state import ProcessingState as ProcessingState
from .controllers.state import Route as Route
from .controllers.state import SetupState as SetupState
from .errors import (
    AppError,
)
from .models import (
    Catalog,
    CatalogIndex,
    Interview,
    Statistics,
    User,
)
from .runtime import Runtime
from .theme import apply_page_theme


class InterviewApp(
    PageActions,
    ConnectionActions,
    SessionActions,
    SetupActions,
    InterviewActions,
    ProcessingActions,
    RecordingActions,
    AnswerActions,
    HistoryActions,
    ProfileActions,
):
    """Общее состояние и действия, которыми пользуются экраны Flet."""

    def __init__(self, page: ft.Page, runtime: Runtime) -> None:
        self.page = page
        self.runtime = runtime
        self.api = runtime.api
        self.local = runtime.local
        self.audio = runtime.audio
        self.ca_path = runtime.ca_path

        self.user: User | None = None
        self.consent_version: str | None = None
        self.known_consent_version = DEFAULT_CONSENT_VERSION
        self.theme = self.local.settings.theme
        self.backend_url = self.local.settings.backend_url or default_base_url(
            runtime.is_android
        )
        self.backend_url_draft: str | None = None
        self.backend_url_revision = 0

        self.route_stack: list[Route] = [Route("startup")]
        self.offline = False
        self._connection_retry_task = None
        self.last_error: AppError | None = None
        self.retry_action: Callable[[], Awaitable[None]] | None = None
        self._retry_not_before = 0.0
        self.connection_message: str | None = None
        self.form_field_errors: dict[str, str] = {}
        self.busy = False
        self.auth_email = ""
        self.auth_password = ""
        self.auth_name = ""

        self.catalogs: dict[str, Catalog] = {}
        self.catalog_index: CatalogIndex | None = None

        self.setup = SetupState()
        self.history = HistoryState()
        self.statistics: Statistics | None = None
        self.statistics_error: AppError | None = None

        self.current_interview: Interview | None = None
        self.active_interview: Interview | None = None
        self.processing: ProcessingState | None = None
        self.polling_task = None
        self._poll_cancelled = False

        self.recording_task = None
        self._backgrounded = False
        self.recording_seconds = 0
        self.recording_key: tuple[str, str] | None = None
        self.input_mode = "text"

        self.after_consent: Callable[[], Awaitable[None]] | None = None
        self.consent_return: Route | None = None

        self.actions = ActionKeys(self.local)
        self._audio_lock = asyncio.Lock()
        self._auth_lock = asyncio.Lock()
        self._answer_inflight: set[tuple[str, str]] = set()
        self._answer_tasks: set[asyncio.Task] = set()
        self._session_tasks: dict[asyncio.Task, int] = {}
        self._session_generation = 0
        self._catalog_lock = asyncio.Lock()
        self._loading_interviews: set[str] = set()
        self._sleep = asyncio.sleep

    async def start(self) -> None:
        apply_page_theme(self.page, self.theme)
        self.page.on_app_lifecycle_state_change = self._on_lifecycle
        if hasattr(self.api, "set_session_lost_callback"):
            self.api.set_session_lost_callback(
                lambda: self.page.run_task(
                    self._handle_session_lost, self._session_generation
                )
            )
        self.refresh()
        await self.bootstrap()

    def _on_lifecycle(self, event) -> None:
        state = getattr(event, "state", None)
        if state in (ft.AppLifecycleState.PAUSE, ft.AppLifecycleState.HIDE):
            self._backgrounded = True
            self.page.run_task(self.stop_recording)
            return
        if state == ft.AppLifecycleState.RESUME:
            self._backgrounded = False
            self.page.run_task(self.reload_active)

    async def _probe_backend(
        self, url: str, revision: int | None
    ) -> tuple[int, str] | None:
        if revision is not None and revision != self.backend_url_revision:
            return None
        had_message = self.connection_message is not None
        self.edit_backend_url(url)
        self.backend_url_revision += 1
        attempt = self.backend_url_revision
        self.connection_message = None
        if had_message:
            self.refresh()
        try:
            normalized = normalize_base_url(url)
            await check_connection(normalized, self.ca_path)
        except (ConfigError, AppError) as exc:
            if attempt == self.backend_url_revision:
                self.connection_message = str(exc)
                self.refresh()
            return None
        if attempt != self.backend_url_revision:
            return None
        return attempt, normalized
