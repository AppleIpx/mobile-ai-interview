"""Статистика по завершённым сессиям."""

from __future__ import annotations

import flet as ft

from ...flows import format_datetime, format_percentage
from .. import components as ui


def _name(app, mapping: dict[str, str], identifier: str, fallback: str) -> str:
    return mapping.get(identifier) or fallback


def statistics_screen(app) -> ft.Control:
    if app.statistics is None and app.statistics_error is None:
        app.page.run_task(app.load_statistics)
        return ft.Column(
            [ui.loading_view("Считаем статистику…", key="statistics_loading")],
            expand=True,
        )
    controls: list[ft.Control] = [
        ft.Row(
            [
                ui.section_title("Статистика"),
                ft.Container(expand=True),
                ft.IconButton(
                    ft.Icons.REFRESH,
                    key="statistics_refresh",
                    tooltip="Обновить",
                    on_click=lambda _e: app.page.run_task(app.load_statistics),
                ),
            ]
        )
    ]
    if app.statistics_error is not None:
        controls.append(
            ui.error_banner(
                app.statistics_error,
                on_retry=lambda _e: app.page.run_task(app.load_statistics),
                key="statistics_error",
            )
        )
        return ft.Column(controls, spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)
    statistics = app.statistics
    if statistics is None:
        return ft.Column(controls, spacing=12, expand=True)
    if statistics.completed_interviews == 0 and not statistics.topics:
        controls.append(
            ui.empty_state(
                ft.Icons.INSIGHTS,
                "Статистики пока нет",
                "Завершите сессию с хотя бы одним оценённым ответом.",
                action=ui.primary_button(
                    "На главную",
                    lambda _e: app.replace_route("home"),
                    key="statistics_home",
                ),
                key="statistics_empty",
            )
        )
        return ft.Column(controls, spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)

    index = app.catalog_index
    specs = index.specializations if index else {}
    topics = index.topics if index else {}
    technologies = index.technologies if index else {}

    controls.append(
        ui.card(
            ft.Row(
                [
                    ft.Column(
                        [
                            ft.Text(
                                str(statistics.completed_interviews),
                                size=32,
                                weight=ft.FontWeight.BOLD,
                                color=ft.Colors.PRIMARY,
                            ),
                            ui.muted("завершённых сессий", size=12),
                        ],
                        spacing=0,
                    ),
                    ft.Container(expand=True),
                    ft.Icon(ft.Icons.INSIGHTS, size=42, color=ft.Colors.PRIMARY),
                ]
            ),
            key="statistics_summary",
        )
    )

    if statistics.series:
        controls.append(ui.section_title("Динамика"))
        for point in statistics.series[-20:]:
            controls.append(
                ui.card(
                    ft.Column(
                        [
                            ft.Row(
                                [
                                    ft.Text(
                                        format_datetime(point.completed_at),
                                        size=12,
                                        expand=True,
                                    ),
                                    ft.Text(
                                        format_percentage(point.percentage),
                                        size=14,
                                        weight=ft.FontWeight.BOLD,
                                        color=ft.Colors.PRIMARY,
                                    ),
                                ]
                            ),
                            ft.ProgressBar(
                                value=max(0.0, min(1.0, point.percentage / 100)),
                                height=8,
                                border_radius=4,
                            ),
                            ui.muted(
                                _name(
                                    app,
                                    specs,
                                    point.specialization_id,
                                    "Специальность",
                                ),
                                size=11,
                            ),
                        ],
                        spacing=6,
                    ),
                    padding=12,
                )
            )

    controls.append(ui.section_title("Темы"))
    if not statistics.topics:
        controls.append(ui.muted("Данных по темам пока нет.", size=13))
    else:
        for topic in statistics.topics:
            recs = [
                ft.Row(
                    [
                        ft.Icon(
                            ft.Icons.LIGHTBULB_OUTLINE, size=15, color=ft.Colors.ORANGE
                        ),
                        ft.Text(rec, size=12, expand=True),
                    ],
                    spacing=6,
                )
                for rec in topic.recommendations
            ]
            controls.append(
                ui.card(
                    ft.Column(
                        [
                            ft.Row(
                                [
                                    ft.Text(
                                        _name(app, topics, topic.topic_id, "Тема"),
                                        size=15,
                                        weight=ft.FontWeight.W_600,
                                        expand=True,
                                    ),
                                    ui.topic_status_chip(topic.status),
                                ]
                            ),
                            ft.Row(
                                [
                                    ft.Text(
                                        f"{topic.answers_count} ответов · "
                                        f"{format_percentage(topic.percentage)}",
                                        size=12,
                                        color=ft.Colors.ON_SURFACE_VARIANT,
                                        expand=True,
                                    ),
                                ]
                            ),
                            *recs,
                        ],
                        spacing=8,
                    ),
                    padding=12,
                )
            )

    controls.append(ui.section_title("Технологии"))
    if not statistics.technologies:
        controls.append(ui.muted("Данных по технологиям пока нет.", size=13))
    else:
        for technology in statistics.technologies:
            controls.append(
                ui.card(
                    ft.Row(
                        [
                            ft.Text(
                                _name(
                                    app,
                                    technologies,
                                    technology.technology_id,
                                    "Технология",
                                ),
                                size=14,
                                weight=ft.FontWeight.W_600,
                                expand=True,
                            ),
                            ui.muted(
                                f"{technology.answers_count} ответов",
                                size=12,
                            ),
                            ft.Text(
                                format_percentage(technology.percentage),
                                size=14,
                                weight=ft.FontWeight.BOLD,
                                color=ft.Colors.PRIMARY,
                            ),
                        ],
                        spacing=8,
                    ),
                    padding=12,
                )
            )
    return ft.Column(controls, spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)
