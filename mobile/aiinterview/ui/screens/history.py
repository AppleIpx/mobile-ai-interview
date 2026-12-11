"""История интервью с курсорной пагинацией и фильтром состояний."""

from __future__ import annotations

import flet as ft

from ...flows import (
    format_datetime,
    format_percentage,
    mode_label,
)
from .. import components as ui

FILTER_OPTIONS = [
    ("all", "Все"),
    ("active", "Активные"),
    ("completed", "Завершённые"),
    ("partial", "Частичные"),
    ("cancelled", "Отменённые"),
]


def _card(app, interview) -> ft.Container:
    percentage = (
        interview.summary.percentage
        if interview.summary is not None
        else None
    )
    subtitle = (
        f"{mode_label(interview.mode)} · {interview.question_count} вопросов · "
        f"{format_datetime(interview.completed_at or interview.created_at)}"
    )
    controls: list[ft.Control] = [
        ft.Row(
            [
                ft.Text(
                    mode_label(interview.mode),
                    size=16,
                    weight=ft.FontWeight.BOLD,
                    expand=True,
                ),
                ui.state_chip(interview.state),
            ]
        ),
        ui.muted(subtitle, size=12),
    ]
    if percentage is not None:
        controls.append(
            ft.Row(
                [
                    ft.Text("Результат", size=13, expand=True),
                    ft.Text(
                        format_percentage(percentage),
                        size=16,
                        weight=ft.FontWeight.BOLD,
                        color=ft.Colors.PRIMARY,
                    ),
                ]
            )
        )
    row_buttons: list[ft.Control] = []
    if interview.state == "active":
        row_buttons.append(
            ui.primary_button(
                "Продолжить",
                lambda _e: app.page.run_task(app.open_history_item, interview),
                key=f"history_continue_{interview.id}",
                icon=ft.Icons.PLAY_ARROW,
            )
        )
    else:
        row_buttons.append(
            ui.text_button(
                "Открыть итог",
                lambda _e: app.page.run_task(app.open_history_item, interview),
                key=f"history_open_{interview.id}",
                icon=ft.Icons.CHEVRON_RIGHT,
            )
        )
    controls.append(ft.Row(row_buttons, alignment=ft.MainAxisAlignment.END))
    return ui.card(ft.Column(controls, spacing=8), key=f"history_item_{interview.id}")


def history_screen(app) -> ft.Control:
    state = app.history
    if not state.loaded and not state.loading and state.error is None:
        app.page.run_task(app.load_history, True)
    controls: list[ft.Control] = [
        ft.Row(
            [
                ui.section_title("История сессий"),
                ft.Container(expand=True),
                ft.IconButton(
                    ft.Icons.REFRESH,
                    key="history_refresh",
                    tooltip="Обновить",
                    on_click=lambda _e: app.page.run_task(app.load_history, True),
                ),
            ]
        ),
        ft.Dropdown(
            key="history_filter",
            label="Состояние",
            options=[
                ft.DropdownOption(key=key, text=text) for key, text in FILTER_OPTIONS
            ],
            value=state.state_filter,
            on_select=lambda e: app.set_history_filter(e.control.value or "all"),
            filled=True,
            border_radius=14,
        ),
    ]
    if state.loading:
        controls.append(ui.loading_view("Загружаем историю…", key="history_loading"))
        return ft.Column(controls, spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)
    if state.error is not None:
        controls.append(
            ui.error_banner(
                state.error,
                on_retry=lambda _e: app.page.run_task(app.load_history, True),
                key="history_error",
            )
        )
    items = state.filtered
    if not items:
        controls.append(
            ui.empty_state(
                ft.Icons.HISTORY,
                "Пока нет сессий",
                "Начните тренировку или собеседование на главном экране.",
                action=ui.primary_button(
                    "На главную",
                    lambda _e: app.replace_route("home"),
                    key="history_home",
                ),
                key="history_empty",
            )
        )
        return ft.Column(controls, spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)
    controls.extend(_card(app, interview) for interview in items)
    if state.next_cursor:
        controls.append(
            ui.secondary_button(
                "Показать ещё",
                lambda _e: app.page.run_task(app.load_more_history),
                key="history_load_more",
                disabled=state.loading_more,
            )
        )
    if state.loading_more:
        controls.append(ui.loading_view("Загружаем ещё…", key="history_loading_more"))
    return ft.Column(controls, spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)


def detail_screen(app) -> ft.Control:
    from .summary import summary_screen

    return summary_screen(app)
