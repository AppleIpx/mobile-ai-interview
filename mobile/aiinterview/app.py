"""Контроллер приложения: сессия, навигация, сценарии и состояния экранов."""

from __future__ import annotations

import asyncio
import time
from functools import wraps
from dataclasses import dataclass, field, replace
from typing import Any, Awaitable, Callable

import flet as ft

from .actions import ActionKeys
from .api import check_connection
from .config import (
    DEFAULT_CONSENT_VERSION,
    ConfigError,
    default_base_url,
    normalize_base_url,
)
from .errors import (
    ActiveInterviewExists,
    ApiError,
    AppError,
    AuthExpired,
    ConsentRequired,
    NetworkError,
    RateLimited,
    TlsError,
    ValidationError,
)
from .flows import (
    Flow,
    decide_item_flow,
    next_flow,
    processing_message,
    setup_available_count,
    validate_setup,
)
from .local_store import Draft
from .models import (
    Catalog,
    CatalogIndex,
    Interview,
    Item,
    Statistics,
    User,
)
from .runtime import Runtime
from .theme import apply_page_theme
from .ui import components as ui
from .ui.screens import (
    auth,
    clarification,
    consent,
    history,
    home,
    processing,
    profile,
    question,
    result,
    setup,
    statistics,
    summary,
    transcript,
)

ROOT_TABS = {"home", "history", "statistics", "profile"}
TAB_ROUTES = ["home", "history", "statistics", "profile"]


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


def _single_answer_action(method):
    @wraps(method)
    async def wrapped(self, item, kind, *args):
        if time.monotonic() < self._retry_not_before:
            return
        identity = (item.id, kind)
        if self.actions.peek(f"confirmed-submit:{item.id}:{kind}"):
            self.notify("Предыдущий ответ уже отправлен. Черновик сохранён.")
            return
        if identity in self._answer_inflight:
            return
        self._answer_inflight.add(identity)
        task = asyncio.current_task()
        if task is not None:
            self._answer_tasks.add(task)
        try:
            return await method(self, item, kind, *args)
        finally:
            self._answer_inflight.discard(identity)
            if task is not None:
                self._answer_tasks.discard(task)
    return wrapped


def _audio_serialized(method):
    @wraps(method)
    async def wrapped(self, *args, **kwargs):
        async with self._audio_lock:
            return await method(self, *args, **kwargs)
    return wrapped


def _session_task(method):
    @wraps(method)
    async def wrapped(self, *args, **kwargs):
        task = asyncio.current_task()
        generation = self._session_generation
        if task is not None:
            self._session_tasks[task] = self._session_tasks.get(task, 0) + 1
        try:
            return await method(self, *args, **kwargs)
        except asyncio.CancelledError:
            if generation != self._session_generation and task is not None and self._session_tasks.get(task) == 1:
                return None
            raise
        finally:
            if task is not None:
                count = self._session_tasks.get(task, 1) - 1
                if count:
                    self._session_tasks[task] = count
                else:
                    self._session_tasks.pop(task, None)
    return wrapped


def _auth_serialized(method):
    @wraps(method)
    async def wrapped(self, *args, **kwargs):
        async with self._auth_lock:
            return await method(self, *args, **kwargs)
    return wrapped


