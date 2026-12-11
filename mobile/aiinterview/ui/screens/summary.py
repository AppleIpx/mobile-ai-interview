"""Итог сессии и детальный просмотр завершённой сессии."""

from __future__ import annotations

import flet as ft

from ...flows import (
    format_datetime,
    interview_state_label,
    level_label,
    mode_label,
)
from .. import components as ui


def _header(interview) -> ft.Control:
    return ft.Column(
        [
            ft.Row(
                [
                    ui.chip(mode_label(interview.mode), color=ft.Colors.PRIMARY),
                    ui.chip(level_label(interview.level)),
                    ui.state_chip(interview.state),
                ],
                spacing=6,
                wrap=True,
            ),
            ft.Text(
                " · ".join(
                    [item for item in [interview_state_label(interview.state)] if item]
                ),
                size=22,
                weight=ft.FontWeight.BOLD,
            ),
            ui.muted(
                f"Создана {format_datetime(interview.created_at)} · "
                f"Завершена {format_datetime(interview.completed_at)}",
                size=12,
            ),
        ],
        spacing=6,
    )


def summary_screen(app) -> ft.Control:
    interview_id = app.current_route.params.get("interview_id")
    interview = app.current_interview
    if interview_id and (interview is None or interview.id != interview_id):
        interview = None
    if interview is None and interview_id:
        if interview_id not in app._loading_interviews:
            app.page.run_task(app.load_interview_for_view, interview_id)
        return ui.loading_view("Загружаем итог сессии…", key="summary_loading")
    if interview is None:
        return ui.empty_state(
            ft.Icons.INBOX,
            "Итог недоступен",
            "Вернитесь на главную или откройте сессию из истории.",
            action=ui.primary_button(
                "На главную", lambda _e: app.replace_route("home"), key="summary_home"
            ),
        )
    if interview.state == "active":
        return ft.Column(
            [
                _header(interview),
                ui.empty_state(
                    ft.Icons.PLAY_CIRCLE_OUTLINE,
                    "Сессия ещё активна",
                    "Продолжите ответы или завершите сессию досрочно.",
                    action=ui.primary_button(
                        "Продолжить",
                        lambda _e: app.page.run_task(app.open_interview, interview),
                        key="summary_continue",
                    ),
                ),
            ],
            spacing=12,
        )
    controls: list[ft.Control] = [
        _header(interview),
        ui.summary_view(
            interview.summary
            or _empty_summary(),
            interview.state,
        ),
    ]
    if interview.summary is not None and interview.state != "cancelled":
        controls.append(
            ui.muted(
                "Процент считается по сумме баллов оценённых ответов, "
                "а не по всем вопросам сессии.",
                size=11,
            )
        )
    controls.append(ui.section_title("Вопросы"))
    for item in interview.ordered_items():
        controls.append(
            ui.item_row(
                item,
                show_evaluation=item.evaluation is not None,
            )
        )
    controls.extend(
        [
            ft.Divider(),
            ui.primary_button(
                "В историю",
                lambda _e: app.replace_route("history"),
                key="summary_to_history",
                icon=ft.Icons.HISTORY,
            ),
            ui.secondary_button(
                "Статистика",
                lambda _e: app.switch_tab("statistics"),
                key="summary_to_statistics",
                icon=ft.Icons.INSIGHTS,
            ),
            ui.text_button(
                "На главную",
                lambda _e: app.replace_route("home"),
                key="summary_home_button",
                icon=ft.Icons.HOME,
            ),
        ]
    )
    return ft.Column(controls, spacing=14, scroll=ft.ScrollMode.AUTO, expand=True)


def _empty_summary():
    from ...models import Summary

    return Summary()
