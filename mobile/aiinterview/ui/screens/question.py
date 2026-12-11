"""Экран вопроса: текст или голос."""

from __future__ import annotations

import flet as ft

from ...flows import mode_label
from .. import components as ui
from .voice import voice_controls


def _input_toggle(app) -> ft.Control:
    def _changed(event) -> None:
        selected = event.control.selected
        if selected:
            app.input_mode = selected[0]
            app.refresh()

    return ft.SegmentedButton(
        key="question_input_mode",
        segments=[
            ft.Segment("text", label="Текст", icon=ft.Icons.KEYBOARD),
            ft.Segment("voice", label="Голос", icon=ft.Icons.MIC),
        ],
        selected=[app.input_mode],
        on_change=_changed,
    )


def _text_controls(app, item) -> list[ft.Control]:
    draft = app.draft(item.id, "main")
    initial = draft.text
    if not initial and item.main_answer is not None:
        if (
            item.main_answer.state == "transcript_ready"
            and item.main_answer.input_type == "text"
        ):
            initial = item.main_answer.transcript or ""
    field = ui.form_field(
        "Ваш ответ",
        key="question_text",
        value=initial,
        multiline=True,
        min_lines=6,
        max_lines=14,
        max_length=8000,
        on_change=lambda e: app.save_text_draft(item.id, "main", e.control.value),
        hint="Опишите ответ по существу: механизм, преимущества и ограничения.",
    )
    field.error = app.form_field_errors.get("text")

    async def _send(event=None) -> None:
        text = field.value or ""
        app.form_field_errors = {}
        app.busy = True
        app.refresh()
        try:
            await app.submit_text(item, "main", text)
        finally:
            app.busy = False
            app.refresh()

    controls: list[ft.Control] = [
        field,
        ft.Row(
            [
                ui.muted("1–8000 символов", size=11),
            ]
        ),
        ui.primary_button(
            "Отправить ответ",
            _send,
            key="question_send",
            icon=ft.Icons.SEND,
            disabled=app.busy,
        ),
    ]
    if app.busy:
        controls.append(
            ft.Row(
                [
                    ft.ProgressRing(width=20, height=20),
                    ui.muted("Отправляем…", size=12),
                ],
                spacing=8,
            )
        )
    return controls


def _voice_controls(app, item) -> list[ft.Control]:
    return voice_controls(app, item, "main", "question")


def question_screen(app) -> ft.Control:
    interview = app.current_interview
    route = app.current_route
    item_id = route.params.get("item_id")
    item = app.item_by_id(item_id) if item_id else None
    if item is None:
        item = app.current_item()
    if interview is None or item is None:
        return ui.empty_state(
            ft.Icons.INBOX,
            "Вопрос не найден",
            "Вернитесь на главную и продолжите активную сессию.",
            action=ui.primary_button(
                "На главную", lambda _e: app.replace_route("home"), key="question_home"
            ),
        )

    controls: list[ft.Control] = [
        ui.progress_header(interview, app.topic_title(interview)),
        ft.Container(height=2),
        ui.card(
            ft.Column(
                [
                    ft.Row(
                        [
                            ui.chip(
                                mode_label(interview.mode), color=ft.Colors.PRIMARY
                            ),
                            ui.chip(
                                f"Уточнений: {interview.clarifications_used}/3",
                                color=ft.Colors.ON_SURFACE_VARIANT,
                            ),
                        ]
                    ),
                    ft.Text(
                        item.question,
                        key="question_text_body",
                        size=18,
                        weight=ft.FontWeight.W_600,
                        selectable=True,
                    ),
                ],
                spacing=10,
            ),
            key="question_card",
        ),
        _input_toggle(app),
    ]
    if app.input_mode == "voice":
        controls.extend(_voice_controls(app, item))
    else:
        controls.extend(_text_controls(app, item))

    if item.main_answer is not None and item.main_answer.state == "transcript_ready":
        controls.append(
            ui.muted(
                "Черновик уже сохранён на сервере. Изменения отправятся при нажатии "
                "«Отправить ответ».",
                size=11,
            )
        )

    controls.append(
        ui.text_button(
            "Пропустить вопрос",
            lambda _e: _confirm_skip(app, item),
            key="question_skip",
            icon=ft.Icons.SKIP_NEXT,
        )
    )
    return ft.Column(controls, spacing=14, scroll=ft.ScrollMode.AUTO, expand=True)


def _confirm_skip(app, item) -> None:
    async def _skip() -> None:
        await app.skip_current_item(item, reason="main")

    app.confirm(
        "Пропустить вопрос?",
        "Пропуск нельзя отменить: вопрос не будет оценён, но останется в итоге "
        "как пропущенный.",
        _skip,
        confirm_label="Пропустить",
    )
