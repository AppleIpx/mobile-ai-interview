"""Единая тема приложения (светлая/тёмная/системная)."""

from __future__ import annotations

import flet as ft

SEED_COLOR = "#2F6F5E"
PAGE_PADDING = 16
CARD_RADIUS = 18
FIELD_RADIUS = 14
CONTROL_HEIGHT = 48


def light_theme() -> ft.Theme:
    return ft.Theme(
        color_scheme_seed=SEED_COLOR,
        use_material3=True,
    )


def dark_theme() -> ft.Theme:
    return ft.Theme(
        color_scheme_seed=SEED_COLOR,
        use_material3=True,
    )


def theme_mode(value: str) -> ft.ThemeMode:
    return {
        "light": ft.ThemeMode.LIGHT,
        "dark": ft.ThemeMode.DARK,
    }.get(value, ft.ThemeMode.SYSTEM)


def apply_page_theme(page: ft.Page, value: str) -> None:
    page.theme = light_theme()
    page.dark_theme = dark_theme()
    page.theme_mode = theme_mode(value)
    page.padding = 0
    page.spacing = 0
    page.title = "AI Interview"
