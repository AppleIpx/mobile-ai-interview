"""Главный экран."""

from __future__ import annotations

import flet as ft

from ...flows import format_datetime, mode_label, progress_counts
from .. import components as ui


def _quick_link(icon, title: str, subtitle: str, on_click, *, key: str) -> ft.Container:
    return ft.Container(
        key=key,
        content=ft.Row(
            [
                ft.Container(
                    content=ft.Icon(icon, size=20, color=ft.Colors.PRIMARY),
                    width=40,
                    height=40,
                    border_radius=12,
                    bgcolor=ft.Colors.with_opacity(0.10, ft.Colors.PRIMARY),
                    alignment=ft.Alignment.CENTER,
                ),
                ft.Column(
                    [
                        ft.Text(title, size=14, weight=ft.FontWeight.W_600),
                        ui.muted(subtitle, size=11),
                    ],
                    spacing=1,
                    expand=True,
                ),
                ft.Icon(
                    ft.Icons.CHEVRON_RIGHT, size=18, color=ft.Colors.ON_SURFACE_VARIANT
                ),
            ],
            spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        padding=12,
        border_radius=16,
        bgcolor=ft.Colors.SURFACE_CONTAINER,
        border=ft.Border.all(1, ft.Colors.OUTLINE_VARIANT),
        on_click=on_click,
    )


def home_screen(app) -> ft.Control:
    user = app.user
    name = user.name if user else ""
    controls: list[ft.Control] = [
        ft.Column(
            [
                ui.muted("С возвращением", size=13),
                ft.Text(name or "AI Interview", size=24, weight=ft.FontWeight.BOLD),
            ],
            spacing=2,
        ),
    ]

    if app.consent_version is None:
        controls.append(
            ui.card(
                ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Icon(ft.Icons.PRIVACY_TIP, color=ft.Colors.PRIMARY),
                                ft.Text(
                                    "Нужно согласие на обработку данных",
                                    size=15,
                                    weight=ft.FontWeight.W_600,
                                    expand=True,
                                ),
                            ]
                        ),
                        ui.muted(
                            "Текст ответа отправляется в GigaChat для оценки. "
                            "Аудио остаётся на Mac и не передаётся в облако.",
                            size=12,
                        ),
                        ui.primary_button(
                            "Прочитать и принять",
                            lambda _e: app.open_consent(return_route=app.current_route),
                            key="home_consent",
                        ),
                    ],
                    spacing=10,
                )
            )
        )

    active = app.active_interview
    if active is not None and active.state == "active":
        done, total = progress_counts(active)
        controls.append(
            ui.card(
                ft.Column(
                    [
                        ft.Row(
                            [
                                ui.chip("Активная сессия", color=ft.Colors.PRIMARY),
                                ui.chip(mode_label(active.mode)),
                            ],
                            spacing=6,
                        ),
                        ft.Text(
                            f"Вопрос {min(done + 1, total)} из {total}",
                            size=18,
                            weight=ft.FontWeight.BOLD,
                        ),
                        ui.muted(
                            f"Начата {format_datetime(active.created_at)} · "
                            f"уточнений: {active.clarifications_used}/3",
                            size=12,
                        ),
                        ui.primary_button(
                            "Продолжить",
                            lambda _e: app.page.run_task(app.open_interview, active),
                            key="home_continue",
                            icon=ft.Icons.PLAY_ARROW,
                        ),
                    ],
                    spacing=10,
                ),
                key="home_active_card",
            )
        )
    else:
        controls.append(
            ui.card(
                ft.Column(
                    [
                        ft.Text(
                            "Готовы потренироваться?",
                            size=18,
                            weight=ft.FontWeight.BOLD,
                        ),
                        ui.muted(
                            "Тренировка показывает оценку сразу. Собеседование "
                            "скрывает детали до завершения сессии.",
                            size=13,
                        ),
                        ft.Column(
                            [
                                ui.primary_button(
                                    "Тренировка",
                                    lambda _e: app.page.run_task(
                                        app.open_setup, "training"
                                    ),
                                    key="home_start_training",
                                    icon=ft.Icons.SCHOOL,
                                ),
                                ui.secondary_button(
                                    "Собеседование",
                                    lambda _e: app.page.run_task(
                                        app.open_setup, "interview"
                                    ),
                                    key="home_start_interview",
                                    icon=ft.Icons.WORK,
                                ),
                            ],
                            spacing=10,
                        ),
                    ],
                    spacing=12,
                ),
                key="home_start_card",
            )
        )

    controls.extend(
        [
            ui.section_title("Быстрые ссылки"),
            _quick_link(
                ft.Icons.HISTORY,
                "История",
                "Завершённые и активные сессии",
                lambda _e: app.switch_tab("history"),
                key="home_link_history",
            ),
            _quick_link(
                ft.Icons.INSIGHTS,
                "Статистика",
                "Динамика и слабые темы",
                lambda _e: app.switch_tab("statistics"),
                key="home_link_statistics",
            ),
            _quick_link(
                ft.Icons.PERSON,
                "Профиль и настройки",
                "Тема, адрес backend, согласие и данные",
                lambda _e: app.switch_tab("profile"),
                key="home_link_profile",
            ),
        ]
    )
    return ft.Column(
        controls,
        spacing=14,
        scroll=ft.ScrollMode.AUTO,
        expand=True,
    )
