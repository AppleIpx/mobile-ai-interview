"""Экран обработки ответа и polling."""

from __future__ import annotations

import flet as ft

from ...flows import mode_label
from .. import components as ui


def processing_screen(app) -> ft.Control:
    state = app.processing
    if state is None:
        return ui.loading_view("Подготовка…", key="processing_loading")
    controls: list[ft.Control] = [
        ui.card(
            ft.Column(
                [
                    ft.ProgressRing(width=52, height=52, stroke_width=4),
                    ft.Text(
                        state.message,
                        key="processing_state",
                        size=17,
                        weight=ft.FontWeight.W_600,
                        text_align=ft.TextAlign.CENTER,
                    ),
                    ui.muted(
                        "Состояние обновляется каждые 2 секунды. Ответ сохранён "
                        "на сервере — его можно не держать открытым.",
                        size=12,
                        key="processing_hint",
                    ),
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=12,
            ),
            key="processing_card",
        )
    ]
    interview = state.interview or app.current_interview
    item = app.item_by_id(state.item_id)
    if interview is not None:
        controls.append(
            ft.Row(
                [
                    ui.chip(mode_label(interview.mode), color=ft.Colors.PRIMARY),
                    ui.chip(f"Уточнений: {interview.clarifications_used}/3"),
                ],
                spacing=6,
            )
        )
    if item is not None:
        controls.append(
            ui.card(
                ft.Column(
                    [
                        ui.muted(f"Вопрос {item.ordinal}", size=12),
                        ft.Text(item.question, size=14, selectable=True),
                    ],
                    spacing=4,
                )
            )
        )
    if state.failed:
        controls.extend(
            [
                ft.Container(
                    content=ft.Text(
                        state.message,
                        key="processing_error",
                        size=13,
                        color=ft.Colors.ON_ERROR_CONTAINER,
                    ),
                    padding=12,
                    border_radius=12,
                    bgcolor=ft.Colors.ERROR_CONTAINER,
                ),
                ui.primary_button(
                    "Повторить",
                    lambda _e: app.page.run_task(app.retry_processing),
                    key="processing_retry",
                    icon=ft.Icons.REFRESH,
                ),
                ui.secondary_button(
                    "Завершить сессию",
                    lambda _e: app.confirm_finish(),
                    key="processing_finish",
                    icon=ft.Icons.FLAG,
                ),
                ui.muted(
                    "Повтор не создаёт новый ответ и не подменяет итог. "
                    "При завершении незавершённый вопрос получит статус ошибки.",
                    size=11,
                ),
            ]
        )
    else:
        controls.append(
            ui.text_button(
                "Свернуть и вернуться на главную",
                lambda _e: app.replace_route("home"),
                key="processing_home",
            )
        )
    return ft.Column(controls, spacing=14, scroll=ft.ScrollMode.AUTO, expand=True)
