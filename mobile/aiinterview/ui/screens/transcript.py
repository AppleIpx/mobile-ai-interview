"""Редактирование транскрипта после STT."""

from __future__ import annotations

import flet as ft

from .. import components as ui


def transcript_screen(app) -> ft.Control:
    route = app.current_route
    item_id = route.params.get("item_id")
    kind = route.params.get("kind", "main")
    interview = app.current_interview
    item = app.item_by_id(item_id)
    if interview is None or item is None:
        return ui.empty_state(
            ft.Icons.INBOX,
            "Транскрипт недоступен",
            "Вернитесь к активной сессии.",
            action=ui.primary_button(
                "На главную",
                lambda _e: app.replace_route("home"),
                key="transcript_home",
            ),
        )
    answer = item.answer_for(kind)
    if answer is None:
        return ui.empty_state(
            ft.Icons.HOURGLASS_EMPTY,
            "Транскрипт ещё не готов",
            "Вернитесь к вопросу и дождитесь обработки.",
        )

    draft = app.draft(item.id, kind)
    value = draft.text or answer.transcript or ""
    label = "Текст ответа" if kind == "main" else "Текст уточняющего ответа"
    field = ui.form_field(
        label,
        key="transcript_text",
        value=value,
        multiline=True,
        min_lines=7,
        max_lines=16,
        max_length=8000,
        on_change=lambda e: app.save_text_draft(item.id, kind, e.control.value),
        hint="Исправьте термины и опечатки распознавания перед оценкой.",
    )
    field.error = app.form_field_errors.get("text")

    async def _submit(event=None) -> None:
        text = field.value or ""
        app.form_field_errors = {}
        app.busy = True
        app.refresh()
        try:
            await app.submit_transcript(item, kind, text)
        finally:
            app.busy = False
            app.refresh()

    controls: list[ft.Control] = [
        ui.progress_header(interview, app.topic_title(interview)),
        ui.card(
            ft.Column(
                [
                    ui.muted("Вопрос", size=12),
                    ft.Text(
                        item.question,
                        size=16,
                        weight=ft.FontWeight.W_600,
                        selectable=True,
                    ),
                ],
                spacing=6,
            )
        ),
        ui.card(
            ft.Column(
                [
                    ft.Row(
                        [
                            ft.Icon(
                                ft.Icons.RECORD_VOICE_OVER, color=ft.Colors.PRIMARY
                            ),
                            ft.Text(
                                "Речь распознана",
                                size=15,
                                weight=ft.FontWeight.W_600,
                                expand=True,
                            ),
                            ui.chip(
                                "Аудио уже загружено",
                                color=ft.Colors.GREEN,
                            ),
                        ]
                    ),
                    ui.muted(
                        "Проверьте транскрипт. После отправки изменить его будет нельзя.",
                        size=12,
                    ),
                ],
                spacing=8,
            )
        ),
        field,
        ui.primary_button(
            "Отправить на оценку",
            _submit,
            key="transcript_submit",
            icon=ft.Icons.SEND,
            disabled=app.busy,
        ),
        ui.text_button(
            "Вернуться к вопросу",
            lambda _e: app.back(),
            key="transcript_back",
            icon=ft.Icons.ARROW_BACK,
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
    return ft.Column(controls, spacing=14, scroll=ft.ScrollMode.AUTO, expand=True)
