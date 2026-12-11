"""Экран согласия на обработку данных."""

from __future__ import annotations

import flet as ft

from .. import components as ui


def _bullet(icon, title: str, text: str) -> ft.Control:
    return ft.Row(
        [
            ft.Icon(icon, size=20, color=ft.Colors.PRIMARY),
            ft.Column(
                [
                    ft.Text(title, size=14, weight=ft.FontWeight.W_600),
                    ui.muted(text, size=12),
                ],
                spacing=1,
                expand=True,
            ),
        ],
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.START,
    )


def consent_screen(app) -> ft.Control:
    async def _accept(event=None) -> None:
        app.busy = True
        app.refresh()
        try:
            await app.accept_consent()
        finally:
            app.busy = False
            app.refresh()

    controls: list[ft.Control] = [
        ft.Icon(ft.Icons.PRIVACY_TIP, size=44, color=ft.Colors.PRIMARY),
        ft.Text(
            "Согласие на обработку данных",
            size=22,
            weight=ft.FontWeight.BOLD,
            text_align=ft.TextAlign.CENTER,
        ),
        ui.muted(
            "Для оценки ответов приложение отправляет текст в GigaChat. "
            "Без согласия оценка недоступна, но навигация остаётся свободной.",
            size=13,
        ),
        ui.card(
            ft.Column(
                [
                    _bullet(
                        ft.Icons.CLOUD_UPLOAD,
                        "Текст ответа",
                        "Передаётся в GigaChat через защищённое соединение для "
                        "формирования оценки по рубрике.",
                    ),
                    _bullet(
                        ft.Icons.LAPTOP_MAC,
                        "Аудио",
                        "Остаётся на Mac: распознавание выполняет локальный STT. "
                        "В GigaChat аудио не передаётся.",
                    ),
                    _bullet(
                        ft.Icons.BADGE,
                        "Версия согласия",
                        f"Текущая версия: {app.known_consent_version}. "
                        "Факт согласия сохраняется на backend и локально.",
                    ),
                    _bullet(
                        ft.Icons.SHIELD,
                        "Безопасность",
                        "Пароль не сохраняется. Токены хранятся в защищённом "
                        "хранилище Android; backup приложения отключён.",
                    ),
                ],
                spacing=14,
            )
        ),
        ui.primary_button(
            "Принимаю",
            _accept,
            key="consent_accept",
            icon=ft.Icons.CHECK,
            disabled=app.busy,
        ),
        ui.text_button(
            "Не сейчас",
            lambda _e: app.decline_consent(),
            key="consent_decline",
        ),
        ui.muted(
            "Отказ блокирует только оценку ответов. Историю, профиль и настройки "
            "можно использовать без согласия.",
            size=11,
        ),
    ]
    if app.busy:
        controls.insert(
            5,
            ft.Row(
                [ft.ProgressRing(width=20, height=20), ui.muted("Сохраняем…", size=12)],
                spacing=8,
            ),
        )
    return ft.Column(controls, spacing=14, scroll=ft.ScrollMode.AUTO, expand=True)
