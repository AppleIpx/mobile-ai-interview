"""Отрисовка страницы, навигация и диалоги."""

from __future__ import annotations

import logging
import time
from typing import Any, Awaitable, Callable

import flet as ft

from ..errors import (
    ApiError,
)
from ..theme import apply_page_theme
from ..ui import components as ui
from ..ui.screens import (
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
from .state import Route

logger = logging.getLogger(__name__)

ROOT_TABS = {"home", "history", "statistics", "profile"}
TAB_ROUTES = ["home", "history", "statistics", "profile"]


class PageActions:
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
                        on_click=lambda _e: self.switch_tab("history"),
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
                    on_click=lambda _e: self.page.run_task(
                        self.submit_from_draft, name
                    ),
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
        return ui.nav_bar(TAB_ROUTES.index(name), self._on_nav_change)

    def _on_nav_change(self, event) -> None:
        index = event.control.selected_index
        if isinstance(index, int) and 0 <= index < len(TAB_ROUTES):
            self.switch_tab(TAB_ROUTES[index])

    def refresh(self) -> None:
        apply_page_theme(self.page, self.theme)
        try:
            self.page.appbar = self._build_appbar()
            self.page.navigation_bar = self._build_nav()
            content = self._build_screen()
            children: list[ft.Control] = []
            if self.offline:
                children.append(ui.offline_banner(lambda _e: self.retry_connection()))
            if (
                self.last_error is not None
                and self.current_route.name != "startup_error"
            ):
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
                                if self.retry_action is not None
                                and time.monotonic() >= self._retry_not_before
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
        except Exception as exc:
            logger.error(
                "Ошибка отрисовки экрана %s (%s)",
                self.current_route.name,
                type(exc).__name__,
            )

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
