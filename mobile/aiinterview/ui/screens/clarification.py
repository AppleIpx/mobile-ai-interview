"""Экран уточняющего вопроса."""

from __future__ import annotations

import flet as ft

from .. import components as ui
from .voice import voice_controls


def _input_toggle(app) -> ft.Control:
    def _changed(event) -> None:
        selected = event.control.selected
        if selected:
            app.input_mode = selected[0]
            app.refresh()

    return ft.SegmentedButton(
        key="clarification_input_mode",
        segments=[
            ft.Segment("text", label="Текст", icon=ft.Icons.KEYBOARD),
            ft.Segment("voice", label="Голос", icon=ft.Icons.MIC),
        ],
        selected=[app.input_mode],
        on_change=_changed,
    )


def _text_controls(app, item) -> list[ft.Control]:
    draft = app.draft(item.id, "clarification")
    initial = draft.text
    if not initial and item.clarification_answer is not None:
        if (
            item.clarification_answer.state == "transcript_ready"
            and item.clarification_answer.input_type == "text"
        ):
            initial = item.clarification_answer.transcript or ""
    field = ui.form_field(
        "Ответ на уточнение",
        key="clarification_text",
        value=initial,
        multiline=True,
        min_lines=5,
        max_lines=12,
        max_length=8000,
        on_change=lambda e: app.save_text_draft(
            item.id, "clarification", e.control.value
        ),
        hint="Ответьте на заданный уточняющий вопрос по существу.",
    )

    async def _send(event=None) -> None:
        text = field.value or ""
        app.busy = True
        app.refresh()
        try:
            await app.submit_text(item, "clarification", text)
        finally:
            app.busy = False
            app.refresh()

    controls: list[ft.Control] = [
        field,
        ui.primary_button(
            "Отправить уточнение",
            _send,
            key="clarification_submit",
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


def clarification_screen(app) -> ft.Control:
    route = app.current_route
    item_id = route.params.get("item_id")
    interview = app.current_interview
    item = app.item_by_id(item_id)
    if interview is None or item is None:
        return ui.empty_state(
            ft.Icons.INBOX,
            "Уточнение недоступно",
            "Вернитесь к активной сессии.",
            action=ui.primary_button(
                "На главную",
                lambda _e: app.replace_route("home"),
                key="clarification_home",
            ),
        )
    controls: list[ft.Control] = [
        ui.progress_header(interview, app.topic_title(interview)),
        ui.card(
            ft.Column(
                [
                    ui.muted("Основной вопрос", size=12),
                    ft.Text(
                        item.question,
                        size=15,
                        weight=ft.FontWeight.W_600,
                        selectable=True,
                    ),
                ],
                spacing=4,
            )
        ),
    ]
    main_answer = item.main_answer
    if main_answer is not None and main_answer.transcript:
        controls.append(
            ft.ExpansionTile(
                title=ft.Text(
                    "Ваш основной ответ", size=14, weight=ft.FontWeight.W_600
                ),
                controls=[
                    ft.Container(
                        content=ft.Text(
                            main_answer.transcript, size=13, selectable=True
                        ),
                        padding=12,
                    )
                ],
            )
        )
    controls.extend(
        [
            ui.card(
                ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Icon(ft.Icons.HELP_OUTLINE, color=ft.Colors.PRIMARY),
                                ft.Text(
                                    "Уточняющий вопрос",
                                    size=13,
                                    weight=ft.FontWeight.W_600,
                                    expand=True,
                                ),
                            ]
                        ),
                        ft.Text(
                            item.clarification or "Уточняющий вопрос не сформирован.",
                            key="clarification_question",
                            size=17,
                            weight=ft.FontWeight.W_600,
                            selectable=True,
                        ),
                        ui.muted(
                            "Балл уточнения не создаётся отдельно: основной ответ "
                            "оценивается по исходной рубрике.",
                            size=11,
                        ),
                    ],
                    spacing=8,
                ),
                key="clarification_card",
            ),
            _input_toggle(app),
        ]
    )
    if app.input_mode == "voice":
        controls.extend(voice_controls(app, item, "clarification", "clarification"))
    else:
        controls.extend(_text_controls(app, item))

    controls.append(
        ui.text_button(
            "Пропустить уточнение",
            lambda _e: _confirm_skip(app, item),
            key="clarification_skip",
            icon=ft.Icons.SKIP_NEXT,
        )
    )
    return ft.Column(controls, spacing=14, scroll=ft.ScrollMode.AUTO, expand=True)


def _confirm_skip(app, item) -> None:
    async def _skip() -> None:
        await app.skip_current_item(item, reason="clarification")

    app.confirm(
        "Пропустить уточнение?",
        "Основной ответ сразу уйдёт на оценку по исходной рубрике. "
        "Черновик уточнения будет отменён, а использованный лимит не вернётся.",
        _skip,
        confirm_label="Пропустить",
    )
