"""Точка входа Flet-приложения AI Interview."""

from __future__ import annotations

import flet as ft

from aiinterview.app import InterviewApp
from aiinterview.config import ConfigError
from aiinterview.runtime import build_runtime
from aiinterview.ui import components as ui


async def main(page: ft.Page) -> None:
    is_android = page.platform == ft.PagePlatform.ANDROID
    try:
        runtime = await build_runtime(page, is_android=is_android)
    except ConfigError as exc:
        page.add(
            ft.SafeArea(
                content=ft.Container(
                    content=ft.Column(
                        [
                            ft.Text(
                                "Не удалось настроить защищённое соединение",
                                size=20,
                                weight=ft.FontWeight.BOLD,
                            ),
                            ui.error_banner(exc),
                            ft.Text(
                                "Выполните ./scripts/setup на Mac и пересоберите APK.",
                                size=13,
                            ),
                        ],
                        spacing=14,
                    ),
                    padding=16,
                )
            )
        )
        return
    app = InterviewApp(page, runtime)
    await app.start()


if __name__ == "__main__":
    ft.run(main)
