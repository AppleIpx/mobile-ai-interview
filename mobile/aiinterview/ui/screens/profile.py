"""Профиль и настройки."""

from __future__ import annotations

import flet as ft

from .. import components as ui


def _theme_control(app) -> ft.Control:
    def _changed(event) -> None:
        selected = event.control.selected
        if selected:
            app.page.run_task(app.set_theme, selected[0])

    return ft.SegmentedButton(
        key="profile_theme",
        segments=[
            ft.Segment("system", label="Системная"),
            ft.Segment("light", label="Светлая"),
            ft.Segment("dark", label="Тёмная"),
        ],
        selected=[app.theme],
        on_change=_changed,
    )


def backend_settings(app) -> ft.Control:
    draft = app.backend_url_draft
    status = ft.Container(
        content=ft.Text(
            app.connection_message, key="profile_connection_message", size=12
        ),
        visible=app.connection_message is not None,
        padding=10,
        border_radius=10,
        bgcolor=ft.Colors.with_opacity(0.06, ft.Colors.PRIMARY),
    )

    def _edited(event) -> None:
        app.edit_backend_url(event.control.value or "")
        if status.visible and app.connection_message is None:
            status.visible = False
            app.page.update()

    backend_field = ui.form_field(
        "Адрес backend (HTTPS)",
        key="profile_backend_url",
        value=app.backend_url if draft is None else draft,
        keyboard_type=ft.KeyboardType.URL,
        hint="https://192.168.0.103:18766",
        on_change=_edited,
    )

    async def _check_backend(_event) -> None:
        await app.check_backend(backend_field.value or "", app.backend_url_revision)

    async def _save_backend(_event) -> None:
        await app.save_backend_url(backend_field.value or "", app.backend_url_revision)

    controls = [
        ui.section_title("Backend"),
        backend_field,
        ft.Row(
            [
                ui.secondary_button(
                    "Проверить",
                    _check_backend,
                    key="profile_check_backend",
                    icon=ft.Icons.WIFI,
                    expand=True,
                ),
                ui.primary_button(
                    "Сохранить",
                    _save_backend,
                    key="profile_save_backend",
                    icon=ft.Icons.SAVE,
                    expand=True,
                ),
            ],
            spacing=8,
        ),
    ]
    if status.visible:
        controls.append(status)
    return ft.Column(controls, spacing=8)


def profile_screen(app) -> ft.Control:
    user = app.user
    controls: list[ft.Control] = [
        ui.section_title("Профиль"),
        ui.card(
            ft.Row(
                [
                    ft.Container(
                        content=ft.Text(
                            (user.name[:1] if user and user.name else "?").upper(),
                            size=22,
                            weight=ft.FontWeight.BOLD,
                            color=ft.Colors.ON_PRIMARY,
                        ),
                        width=56,
                        height=56,
                        border_radius=28,
                        bgcolor=ft.Colors.PRIMARY,
                        alignment=ft.Alignment.CENTER,
                    ),
                    ft.Column(
                        [
                            ft.Text(
                                user.name if user else "Пользователь",
                                size=17,
                                weight=ft.FontWeight.BOLD,
                            ),
                            ui.muted(user.email if user else "", size=12),
                        ],
                        spacing=2,
                        expand=True,
                    ),
                ],
                spacing=12,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )
        ),
    ]

    name_field = ui.form_field(
        "Имя",
        key="profile_name",
        value=user.name if user else "",
        max_length=100,
    )

    async def _save_name(event=None) -> None:
        await app.save_profile_name(name_field.value or "")

    controls.extend(
        [
            name_field,
            ui.primary_button(
                "Сохранить имя",
                _save_name,
                key="profile_save_name",
                icon=ft.Icons.CHECK,
            ),
            ui.section_title("Тема оформления"),
            _theme_control(app),
            backend_settings(app),
        ]
    )

    controls.extend(
        [
            ui.section_title("Согласие"),
            ui.card(
                ft.Column(
                    [
                        ft.Text(
                            (
                                f"Принято: {app.consent_version}"
                                if app.consent_version
                                else "Согласие не дано"
                            ),
                            size=14,
                            weight=ft.FontWeight.W_600,
                        ),
                        ui.muted(
                            "Текст ответа отправляется в GigaChat. Аудио остаётся "
                            "на Mac. Без согласия оценка недоступна.",
                            size=12,
                        ),
                        ui.text_button(
                            "Открыть согласие",
                            lambda _e: app.open_consent(return_route=app.current_route),
                            key="profile_consent",
                        ),
                    ],
                    spacing=8,
                )
            ),
            ui.section_title("Данные"),
            ui.secondary_button(
                "Удалить аудио",
                lambda _e: _confirm_delete_audio(app),
                key="profile_delete_audio",
                icon=ft.Icons.DELETE_SWEEP,
            ),
            ui.muted(
                "Удаляются только аудиофайлы на сервере и устройстве; "
                "тексты и оценки сохраняются.",
                size=11,
            ),
            ui.danger_button(
                "Удалить аккаунт",
                lambda _e: _confirm_delete_account(app),
                key="profile_delete_account",
                icon=ft.Icons.DELETE_FOREVER,
            ),
            ui.text_button(
                "Выйти",
                lambda _e: app.confirm_logout(),
                key="profile_logout",
                icon=ft.Icons.LOGOUT,
            ),
            ui.muted(
                "AI Interview 0.1.0 · локальный клиент, не для публичного Интернета.",
                size=10,
            ),
        ]
    )
    return ft.Column(controls, spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)


def _confirm_delete_audio(app) -> None:
    app.confirm(
        "Удалить аудио?",
        "Будут удалены аудиофайлы на сервере и на устройстве. "
        "Сохранённые транскрипты и оценки останутся.",
        app.delete_audio_files,
        confirm_label="Удалить",
    )


def _confirm_delete_account(app) -> None:
    app.confirm(
        "Удалить аккаунт?",
        "Аккаунт будет деактивирован, сессии отозваны, данные удаляются в течение "
        "24 часов. Это действие нельзя отменить.",
        app.delete_account,
        confirm_label="Удалить",
        danger=True,
    )
