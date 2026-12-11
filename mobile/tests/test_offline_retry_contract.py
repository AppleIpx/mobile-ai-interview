import asyncio
import inspect
import pytest
import flet as ft
from fakes import make_app
from aiinterview.app import InterviewApp

@pytest.mark.asyncio
async def test_offline_retry_schedules_coroutine_and_recovers(tmp_path):
    app, api, *_ = make_app(tmp_path)
    app.offline = True
    scheduled = []
    def strict_run_task(handler, *args, **kwargs):
        if not inspect.iscoroutinefunction(handler):
            raise TypeError('handler must be a coroutine function')
        task = asyncio.create_task(handler(*args, **kwargs))
        scheduled.append(task)
        return task
    app.page.run_task = strict_run_task
    async def health():
        return None
    api.health = health
    app.refresh = InterviewApp.refresh.__get__(app)
    app._build_screen = lambda: ft.Text("test")
    app._build_appbar = lambda: None
    app._build_nav = lambda: None
    app.refresh()
    banner = app.page.controls[0].content.controls[0]
    assert banner.key == "offline_banner"
    assert "Нет соединения" in banner.content.controls[1].value
    retry = banner.content.controls[2]
    retry.on_click(None)
    # Повторное нажатие не создаёт второй фоновой задачи.
    retry.on_click(None)
    assert len(scheduled) == 1
    await scheduled[0]
    assert app.offline is False
