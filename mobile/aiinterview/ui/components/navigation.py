"""Панели навигации и заголовки экранов."""

from __future__ import annotations

import flet as ft


def nav_bar(selected_index: int, on_change) -> ft.NavigationBar:
    return ft.NavigationBar(
        selected_index=selected_index,
        on_change=on_change,
        destinations=[
            ft.NavigationBarDestination(icon=ft.Icons.HOME, label="Главная"),
            ft.NavigationBarDestination(icon=ft.Icons.HISTORY, label="История"),
            ft.NavigationBarDestination(icon=ft.Icons.INSIGHTS, label="Статистика"),
            ft.NavigationBarDestination(icon=ft.Icons.PERSON, label="Профиль"),
        ],
    )


def app_bar(title: str, *, on_back=None, actions=None) -> ft.AppBar:
    return ft.AppBar(
        title=ft.Text(title, size=18, weight=ft.FontWeight.W_600),
        center_title=False,
        bgcolor=ft.Colors.SURFACE,
        leading=(
            ft.IconButton(
                ft.Icons.ARROW_BACK,
                key="appbar_back",
                tooltip="Назад",
                on_click=on_back,
            )
            if on_back is not None
            else None
        ),
        actions=actions or [],
    )
