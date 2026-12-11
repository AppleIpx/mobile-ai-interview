"""Кнопки, карточки и поля ввода."""

from __future__ import annotations

import flet as ft

from ...theme import CARD_RADIUS, CONTROL_HEIGHT, FIELD_RADIUS


def card(
    content: ft.Control,
    *,
    key: str | None = None,
    padding: int = 16,
    on_click=None,
    bgcolor: str | None = None,
) -> ft.Container:
    return ft.Container(
        content=content,
        key=key,
        padding=padding,
        border_radius=CARD_RADIUS,
        bgcolor=bgcolor or ft.Colors.SURFACE_CONTAINER,
        border=ft.Border.all(1, ft.Colors.OUTLINE_VARIANT),
        on_click=on_click,
    )


def section_title(text: str, *, key: str | None = None) -> ft.Text:
    return ft.Text(
        text,
        key=key,
        theme_style=ft.TextThemeStyle.TITLE_MEDIUM,
        weight=ft.FontWeight.BOLD,
    )


def muted(text: str, *, key: str | None = None, size: int | None = None) -> ft.Text:
    return ft.Text(
        text,
        key=key,
        size=size,
        color=ft.Colors.ON_SURFACE_VARIANT,
    )


def primary_button(
    text: str,
    on_click,
    *,
    key: str | None = None,
    icon=None,
    disabled: bool = False,
    expand: bool = False,
) -> ft.FilledButton:
    return ft.FilledButton(
        text,
        key=key,
        icon=icon,
        disabled=disabled,
        expand=expand,
        height=CONTROL_HEIGHT,
        on_click=on_click,
        style=ft.ButtonStyle(
            shape=ft.RoundedRectangleBorder(radius=FIELD_RADIUS),
        ),
    )


def secondary_button(
    text: str,
    on_click=None,
    *,
    key: str | None = None,
    icon=None,
    disabled: bool = False,
    expand: bool = False,
) -> ft.OutlinedButton:
    return ft.OutlinedButton(
        text,
        key=key,
        icon=icon,
        disabled=disabled,
        expand=expand,
        height=CONTROL_HEIGHT,
        on_click=on_click,
        style=ft.ButtonStyle(
            shape=ft.RoundedRectangleBorder(radius=FIELD_RADIUS),
        ),
    )


def text_button(
    text: str,
    on_click=None,
    *,
    key: str | None = None,
    icon=None,
    disabled: bool = False,
    expand: bool = False,
) -> ft.TextButton:
    return ft.TextButton(
        text,
        key=key,
        icon=icon,
        disabled=disabled,
        expand=expand,
        height=CONTROL_HEIGHT,
        on_click=on_click,
    )


def danger_button(
    text: str,
    on_click=None,
    *,
    key: str | None = None,
    icon=None,
    disabled: bool = False,
    expand: bool = False,
) -> ft.FilledButton:
    return ft.FilledButton(
        text,
        key=key,
        icon=icon,
        disabled=disabled,
        expand=expand,
        height=CONTROL_HEIGHT,
        on_click=on_click,
        bgcolor=ft.Colors.ERROR_CONTAINER,
        color=ft.Colors.ON_ERROR_CONTAINER,
        style=ft.ButtonStyle(
            shape=ft.RoundedRectangleBorder(radius=FIELD_RADIUS),
        ),
    )


def form_field(
    label: str,
    *,
    key: str,
    value: str = "",
    password: bool = False,
    multiline: bool = False,
    min_lines: int | None = None,
    max_lines: int | None = None,
    max_length: int | None = None,
    keyboard_type=None,
    on_change=None,
    on_submit=None,
    autofocus: bool = False,
    hint: str | None = None,
    read_only: bool = False,
    counter: str | None = None,
) -> ft.TextField:
    return ft.TextField(
        key=key,
        label=label,
        hint_text=hint,
        value=value,
        password=password,
        can_reveal_password=password,
        multiline=multiline,
        min_lines=min_lines,
        max_lines=max_lines,
        max_length=max_length,
        keyboard_type=keyboard_type,
        on_change=on_change,
        on_submit=on_submit,
        autofocus=autofocus,
        read_only=read_only,
        counter=counter,
        filled=True,
        border_radius=FIELD_RADIUS,
        text_size=15,
        content_padding=14,
        border_color=ft.Colors.OUTLINE,
    )