class InterviewApp:
    """Состояние и сценарии клиента. Экраны только строят элементы и зовут методы."""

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
        self.backend_url = (
            self.local.settings.backend_url or default_base_url(runtime.is_android)
        )
        self.backend_url_draft: str | None = None
        self.backend_url_revision = 0

        self.route_stack: list[Route] = [Route("startup")]
        self.offline = False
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

    # ------------------------------------------------------------------
    # lifecycle / render
    # ------------------------------------------------------------------
    async def start(self) -> None:
        apply_page_theme(self.page, self.theme)
        self.page.on_app_lifecycle_state_change = self._on_lifecycle
        if hasattr(self.api, "set_session_lost_callback"):
            self.api.set_session_lost_callback(
                lambda: self.page.run_task(self._handle_session_lost, self._session_generation)
            )
        self.refresh()
        await self.bootstrap()

    async def _invoke(self, factory: Callable[[], Awaitable[None]]) -> None:
        if time.monotonic() >= self._retry_not_before:
            await factory()

    @property
    def current_route(self) -> Route:
        return self.route_stack[-1]

    def _build_appbar(self) -> ft.AppBar | None:
        name = self.current_route.name
        if name in ("login", "register", "startup"):
            return None
        titles = {
            "home": "AI Interview",
            "history": "История",
            "statistics": "Статистика",
            "profile": "Профиль и настройки",
            "setup": "Новая сессия",
            "question": "Вопрос",
            "processing": "Обработка",
            "transcript": "Проверьте транскрипт",
            "clarification": "Уточнение",
            "result": "Результат ответа",
            "summary": "Итог сессии",
            "history_detail": "Результат сессии",
            "consent": "Согласие",
            "startup_error": "Ошибка запуска",
        }
        actions = []
        if name == "result":
            actions.append(
                ft.IconButton(
                    ft.Icons.ARROW_FORWARD,
                    key="result_next_top",
                    tooltip="Дальше",
                    on_click=lambda _e: self.page.run_task(self.next_after_result),
                )
            )
        if name == "summary":
            actions.extend(
                [
                    ft.IconButton(
                        ft.Icons.HISTORY,
                        key="summary_history_top",
                        tooltip="История",
                        on_click=lambda _e: self.replace_route("history"),
                    ),
                    ft.IconButton(
                        ft.Icons.INSIGHTS,
                        key="summary_statistics_top",
                        tooltip="Статистика",
                        on_click=lambda _e: self.switch_tab("statistics"),
                    ),
                ]
            )
        if name in ("question", "clarification"):
            actions.append(
                ft.IconButton(
                    ft.Icons.SEND,
                    key=f"{name}_send_top",
                    tooltip="Отправить ответ",
                    on_click=lambda _e: self.page.run_task(self.submit_from_draft, name),
                )
            )
            actions.append(
                ft.IconButton(
                    ft.Icons.FLAG,
                    key="question_finish",
                    tooltip="Завершить сессию",
                    on_click=lambda _e: self.confirm_finish(),
                )
            )
        if name in ("home", "history", "statistics", "profile"):
            if name == "profile":
                actions.append(
                    ft.IconButton(
                        ft.Icons.LOGOUT,
                        key="profile_logout_top",
                        tooltip="Выйти",
                        on_click=lambda _e: self.confirm_logout(),
                    )
                )
            return ft.AppBar(
                title=ft.Text(
                    titles.get(name, "AI Interview"),
                    size=18,
                    weight=ft.FontWeight.W_600,
                ),
                bgcolor=ft.Colors.SURFACE,
                actions=actions,
            )
        return ui.app_bar(
            titles.get(name, "AI Interview"),
            on_back=lambda _e: self.back(),
            actions=actions,
        )

    def _build_nav(self) -> ft.NavigationBar | None:
        name = self.current_route.name
        if name not in ROOT_TABS:
            return None
        try:
            index = TAB_ROUTES.index(name)
        except ValueError:
            index = 0
        return ui.nav_bar(index, lambda e: self._on_nav_change(e))

    def _on_nav_change(self, event) -> None:
        index = event.control.selected_index
        target = TAB_ROUTES[index]
        self.switch_tab(target)

    def refresh(self) -> None:
        apply_page_theme(self.page, self.theme)
        try:
            self.page.appbar = self._build_appbar()
            self.page.navigation_bar = self._build_nav()
            content = self._build_screen()
            children: list[ft.Control] = []
            if self.offline:
                children.append(ui.offline_banner(lambda _e: self.retry_connection()))
            if self.last_error is not None and self.current_route.name != "startup_error":
                children.append(
                    ft.Container(
                        content=ui.error_banner(
                            self.last_error,
                            on_retry=(
                                (
                                    lambda _e: self.page.run_task(
                                        self._invoke, self.retry_action
                                    )
                                )
                                if self.retry_action is not None and time.monotonic() >= self._retry_not_before
                                else None
                            ),
                            key="app_error",
                        ),
                        padding=ft.padding.Padding(left=16, right=16, top=8, bottom=0),
                    )
                )
            children.append(
                ft.Container(
                    content=content,
                    expand=True,
                    padding=ft.padding.Padding(left=16, right=16, top=8, bottom=8),
                )
            )
            self.page.controls.clear()
            self.page.add(
                ft.SafeArea(
                    content=ft.Column(children, spacing=0, expand=True),
                    expand=True,
                )
            )
            self.page.update()
        except Exception:  # noqa: BLE001 - UI не должен падать от ошибки рендера
            pass

    def _build_screen(self) -> ft.Control:
        name = self.current_route.name
        builders = {
            "login": auth.login_screen,
            "register": auth.register_screen,
            "startup": self._startup_screen,
            "startup_error": self._startup_error_screen,
            "home": home.home_screen,
            "setup": setup.setup_screen,
            "question": question.question_screen,
            "processing": processing.processing_screen,
            "transcript": transcript.transcript_screen,
            "clarification": clarification.clarification_screen,
            "result": result.result_screen,
            "summary": summary.summary_screen,
            "history": history.history_screen,
            "history_detail": history.detail_screen,
            "statistics": statistics.statistics_screen,
            "profile": profile.profile_screen,
            "consent": consent.consent_screen,
        }
        builder = builders.get(name, home.home_screen)
        return builder(self)

    def _startup_screen(self, _app=None) -> ft.Control:
        return ui.loading_view("Подключаемся к серверу…", key="startup_loading")

    def _startup_error_screen(self, _app=None) -> ft.Control:
        error = self.last_error or ApiError("Не удалось запустить приложение")
        return ft.Container(
            content=ft.Column(
                [
                    ui.empty_state(
                        ft.Icons.CLOUD_OFF,
                        "Нет соединения с backend",
                        "Проверьте сеть и адрес сервера, затем повторите.",
                        action=ui.primary_button(
                            "Повторить",
                            lambda _e: self.page.run_task(self.bootstrap),
                            key="startup_retry",
                        ),
                    ),
                    ui.error_banner(error, on_retry=None, key="startup_error_banner"),
                    profile.backend_settings(self),
                    ui.secondary_button(
                        "Назад ко входу",
                        lambda _e: self.replace_route("login"),
                        key="startup_to_login",
                    ),
                ],
                spacing=12,
            ),
            padding=16,
        )

    # ------------------------------------------------------------------
    # navigation
    # ------------------------------------------------------------------
    def _leaving_route(self, target: str) -> None:
        if target != "processing":
            self.cancel_polling()
        if target != "question":
            self.cancel_recording_if_any()

    def navigate(self, name: str, **params: Any) -> None:
        self._leaving_route(name)
        self.route_stack.append(Route(name, params))
        self.last_error = None
        self.retry_action = None
        self.refresh()

    def replace_route(self, name: str, **params: Any) -> None:
        self._leaving_route(name)
        self.route_stack = [Route(name, params)]
        self.last_error = None
        self.retry_action = None
        self.refresh()

    def back(self) -> None:
        self.cancel_polling()
        self.cancel_recording_if_any()
        if len(self.route_stack) > 1:
            self.route_stack.pop()
        else:
            self.route_stack = [Route("home")]
        self.last_error = None
        self.retry_action = None
        self.refresh()
        if self.current_route.name == "home":
            self.page.run_task(self.reload_active)

    def switch_tab(self, name: str) -> None:
        if name not in ROOT_TABS:
            return
        self.replace_route(name)
        if name == "home":
            self.page.run_task(self.reload_active)
        elif name == "history":
            self.page.run_task(self.load_history, True)
        elif name == "statistics":
            self.page.run_task(self.load_statistics)

    def retry_connection(self) -> None:
        self.page.run_task(self._retry_connection_async)

    async def _retry_connection_async(self) -> None:
        try:
            await self.api.health()
        except AppError as exc:
            self.set_error(exc)
            return
        self.offline = False
        self.last_error = None
        if self.current_route.name == "home":
            await self.reload_active()
        self.refresh()

    # ------------------------------------------------------------------
    # errors / session
    # ------------------------------------------------------------------
    def clear_error(self) -> None:
        self.last_error = None
        self.retry_action = None
        self.offline = False

    def set_error(
        self,
        error: AppError,
        *,
        retry: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        if isinstance(error, AuthExpired):
            self.page.run_task(self._handle_session_lost, self._session_generation)
            return
        self.last_error = error
        self.retry_action = retry
        if isinstance(error, RateLimited) and error.retry_after:
            self._retry_not_before = time.monotonic() + error.retry_after
            self.page.run_task(self._enable_retry_after, self._retry_not_before)
        else:
            self._retry_not_before = 0.0
        if isinstance(error, NetworkError):
            self.offline = True
        self.refresh()

    async def _enable_retry_after(self, deadline: float) -> None:
        await asyncio.sleep(max(0.0, deadline - time.monotonic()))
        if self._retry_not_before == deadline:
            self.refresh()

    def _invalidate_session(self) -> None:
        self._session_generation += 1
        if hasattr(self.api, "invalidate_session"):
            self.api.invalidate_session()
        current_task = asyncio.current_task()
        for task in tuple(self._session_tasks) + tuple(self._answer_tasks):
            if task is not current_task:
                task.cancel()

    async def _forget_tokens(self) -> None:
        if hasattr(self.api, "_save_tokens"):
            await self.api._save_tokens(None)
        elif hasattr(self.api, "tokens"):
            self.api.tokens = None

    async def _clear_session(self) -> None:
        self._invalidate_session()
        self.cancel_polling()
        if self.audio.recording:
            await self.cancel_recording()
        await self._forget_tokens()
        async with self._audio_lock:
            if self.audio.recording:
                await self.audio.cancel()
            self.local.clear_all_drafts()
            self.local.clear_all_audio()
        self.local.settings.accepted_consent_version = None
        self.local.save_settings()
        self.user = None
        self.consent_version = None
        self.history = HistoryState()
        self.catalogs.clear()
        self.catalog_index = None
        self.statistics = None
        self.statistics_error = None
        self.current_interview = None
        self.active_interview = None
        self.processing = None
        self.setup = SetupState()
        self.after_consent = None
        self.consent_return = None
        self.actions.clear_all()

    @_auth_serialized
    async def _handle_session_lost(self, expected_generation: int | None = None) -> None:
        await self._handle_session_lost_unlocked(expected_generation)

    async def _handle_session_lost_unlocked(self, expected_generation: int | None = None) -> None:
        if expected_generation is not None and expected_generation != self._session_generation:
            return
        await self._clear_session()
        self.route_stack = [Route("login")]
        self.last_error = AuthExpired("Сессия истекла. Войдите снова.")
        self.refresh()

    def _on_lifecycle(self, event) -> None:
        state = getattr(event, "state", None)
        if state in (ft.AppLifecycleState.PAUSE, ft.AppLifecycleState.HIDE):
            self._backgrounded = True
            self.page.run_task(self.stop_recording)
            return
        if state == ft.AppLifecycleState.RESUME:
            self._backgrounded = False
            self.page.run_task(self.reload_active)

    def _apply_me(self, me) -> None:
        self.user = me.user
        self.consent_version = me.consent_version
        theme = me.user.theme if me.user.theme in ("light", "dark", "system") else "system"
        self.theme = theme
        self.local.settings.theme = theme
        self.local.settings.backend_url = self.backend_url
        if me.consent_version:
            self.local.settings.accepted_consent_version = me.consent_version
        self.local.save_settings()

    @_session_task
    async def bootstrap(self) -> None:
        generation = self._session_generation
        self.route_stack = [Route("startup")]
        self.refresh()
        try:
            if hasattr(self.api, "initialize"):
                await self.api.initialize()
        except Exception:  # noqa: BLE001
            pass
        tokens = getattr(self.api, "tokens", None)
        if not tokens:
            self.replace_route("login")
            return
        try:
            me = await self.api.get_me()
        except AuthExpired:
            self.replace_route("login")
            return
        except (NetworkError, TlsError, ApiError) as exc:
            self.last_error = exc
            self.retry_action = self.bootstrap
            self.offline = isinstance(exc, NetworkError)
            self.route_stack = [Route("startup_error")]
            self.refresh()
            return
        if generation != self._session_generation:
            return
        self._apply_me(me)
        active = await self._find_active_interview()
        if generation != self._session_generation:
            return
        self.active_interview = active
        if active is not None:
            await self.open_interview(active)
        else:
            self.replace_route("home")

    async def _begin_authentication(self) -> None:
        self._invalidate_session()
        await self._forget_tokens()
        self.form_field_errors = {}

    async def _find_active_interview(self) -> Interview | None:
        try:
            return await self.api.get_active_interview()
        except (NetworkError, TlsError, ApiError):
            return None

    def _open_home_after_authentication(self) -> None:
        self.replace_route("home")
        if self.consent_version is None:
            self.open_consent(return_route=Route("home"), after=None, fresh=True)

    @_auth_serialized
    async def login(self, email: str, password: str) -> bool:
        await self._begin_authentication()
        generation = self._session_generation
        try:
            await self.api.login(email, password)
            me = await self.api.get_me()
        except ValidationError as exc:
            self.form_field_errors = dict(exc.field_errors)
            self.set_error(exc)
            return False
        except AppError as exc:
            self.set_error(exc)
            return False
        if generation != self._session_generation:
            return False
        self._apply_me(me)
        self.actions.clear_all()
        active = await self._find_active_interview()
        if generation != self._session_generation:
            return False
        self.active_interview = active
        if active is not None:
            await self.open_interview(active)
        else:
            self._open_home_after_authentication()
        return True

    @_auth_serialized
    async def register(self, name: str, email: str, password: str) -> bool:
        await self._begin_authentication()
        generation = self._session_generation
        try:
            await self.api.register(email, password, name)
            await self.api.login(email, password)
            me = await self.api.get_me()
        except ValidationError as exc:
            self.form_field_errors = dict(exc.field_errors)
            self.set_error(exc)
            return False
        except AppError as exc:
            self.set_error(exc)
            return False
        if generation != self._session_generation:
            return False
        self._apply_me(me)
        self.actions.clear_all()
        self._open_home_after_authentication()
        return True

    @_auth_serialized
    async def logout(self) -> None:
        revoked = False
        try:
            revoked = await self.api.logout()
        except Exception:  # noqa: BLE001
            pass
        await self._clear_session()
        self.backend_url_draft = None
        self.backend_url_revision += 1
        self.connection_message = None
        self.replace_route("login")
        self.notify("Выход выполнен, сессия на сервере отозвана." if revoked else "Выполнен локальный выход. Отзыв сессии на сервере не подтверждён.")

    @_auth_serialized
    async def delete_account(self) -> None:
        key = self.actions.get("delete_account")
        try:
            await self.api.delete_me(idempotency_key=key)
        except AppError as exc:
            self.set_error(exc)
            return
        await self._clear_session()
        self.route_stack = [Route("login")]
        self.last_error = None
        self.refresh()
        self.notify("Аккаунт деактивирован. Данные удаляются в течение 24 часов.")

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

    # ------------------------------------------------------------------
    # consent
    # ------------------------------------------------------------------
    def open_consent(
        self,
        *,
        return_route: Route | None = None,
        after: Callable[[], Awaitable[None]] | None = None,
        fresh: bool = False,
    ) -> None:
        self.consent_return = return_route or self.current_route
        self.after_consent = after
        self.navigate("consent")

    def guard_consent(self, action: Callable[[], Awaitable[None]]) -> bool:
        if self.consent_version is not None:
            return True
        self.open_consent(return_route=self.current_route, after=action)
        return False

    @_session_task
    async def accept_consent(self) -> bool:
        key = self.actions.get("consent")
        version = self.known_consent_version or DEFAULT_CONSENT_VERSION
        try:
            receipt = await self.api.accept_consent(version, idempotency_key=key)
        except ValidationError as exc:
            current = (exc.details or {}).get("consent_version")
            if current and current != version:
                self.known_consent_version = current
                try:
                    receipt = await self.api.accept_consent(
                        current, idempotency_key=self.actions.get("consent:current")
                    )
                except AppError as inner:
                    self.set_error(inner)
                    return False
            else:
                self.set_error(exc)
                return False
        except AppError as exc:
            self.set_error(exc)
            return False
        self.actions.clear("consent")
        self.actions.clear("consent:current")
        self.consent_version = receipt.version
        self.known_consent_version = receipt.version
        self.local.settings.accepted_consent_version = receipt.version
        self.local.save_settings()
        action = self.after_consent
        self.after_consent = None
        if action is not None:
            await action()
        else:
            target = self.consent_return or Route("home")
            self.replace_route(target.name, **target.params)
        return True

    def decline_consent(self) -> None:
        self.after_consent = None
        target = self.consent_return or Route("home")
        self.replace_route(target.name, **target.params)
        self.notify("Без согласия оценка ответов недоступна.")

    # ------------------------------------------------------------------
    # catalog / setup
    # ------------------------------------------------------------------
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
        valid_topics = {topic.id for topic in specialization.topics} if specialization else set()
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

    # ------------------------------------------------------------------
    # interview flow
    # ------------------------------------------------------------------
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
    async def _enter_flow(self, flow: Flow, interview: Interview, item: Item | None) -> None:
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
                ps.message = (
                    "Нет соединения. Продолжаем попытки; ответ не потерян."
                )
                if self.current_route.name == "processing":
                    self.refresh()
                elapsed += interval
                if elapsed >= deadline:
                    ps.failed = True
                    ps.action_retry = False
                    ps.message = "Не удалось получить результат. Проверьте сеть и повторите."
                    self.refresh()
                    return
                interval = min(15.0, interval + 2.0)
                await self._sleep(interval)
                continue
            except AuthExpired:
                return
            except AppError as exc:
                if isinstance(exc, RateLimited) or (exc.status_code is not None and 500 <= exc.status_code < 600):
                    delay = max(interval, float(exc.retry_after or 0)) if isinstance(exc, RateLimited) else interval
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
                ps.message = "Обработка занимает слишком много времени. Повторите позже."
                self.refresh()
                return
            await self._sleep(interval)
            interval = min(15.0, interval + 1.0) if elapsed > 30 else 2.0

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
            result = await self.api.retry_answer(
                answer.id, idempotency_key=key
            )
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

    # ------------------------------------------------------------------
    # drafts / audio
    # ------------------------------------------------------------------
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
                    raise ApiError("Результат загрузки неизвестен. Запись сохранена для повтора.")
                self.current_interview = fresh
            except AppError as exc:
                self.set_error(exc, retry=lambda: self.delete_pending_audio(item_id, kind))
                return
        await self.audio.discard(path)
        if path and Path(path).exists():
            self.set_error(ApiError("Не удалось удалить запись. Повторите попытку."), retry=lambda: self.delete_pending_audio(item_id, kind))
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

    # ------------------------------------------------------------------
    # answers / submit
    # ------------------------------------------------------------------
    def _consent_retry(self, action: Callable[[], Awaitable[None]], exc: ConsentRequired) -> None:
        self.known_consent_version = exc.version or self.known_consent_version
        self.open_consent(return_route=self.current_route, after=action)

    async def _recover_submitted_answer(self, answer, item, kind: str) -> bool:
        if not self.actions.peek(f"submit:{answer.id}"):
            return False
        current = await self.api.get_answer(answer.id)
        if current.state == "transcript_ready":
            return False
        if current.state != "submitted" or self.current_interview is None:
            raise ApiError("Не удалось подтвердить состояние отправленного ответа")
        fresh = await self.api.get_interview(self.current_interview.id)
        fresh_item = fresh.item(item.id)
        if fresh_item is None:
            raise ApiError("Не удалось подтвердить состояние вопроса")
        self.current_interview = fresh
        self.actions.clear(f"text:{item.id}:{kind}")
        self.actions.clear(f"patch:{answer.id}")
        self.actions.clear(f"submit:{answer.id}")
        self.clear_draft(item.id, kind)
        await self._enter_flow(decide_item_flow(fresh, fresh_item), fresh, fresh_item)
        return True

    def _confirm_legacy_answer(self, action: str, item: Item, kind: str, text: str) -> None:
        async def proceed() -> None:
            self.actions.clear(action)
            if item.answer_for(kind) is None:
                await self.submit_text(item, kind, text)
            else:
                await self.submit_transcript(item, kind, text)
        self.confirm("Продолжить с новым текстом?", "Исходный текст предыдущей операции недоступен. Сервер проверен; новый черновик сохранён.", proceed, confirm_label="Продолжить")

    async def _resolve_changed_answer(self, item: Item, kind: str, text: str):
        """Разрешить прежнюю операцию, сохранив изменённый черновик."""
        create = f"text:{item.id}:{kind}"
        answer = item.answer_for(kind)
        changed_create = self.actions.peek(create) and not self.actions.matches(create, text.encode())
        changed_patch = bool(answer and self.actions.peek(f"patch:{answer.id}") and
                             not self.actions.matches(f"patch:{answer.id}", text.encode()))
        changed_submit = bool(answer and self.actions.peek(f"submit:{answer.id}") and
                              not self.actions.matches(f"submit:{answer.id}", text.encode()))
        if not (changed_create or changed_patch or changed_submit):
            return item, False
        self.save_text_draft(item.id, kind, text)
        if self.current_interview is None:
            raise ApiError("Не удалось подтвердить предыдущий ответ")
        fresh = await self.api.get_interview(self.current_interview.id)
        fresh_item = fresh.item(item.id)
        if fresh_item is None:
            raise ApiError("Не удалось подтвердить состояние вопроса")
        self.current_interview = fresh
        item = fresh_item
        answer = item.answer_for(kind)
        if changed_create:
            old = self.actions.previous_body(create)
            if answer is None:
                if old is None:
                    self._confirm_legacy_answer(create, item, kind, text)
                    return item, True
                answer = await self.api.create_text_answer(
                    item.id, kind, old.decode("utf-8"), idempotency_key=self.actions.peek(create))
            if answer.state == "transcript_ready" and not self.actions.matches(create, (answer.transcript or "").encode()):
                raise ApiError("Состояние предыдущего ответа изменилось. Черновик сохранён.")
            self.actions.clear(create)
            item = replace(item, **({"main_answer": answer} if kind == "main" else {"clarification_answer": answer}))
        if answer is None:
            raise ApiError("Не удалось подтвердить предыдущий ответ")
        if answer.state == "submitted" and not self.actions.peek(f"submit:{answer.id}"):
            await self._enter_flow(decide_item_flow(fresh, item), fresh, item)
            self.notify("Предыдущий ответ отправлен. Изменённый текст сохранён в черновике.")
            return item, True
        patch = f"patch:{answer.id}"
        submit = f"submit:{answer.id}"
        if self.actions.peek(submit):
            current = await self.api.get_answer(answer.id)
            if current.state == "transcript_ready":
                self.actions.clear(submit)
                answer = current
                item = replace(item, **({"main_answer": current} if kind == "main" else {"clarification_answer": current}))
            elif current.state == "submitted":
                self.actions.get(f"confirmed-submit:{item.id}:{kind}")
                self.actions.clear(submit)
                self.actions.clear(patch)
                self.actions.clear(create)
                confirmed_item = replace(item, **({"main_answer": current} if kind == "main" else {"clarification_answer": current}))
                self.current_interview = replace(fresh, items=tuple(
                    confirmed_item if candidate.id == item.id else candidate
                    for candidate in fresh.items
                ))
                try:
                    updated = await self.api.get_interview(fresh.id)
                    updated_item = updated.item(item.id)
                    if updated_item and updated_item.answer_for(kind) and updated_item.answer_for(kind).state == "submitted":
                        self.current_interview = updated
                        await self._enter_flow(decide_item_flow(updated, updated_item), updated, updated_item)
                    else:
                        self._start_after_answer(confirmed_item, kind, "evaluation_pending")
                except AppError:
                    self._start_after_answer(confirmed_item, kind, "evaluation_pending")
                self.notify("Предыдущий ответ отправлен. Изменённый текст сохранён в черновике.")
                return confirmed_item, True
            else:
                raise ApiError("Не удалось подтвердить отправку. Черновик сохранён.")
        if self.actions.peek(patch) and not self.actions.matches(patch, text.encode()):
            current = await self.api.get_answer(answer.id)
            if current.state != "transcript_ready":
                raise ApiError("Предыдущий ответ уже изменил состояние. Черновик сохранён.")
            if not self.actions.matches(patch, (current.transcript or "").encode()):
                old = self.actions.previous_body(patch)
                if old is None:
                    self._confirm_legacy_answer(patch, item, kind, text)
                    return item, True
                current = await self.api.patch_answer(answer.id, old.decode("utf-8"),
                                                      idempotency_key=self.actions.peek(patch))
            self.actions.clear(patch)
            item = replace(item, **({"main_answer": current} if kind == "main" else {"clarification_answer": current}))
        return item, False

    @_single_answer_action
    async def submit_text(self, item: Item, kind: str, text: str) -> None:
        try:
            from .validators import validate_text

            validate_text(text)
        except ValidationError as exc:
            self.set_error(exc)
            return
        if not self.guard_consent(lambda: self.submit_text(item, kind, text)):
            return
        answer = None
        try:
            item, completed = await self._resolve_changed_answer(item, kind, text)
            if completed:
                return
            existing = item.answer_for(kind)
            if existing and self.actions.peek(f"submit:{existing.id}"):
                self.actions.bind(f"submit:{existing.id}", text.encode())
                if await self._recover_submitted_answer(existing, item, kind):
                    return
            action = f"text:{item.id}:{kind}"
            pending_patch = f"patch:{existing.id}" if existing else None
            if (self.actions.peek(action) or (pending_patch and self.actions.peek(pending_patch))) and self.current_interview is not None:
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
                if existing and existing.state == "transcript_ready" and existing.transcript != text and not (pending_patch and self.actions.peek(pending_patch)):
                    raise ApiError("Состояние ответа на сервере изменилось; обновите экран")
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
            if await self._recover_submitted_answer(answer, item, kind):
                return
            submit_key = self.actions.bind(f"submit:{answer.id}", text.encode())
            result = await self.api.submit_answer(
                answer.id, idempotency_key=submit_key
            )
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
            from .validators import validate_audio_file

            validate_audio_file(path)
        except ValidationError as exc:
            self.set_error(exc)
            return
        existing = item.answer_for(kind)
        pending = f"audio:{item.id}:{kind}"
        if self.actions.peek(pending) and self.current_interview is not None:
            try:
                self.actions.bind(pending, __import__("pathlib").Path(path).read_bytes())
                fresh = await self.api.get_interview(self.current_interview.id)
                fresh_item = fresh.item(item.id)
                if fresh_item is None:
                    raise ApiError("Не удалось подтвердить состояние ответа")
                self.current_interview = fresh
                item = fresh_item
                existing = item.answer_for(kind)
                if existing is not None and existing.state not in ("cancelled", "failed"):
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
            key = self.actions.bind(f"audio:{item.id}:{kind}", __import__("pathlib").Path(path).read_bytes())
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

    @_single_answer_action
    async def submit_transcript(self, item: Item, kind: str, text: str) -> None:
        try:
            from .validators import validate_text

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
            item, completed = await self._resolve_changed_answer(item, kind, text)
            if completed:
                return
            answer = item.answer_for(kind)
            if answer is None:
                raise ApiError("Ответ не найден")
            if self.actions.peek(f"submit:{answer.id}"):
                self.actions.bind(f"submit:{answer.id}", text.encode())
                if await self._recover_submitted_answer(answer, item, kind):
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
                    await self._enter_flow(decide_item_flow(fresh, fresh_item), fresh, fresh_item)
                    return
            if text != (answer.transcript or ""):
                patch_key = self.actions.bind(f"patch:{answer.id}", text.encode())
                answer = await self.api.patch_answer(
                    answer.id, text, idempotency_key=patch_key
                )
            if await self._recover_submitted_answer(answer, item, kind):
                return
            submit_key = self.actions.bind(f"submit:{answer.id}", text.encode())
            result = await self.api.submit_answer(
                answer.id, idempotency_key=submit_key
            )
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

    @_session_task
    async def skip_current_item(self, item: Item, *, reason: str = "main") -> None:
        if item.state == "awaiting_clarification":
            if not self.guard_consent(lambda: self.skip_current_item(item, reason=reason)):
                return
        key = self.actions.get(f"skip:{item.id}")
        try:
            interview = await self.api.skip_item(item.id, idempotency_key=key)
        except ConsentRequired as exc:
            self._consent_retry(lambda: self.skip_current_item(item, reason=reason), exc)
            return
        except AppError as exc:
            self.set_error(exc, retry=lambda: self.skip_current_item(item, reason=reason))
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

    def confirm_logout(self) -> None:
        self.confirm(
            "Выйти?",
            "Токены будут удалены с устройства, незавершённые локальные "
            "черновики и аудио будут очищены.",
            self.logout,
            confirm_label="Выйти",
        )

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

    # ------------------------------------------------------------------
    # history / statistics / profile
    # ------------------------------------------------------------------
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

    @_session_task
    async def save_profile_name(self, name: str) -> bool:
        from .validators import validate_name

        try:
            clean = validate_name(name)
        except ValidationError as exc:
            self.set_error(exc)
            return False
        key = self.actions.get("profile:name")
        try:
            user = await self.api.patch_me(name=clean, idempotency_key=key)
        except AppError as exc:
            self.set_error(exc, retry=lambda: self.save_profile_name(name))
            return False
        self.actions.clear("profile:name")
        self.user = user
        self.clear_error()
        self.refresh()
        self.notify("Имя сохранено.")
        return True

    @_session_task
    async def set_theme(self, value: str) -> None:
        if value not in ("light", "dark", "system") or value == self.theme:
            return
        previous = self.theme
        key = self.actions.get("profile:theme")
        try:
            user = await self.api.patch_me(theme=value, idempotency_key=key)
        except AppError as exc:
            self.theme = previous
            self.set_error(exc, retry=lambda: self.set_theme(value))
            return
        self.actions.clear("profile:theme")
        self.user = user
        self.theme = value
        self.local.settings.theme = value
        self.local.save_settings()
        self.clear_error()
        self.refresh()

    def edit_backend_url(self, url: str) -> None:
        previous = self.backend_url if self.backend_url_draft is None else self.backend_url_draft
        if url != previous:
            self.backend_url_draft = url
            self.backend_url_revision += 1
            self.connection_message = None

    async def _probe_backend(self, url: str, revision: int | None) -> tuple[int, str] | None:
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

    async def check_backend(self, url: str, revision: int | None = None) -> bool:
        probe = await self._probe_backend(url, revision)
        if probe is None:
            return False
        self.connection_message = "Соединение установлено."
        self.refresh()
        return True

    @_auth_serialized
    async def save_backend_url(self, url: str, revision: int | None = None) -> bool:
        probe = await self._probe_backend(url, revision)
        if probe is None:
            return False
        attempt, normalized = probe
        if normalized != normalize_base_url(self.backend_url):
            await self._clear_session()
            self.route_stack = [Route("login")]
        if attempt == self.backend_url_revision:
            self.backend_url_draft = None
        self.backend_url = normalized
        self.local.settings.backend_url = normalized
        self.local.save_settings()
        if hasattr(self.api, "reconfigure"):
            self.api.reconfigure(normalized, self.ca_path)
        message = "Адрес сохранён, соединение установлено."
        if self.user is not None:
            try:
                me = await self.api.get_me()
            except AuthExpired:
                await self._handle_session_lost_unlocked()
                return False
            except AppError as exc:
                message = f"Адрес сохранён, но профиль не загрузился: {exc}"
            else:
                self._apply_me(me)
                self.clear_error()
        if attempt == self.backend_url_revision:
            self.connection_message = message
        self.refresh()
        return True

    @_session_task
    async def delete_audio_files(self) -> None:
        key = self.actions.get("delete_audio")
        try:
            await self.api.delete_audio(idempotency_key=key)
        except AppError as exc:
            self.set_error(exc, retry=self.delete_audio_files)
            return
        self.actions.clear("delete_audio")
        if self.audio.recording:
            await self.cancel_recording()
        async with self._audio_lock:
            self.local.clear_all_audio()
            self.local.prune_missing_audio_refs()
        self.clear_error()
        self.refresh()
        self.notify("Очистка аудио запущена. Текст и оценки сохраняются.")

    # ------------------------------------------------------------------
    # small ui helpers
    # ------------------------------------------------------------------
    def notify(self, text: str) -> None:
        try:
            self.page.show_dialog(ft.SnackBar(ft.Text(text)))
        except Exception:  # noqa: BLE001
            pass

    def confirm(
        self,
        title: str,
        message: str,
        on_confirm: Callable[[], Awaitable[None]],
        *,
        confirm_label: str = "Подтвердить",
        danger: bool = False,
    ) -> None:
        async def _run(_event=None) -> None:
            try:
                self.page.pop_dialog()
            except Exception:  # noqa: BLE001
                pass
            await on_confirm()

        def _cancel(_event=None) -> None:
            try:
                self.page.pop_dialog()
            except Exception:  # noqa: BLE001
                pass

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(title),
            content=ft.Text(message),
            actions=[
                ui.text_button("Отмена", _cancel, key="confirm_cancel"),
                ft.TextButton(
                    confirm_label,
                    key="confirm_ok",
                    on_click=_run,
                    style=ft.ButtonStyle(
                        color=ft.Colors.ERROR if danger else ft.Colors.PRIMARY
                    ),
                ),
            ],
        )
        try:
            self.page.show_dialog(dialog)
        except Exception:  # noqa: BLE001
            pass

    def summary_for(self, interview_id: str | None) -> Interview | None:
        if interview_id and self.current_interview and self.current_interview.id == interview_id:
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
        if self.current_interview is not None and self.current_interview.id == interview_id:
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
