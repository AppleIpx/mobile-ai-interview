"""Экраны входа и регистрации."""

from __future__ import annotations

import flet as ft

from ...errors import ValidationError
from ...validators import validate_email, validate_name, validate_password
from .. import components as ui
from .profile import backend_settings


def _logo() -> ft.Control:
    return ft.Column(
        [
            ft.Container(
                content=ft.Icon(
                    ft.Icons.RECORD_VOICE_OVER, size=30, color=ft.Colors.ON_PRIMARY
                ),
                width=60,
                height=60,
                border_radius=20,
                bgcolor=ft.Colors.PRIMARY,
                alignment=ft.Alignment.CENTER,
            ),
            ft.Text("AI Interview", size=26, weight=ft.FontWeight.BOLD),
            ui.muted(
                "Тренируйте ответы и проходите собеседования с оценкой по четырём критериям.",
                size=13,
            ),
        ],
        spacing=8,
        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
    )


def login_screen(app) -> ft.Control:
    email = ui.form_field(
        "Email",
        key="login_email",
        value=app.auth_email,
        keyboard_type=ft.KeyboardType.EMAIL,
        autofocus=not app.auth_email,
        on_change=lambda e: setattr(app, "auth_email", e.control.value),
        hint="you@example.com",
    )
    password = ui.form_field(
        "Пароль",
        key="login_password",
        value=app.auth_password,
        password=True,
        on_change=lambda e: setattr(app, "auth_password", e.control.value),
        on_submit=lambda e: app.page.run_task(_submit_login, app),
    )
    email.error = app.form_field_errors.get("email")
    password.error = app.form_field_errors.get("password")

    async def _submit_login(target_app=app) -> None:
        target_app.form_field_errors = {}
        try:
            validate_email(target_app.auth_email)
            validate_password(target_app.auth_password, registration=False)
        except ValidationError as exc:
            target_app.form_field_errors = dict(exc.field_errors)
            target_app.set_error(exc)
            return
        target_app.busy = True
        target_app.refresh()
        try:
            await target_app.login(target_app.auth_email, target_app.auth_password)
        finally:
            target_app.busy = False
            target_app.auth_password = ""
            target_app.refresh()

    async def _continue(event=None) -> None:
        await _submit_login(app)

    def _to_register(event=None) -> None:
        app.form_field_errors = {}
        app.auth_password = ""
        app.replace_route("register")

    controls: list[ft.Control] = [
        _logo(),
        ft.Container(height=8),
        ui.section_title("Вход", key="login_title"),
        email,
        password,
        ft.Container(
            content=ui.primary_button(
                "Войти",
                _continue,
                key="login_submit",
                icon=ft.Icons.LOGIN,
                disabled=app.busy,
            )
        ),
        ft.Row(
            [
                ui.muted("Нет аккаунта?", size=13),
                ui.text_button(
                    "Зарегистрироваться",
                    _to_register,
                    key="login_register_link",
                ),
            ],
            alignment=ft.MainAxisAlignment.CENTER,
            spacing=0,
        ),
    ]
    controls.append(backend_settings(app))
    if app.busy:
        controls.insert(
            5,
            ft.Row(
                [ft.ProgressRing(width=20, height=20)],
                alignment=ft.MainAxisAlignment.CENTER,
            ),
        )
    return ft.Column(
        controls,
        spacing=14,
        scroll=ft.ScrollMode.AUTO,
        expand=True,
    )


def register_screen(app) -> ft.Control:
    name = ui.form_field(
        "Имя",
        key="register_name",
        value=app.auth_name,
        autofocus=True,
        on_change=lambda e: setattr(app, "auth_name", e.control.value),
    )
    email = ui.form_field(
        "Email",
        key="register_email",
        value=app.auth_email,
        keyboard_type=ft.KeyboardType.EMAIL,
        on_change=lambda e: setattr(app, "auth_email", e.control.value),
    )
    password = ui.form_field(
        "Пароль",
        key="register_password",
        value=app.auth_password,
        password=True,
        on_change=lambda e: setattr(app, "auth_password", e.control.value),
        on_submit=lambda e: app.page.run_task(_submit_register, app),
        hint="Не менее 8 символов",
    )
    name.error = app.form_field_errors.get("name")
    email.error = app.form_field_errors.get("email")
    password.error = app.form_field_errors.get("password")

    async def _submit_register(target_app=app) -> None:
        target_app.form_field_errors = {}
        try:
            clean_name = validate_name(target_app.auth_name)
            clean_email = validate_email(target_app.auth_email)
            clean_password = validate_password(
                target_app.auth_password, registration=True
            )
        except ValidationError as exc:
            target_app.form_field_errors = dict(exc.field_errors)
            target_app.set_error(exc)
            return
        target_app.busy = True
        target_app.refresh()
        try:
            await target_app.register(clean_name, clean_email, clean_password)
        finally:
            target_app.busy = False
            target_app.auth_password = ""
            target_app.refresh()

    async def _continue(event=None) -> None:
        await _submit_register(app)

    def _to_login(event=None) -> None:
        app.form_field_errors = {}
        app.auth_password = ""
        app.replace_route("login")

    controls: list[ft.Control] = [
        _logo(),
        ft.Container(height=8),
        ui.section_title("Регистрация", key="register_title"),
        name,
        email,
        password,
        ft.Container(
            content=ui.primary_button(
                "Создать аккаунт",
                _continue,
                key="register_submit",
                icon=ft.Icons.PERSON_ADD,
                disabled=app.busy,
            )
        ),
        ft.Row(
            [
                ui.muted("Уже есть аккаунт?", size=13),
                ui.text_button("Войти", _to_login, key="register_login_link"),
            ],
            alignment=ft.MainAxisAlignment.CENTER,
            spacing=0,
        ),
        ui.muted(
            "Пароль не сохраняется на устройстве. Токены хранятся только в "
            "защищённом хранилище Android.",
            size=11,
        ),
    ]
    controls.append(backend_settings(app))
    if app.busy:
        controls.insert(
            6,
            ft.Row(
                [ft.ProgressRing(width=20, height=20)],
                alignment=ft.MainAxisAlignment.CENTER,
            ),
        )
    return ft.Column(
        controls,
        spacing=14,
        scroll=ft.ScrollMode.AUTO,
        expand=True,
    )
