"""Общие элементы голосового ответа для вопроса и уточнения."""

from __future__ import annotations

import os

import flet as ft

from .. import components as ui


def voice_controls(app, item, kind: str, prefix: str) -> list[ft.Control]:
    draft = app.draft(item.id, kind)
    audio_path = draft.audio_path
    has_audio = bool(audio_path and os.path.isfile(audio_path))
    recording = app.audio.recording
    controls: list[ft.Control] = []

    if recording:
        controls.extend(
            [
                ft.Container(
                    content=ft.Column(
                        [
                            ft.Icon(
                                ft.Icons.GRAPHIC_EQ, size=40, color=ft.Colors.PRIMARY
                            ),
                            ft.Text(
                                f"{app.recording_seconds // 60:02d}:{app.recording_seconds % 60:02d}",
                                key=f"{prefix}_timer",
                                size=32,
                                weight=ft.FontWeight.BOLD,
                            ),
                            ui.muted("Идёт запись, максимум 180 секунд", size=12),
                        ],
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=6,
                    ),
                    padding=24,
                    border_radius=18,
                    bgcolor=ft.Colors.with_opacity(0.08, ft.Colors.PRIMARY),
                    alignment=ft.Alignment.CENTER,
                ),
                ft.Row(
                    [
                        ui.danger_button(
                            "Остановить",
                            lambda _e: app.page.run_task(app.stop_recording),
                            key=f"{prefix}_stop_record",
                            icon=ft.Icons.STOP,
                            expand=True,
                        ),
                        ui.text_button(
                            "Отменить",
                            lambda _e: app.page.run_task(app.cancel_recording),
                            key=f"{prefix}_cancel_record",
                        ),
                    ],
                    spacing=8,
                ),
            ]
        )
        return controls

    if has_audio:
        controls.extend(
            [
                ui.card(
                    ft.Column(
                        [
                            ft.Row(
                                [
                                    ft.Icon(
                                        ft.Icons.AUDIO_FILE, color=ft.Colors.PRIMARY
                                    ),
                                    ft.Text(
                                        "Запись готова к отправке",
                                        size=15,
                                        weight=ft.FontWeight.W_600,
                                        expand=True,
                                    ),
                                ]
                            ),
                            ui.muted(
                                "Прослушайте запись. После загрузки backend "
                                "распознает речь, и текст можно будет исправить.",
                                size=12,
                            ),
                            ft.Row(
                                [
                                    ui.secondary_button(
                                        "Прослушать",
                                        lambda _e: app.page.run_task(
                                            app.play_pending_audio, item.id, kind
                                        ),
                                        key=f"{prefix}_play",
                                        icon=ft.Icons.PLAY_ARROW,
                                        expand=True,
                                    ),
                                    ui.text_button(
                                        "Удалить",
                                        lambda _e: app.page.run_task(
                                            app.delete_pending_audio, item.id, kind
                                        ),
                                        key=f"{prefix}_delete_audio",
                                        icon=ft.Icons.DELETE,
                                        expand=True,
                                    ),
                                ],
                                spacing=8,
                            ),
                        ],
                        spacing=10,
                    ),
                    key=f"{prefix}_audio_ready",
                ),
                ft.Row(
                    [
                        ui.secondary_button(
                            "Перезаписать",
                            lambda _e: app.page.run_task(
                                app.start_recording, item.id, kind
                            ),
                            key=f"{prefix}_rerecord",
                            icon=ft.Icons.REFRESH,
                        ),
                        ui.primary_button(
                            "Загрузить и распознать",
                            lambda _e: app.page.run_task(
                                app.upload_pending_audio, item, kind
                            ),
                            key=f"{prefix}_upload",
                            icon=ft.Icons.UPLOAD_FILE,
                            disabled=app.busy,
                            expand=True,
                        ),
                    ],
                    spacing=8,
                ),
            ]
        )
        return controls

    error = app.audio_error()
    if error:
        controls.append(
            ui.card(
                ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Icon(ft.Icons.MIC_OFF, color=ft.Colors.ERROR),
                                ft.Text(
                                    "Микрофон недоступен",
                                    size=15,
                                    weight=ft.FontWeight.W_600,
                                ),
                            ],
                            spacing=8,
                        ),
                        ft.Text(error, size=13),
                        ft.Column(
                            [
                                ui.secondary_button(
                                    "Повторить разрешение",
                                    lambda _e: app.page.run_task(
                                        app.request_permission
                                    ),
                                    key=f"{prefix}_permission_retry",
                                ),
                                ui.text_button(
                                    "Ответить текстом",
                                    lambda _e: _switch_to_text(app),
                                    key=f"{prefix}_text_fallback",
                                ),
                            ],
                            spacing=6,
                        ),
                    ],
                    spacing=10,
                ),
                key=f"{prefix}_permission_error",
            )
        )
    else:
        controls.append(
            ft.Container(
                content=ft.Column(
                    [
                        ft.Icon(ft.Icons.MIC, size=40, color=ft.Colors.PRIMARY),
                        ft.Text(
                            "Запишите ответ голосом",
                            size=16,
                            weight=ft.FontWeight.BOLD,
                        ),
                        ui.muted(
                            "До 180 секунд и 20 МБ. Аудио остаётся на Mac; "
                            "после распознавания текст можно исправить.",
                            size=12,
                        ),
                        ui.primary_button(
                            "Начать запись",
                            lambda _e: app.page.run_task(
                                app.start_recording, item.id, kind
                            ),
                            key=f"{prefix}_record",
                            icon=ft.Icons.MIC,
                        ),
                    ],
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=10,
                ),
                padding=24,
                border_radius=18,
                bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.ON_SURFACE),
                alignment=ft.Alignment.CENTER,
            )
        )
    return controls


def _switch_to_text(app) -> None:
    app.input_mode = "text"
    app.refresh()
