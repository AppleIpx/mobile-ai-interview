"""Результат ответа в режиме тренировки."""

from __future__ import annotations

import flet as ft

from .. import components as ui


def result_screen(app) -> ft.Control:
    interview = app.current_interview
    item_id = app.current_route.params.get("item_id")
    item = app.item_by_id(item_id) if item_id else app.current_item()
    if interview is None or item is None:
        return ui.empty_state(
            ft.Icons.INBOX,
            "Результат не найден",
            "Вернитесь на главную.",
            action=ui.primary_button(
                "На главную", lambda _e: app.replace_route("home"), key="result_home"
            ),
        )
    if interview.mode == "interview":
        return ft.Column(
            [
                ui.empty_state(
                    ft.Icons.LOCK,
                    "Оценка скрыта",
                    "В режиме собеседования детальная оценка открывается только "
                    "после завершения сессии.",
                ),
                ui.primary_button(
                    "К вопросу",
                    lambda _e: app.back(),
                    key="result_back_question",
                ),
            ],
            spacing=12,
        )
    evaluation = item.evaluation
    if evaluation is None:
        return ui.empty_state(
            ft.Icons.HOURGLASS_EMPTY,
            "Оценка ещё не готова",
            "Дождитесь завершения обработки ответа.",
            action=ui.primary_button(
                "Повторить ожидание",
                lambda _e: app.page.run_task(app.next_after_result),
                key="result_retry_wait",
            ),
        )
    controls: list[ft.Control] = [
        ui.progress_header(
            interview,
            app.topic_title(interview),
            question_number=next(
                (
                    index
                    for index, value in enumerate(interview.items, 1)
                    if value.id == item.id
                ),
                None,
            ),
        ),
        ui.evaluation_view(evaluation, show_reference=True),
        ft.Divider(),
    ]
    if interview.state != "active":
        controls.append(
            ui.primary_button(
                "К итогам сессии",
                lambda _e: app.replace_route("summary", interview_id=interview.id),
                key="result_summary",
                icon=ft.Icons.ASSESSMENT,
            )
        )
    else:
        controls.extend(
            [
                ui.primary_button(
                    "Следующий вопрос",
                    lambda _e: app.page.run_task(app.next_after_result),
                    key="result_next",
                    icon=ft.Icons.ARROW_FORWARD,
                ),
                ui.text_button(
                    "Завершить сессию",
                    lambda _e: app.confirm_finish(),
                    key="result_finish",
                    icon=ft.Icons.FLAG,
                ),
            ]
        )
    return ft.Column(controls, spacing=14, scroll=ft.ScrollMode.AUTO, expand=True)
