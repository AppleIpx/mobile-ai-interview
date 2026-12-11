"""Ошибки, ожидание, отсутствие данных и метки состояния."""

from __future__ import annotations

import flet as ft

from ...errors import AppError, NetworkError, RateLimited, TlsError
from ...flows import (
    INTERVIEW_STATE_LABELS,
    TOPIC_STATUS_LABELS,
    item_state_label,
)
from ...theme import CARD_RADIUS


def chip(
    text: str,
    *,
    key: str | None = None,
    color: str | None = None,
    bgcolor: str | None = None,
) -> ft.Container:
    return ft.Container(
        key=key,
        content=ft.Text(
            text,
            size=12,
            weight=ft.FontWeight.W_600,
            color=color or ft.Colors.ON_SURFACE,
        ),
        padding=ft.padding.Padding(left=10, right=10, top=5, bottom=5),
        border_radius=999,
        bgcolor=bgcolor or ft.Colors.with_opacity(0.10, color or ft.Colors.ON_SURFACE),
    )


def state_chip(state: str) -> ft.Container:
    palette = {
        "active": ft.Colors.PRIMARY,
        "completed": ft.Colors.GREEN,
        "partial": ft.Colors.ORANGE,
        "cancelled": ft.Colors.ERROR,
        "evaluated": ft.Colors.GREEN,
        "skipped": ft.Colors.ON_SURFACE_VARIANT,
        "failed": ft.Colors.ERROR,
        "awaiting_main": ft.Colors.PRIMARY,
        "awaiting_clarification": ft.Colors.PRIMARY,
        "main_processing": ft.Colors.PRIMARY,
        "decision_pending": ft.Colors.PRIMARY,
        "clarification_processing": ft.Colors.PRIMARY,
        "evaluation_pending": ft.Colors.PRIMARY,
    }
    label = INTERVIEW_STATE_LABELS.get(state) or item_state_label(state)
    return chip(label, color=palette.get(state, ft.Colors.ON_SURFACE_VARIANT))


def topic_status_chip(status: str) -> ft.Container:
    color = {
        "weak": ft.Colors.ERROR,
        "ok": ft.Colors.GREEN,
        "insufficient_data": ft.Colors.ON_SURFACE_VARIANT,
    }.get(status, ft.Colors.ON_SURFACE_VARIANT)
    return chip(TOPIC_STATUS_LABELS.get(status, status), color=color)


def error_banner(
    error: AppError, *, on_retry=None, key: str | None = None
) -> ft.Control:
    request_line = (
        ft.Text(
            f"request_id: {error.request_id}",
            size=11,
            selectable=True,
            color=ft.Colors.ON_ERROR_CONTAINER,
        )
        if error.request_id
        else None
    )
    icon = (
        ft.Icons.WIFI_OFF if isinstance(error, NetworkError) else ft.Icons.ERROR_OUTLINE
    )
    controls: list[ft.Control] = [
        ft.Row(
            [
                ft.Icon(icon, color=ft.Colors.ON_ERROR_CONTAINER, size=20),
                ft.Text(
                    str(error),
                    color=ft.Colors.ON_ERROR_CONTAINER,
                    expand=True,
                    size=14,
                ),
            ],
            spacing=8,
        )
    ]
    if request_line is not None:
        controls.append(request_line)
    if isinstance(error, TlsError):
        controls.append(
            ft.Text(
                "Проверьте, что установлен локальный CA проекта и адрес совпадает с сертификатом.",
                size=12,
                color=ft.Colors.ON_ERROR_CONTAINER,
            )
        )
    if isinstance(error, RateLimited) and error.retry_after:
        controls.append(
            ft.Text(
                f"Повторите через {error.retry_after} с.",
                size=12,
                color=ft.Colors.ON_ERROR_CONTAINER,
            )
        )
    if on_retry is not None:
        controls.append(
            ft.TextButton(
                "Повторить",
                icon=ft.Icons.REFRESH,
                on_click=on_retry,
                style=ft.ButtonStyle(color=ft.Colors.ON_ERROR_CONTAINER),
            )
        )
    return ft.Container(
        key=key,
        content=ft.Column(controls, spacing=6),
        padding=14,
        border_radius=CARD_RADIUS,
        bgcolor=ft.Colors.ERROR_CONTAINER,
    )


def offline_banner(on_refresh=None) -> ft.Container:
    return ft.Container(
        key="offline_banner",
        content=ft.Row(
            [
                ft.Icon(
                    ft.Icons.WIFI_OFF, size=20, color=ft.Colors.ON_TERTIARY_CONTAINER
                ),
                ft.Text(
                    "Нет соединения с сервером. Черновик сохранён локально.",
                    size=13,
                    color=ft.Colors.ON_TERTIARY_CONTAINER,
                    expand=True,
                ),
                ft.TextButton(
                    "Проверить",
                    key="offline_retry",
                    on_click=on_refresh,
                    style=ft.ButtonStyle(color=ft.Colors.ON_TERTIARY_CONTAINER),
                ),
            ],
            spacing=8,
        ),
        padding=ft.padding.Padding(left=14, right=6, top=6, bottom=6),
        bgcolor=ft.Colors.TERTIARY_CONTAINER,
    )


def empty_state(
    icon,
    title: str,
    subtitle: str,
    *,
    action=None,
    key: str | None = None,
) -> ft.Container:
    controls: list[ft.Control] = [
        ft.Icon(icon, size=44, color=ft.Colors.ON_SURFACE_VARIANT),
        ft.Text(
            title, size=18, weight=ft.FontWeight.BOLD, text_align=ft.TextAlign.CENTER
        ),
        ft.Text(
            subtitle,
            size=14,
            color=ft.Colors.ON_SURFACE_VARIANT,
            text_align=ft.TextAlign.CENTER,
        ),
    ]
    if action is not None:
        controls.append(action)
    return ft.Container(
        key=key,
        content=ft.Column(
            controls, spacing=10, horizontal_alignment=ft.CrossAxisAlignment.CENTER
        ),
        padding=32,
        alignment=ft.Alignment.CENTER,
    )


def loading_view(message: str = "Загрузка…", *, key: str | None = None) -> ft.Container:
    return ft.Container(
        key=key,
        content=ft.Column(
            [
                ft.ProgressRing(width=36, height=36, stroke_width=3),
                ft.Text(message, size=14, color=ft.Colors.ON_SURFACE_VARIANT),
            ],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=14,
        ),
        alignment=ft.Alignment.CENTER,
        padding=40,
    )
