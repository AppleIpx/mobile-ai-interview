"""UI-тесты через flet.testing.

Запускаются только с provisioned Flutter test host:
    FLET_TEST_DEVICE_MODE=0 FLET_TEST_FLUTTER_APP_DIR=... pytest -m ui
Обычный pytest исключает их маркером `ui`.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from types import SimpleNamespace

import flet as ft
import pytest

try:
    import flet.testing as ftt

    _HAS_TESTING = True
except ImportError:  # unit-окружение без flet[test]
    ftt = None
    _HAS_TESTING = False

from aiinterview.app import InterviewApp, Route
from aiinterview.errors import NetworkError
from aiinterview.local_store import LocalStore
from aiinterview.models import Me, Tokens
from fakes import FakeApi, FakeAudio, interview, user

pytestmark = [
    pytest.mark.ui,
    pytest.mark.skipif(not _HAS_TESTING, reason="flet[test] не установлен"),
]

CURRENT_APP: InterviewApp | None = None


def _runtime(local: LocalStore, api: FakeApi, audio: FakeAudio):
    return SimpleNamespace(
        api=api,
        local=local,
        audio=audio,
        ca_path="/tmp/ca.crt",
        is_android=False,
        platform="macos",
    )


def _new_app(page: ft.Page, api: FakeApi, configure=None) -> InterviewApp:
    local = LocalStore(Path(tempfile.mkdtemp(prefix="aiinterview-ui-")) / "data")
    local.initialize()
    audio = FakeAudio(local)
    app = InterviewApp(page, _runtime(local, api, audio))
    if configure is not None:
        configure(app, api, audio)
    return app


async def _start(page: ft.Page, api: FakeApi, configure=None) -> None:
    global CURRENT_APP
    app = _new_app(page, api, configure)
    await app.start()
    if configure is not None:
        configure(app, api, app.runtime.audio)
        app.refresh()
    CURRENT_APP = app


async def login_main(page: ft.Page) -> None:
    api = FakeApi()
    api.tokens = None
    api.me = Me(user=user(), consent_version=api.consent_receipt.version)
    await _start(page, api)


async def home_main(page: ft.Page) -> None:
    api = FakeApi()
    api.tokens = Tokens(access="a", refresh="r")
    api.me = Me(user=user(), consent_version="2026-12-04")
    api.active = None
    await _start(page, api)


async def result_main(page: ft.Page) -> None:
    api = FakeApi()
    api.tokens = Tokens(access="a", refresh="r")
    api.me = Me(user=user(), consent_version="2026-12-04")

    def configure(app, _api, _audio):
        current = interview(item_state="evaluated", evaluation=True)
        app.current_interview = current
        app.consent_version = "2026-12-04"
        app.route_stack = [
            Route("result", {"item_id": current.items[0].id})
        ]

    await _start(page, api, configure)


async def interview_hidden_main(page: ft.Page) -> None:
    api = FakeApi()
    api.tokens = Tokens(access="a", refresh="r")
    api.me = Me(user=user(), consent_version="2026-12-04")

    def configure(app, _api, _audio):
        current = interview(mode="interview", item_state="evaluated")
        app.current_interview = current
        app.route_stack = [Route("result", {"item_id": current.items[0].id})]

    await _start(page, api, configure)


async def partial_summary_main(page: ft.Page) -> None:
    api = FakeApi()
    api.tokens = Tokens(access="a", refresh="r")
    api.me = Me(user=user(), consent_version="2026-12-04")

    def configure(app, _api, _audio):
        current = interview(state="partial", item_state="evaluated", evaluation=True)
        app.current_interview = current
        app.route_stack = [Route("summary", {"interview_id": current.id})]

    await _start(page, api, configure)


async def offline_main(page: ft.Page) -> None:
    api = FakeApi()
    api.tokens = Tokens(access="a", refresh="r")
    api.me = Me(user=user(), consent_version="2026-12-04")

    def configure(app, _api, _audio):
        app.last_error = NetworkError("Нет сети")
        app.offline = True

    await _start(page, api, configure)


async def voice_denied_main(page: ft.Page) -> None:
    api = FakeApi()
    api.tokens = Tokens(access="a", refresh="r")
    api.me = Me(user=user(), consent_version="2026-12-04")

    def configure(app, _api, audio):
        current = interview()
        app.current_interview = current
        app.consent_version = "2026-12-04"
        app.input_mode = "voice"
        app.route_stack = [Route("question", {"item_id": current.items[0].id})]
        audio.permission_granted = False

    await _start(page, api, configure)


async def clarification_main(page: ft.Page) -> None:
    api = FakeApi()
    api.tokens = Tokens(access="a", refresh="r")
    api.me = Me(user=user(), consent_version="2026-12-04")

    def configure(app, _api, _audio):
        current = interview(mode="interview", item_state="awaiting_clarification")
        # Явно добавляем сформированный уточняющий вопрос.
        from aiinterview.models import Interview

        current = Interview.from_dict(
            {
                "id": current.id,
                "mode": current.mode,
                "specialization_id": current.specialization_id,
                "level": current.level,
                "topic_ids": list(current.topic_ids),
                "question_count": 1,
                "state": "active",
                "created_at": "2026-12-05T10:00:00Z",
                "completed_at": None,
                "clarifications_used": 1,
                "items": [
                    {
                        "id": "i-1-q1",
                        "ordinal": 1,
                        "topic_id": "t-1",
                        "question": "Вопрос",
                        "state": "awaiting_clarification",
                        "clarification": "Что именно вы имели в виду?",
                        "main_answer": None,
                        "clarification_answer": None,
                        "evaluation": None,
                    }
                ],
                "summary": None,
            }
        )
        app.current_interview = current
        app.consent_version = "2026-12-04"
        app.route_stack = [
            Route("clarification", {"item_id": current.items[0].id})
        ]

    await _start(page, api, configure)


@pytest.mark.parametrize("flet_app", [{"flet_app_main": login_main}], indirect=True)
async def test_login_screen_and_validation(flet_app: ftt.FletTestApp) -> None:
    tester = flet_app.tester
    await tester.pump_and_settle()
    assert (await tester.find_by_key("login_title")).count == 1
    assert (await tester.find_by_key("login_email")).count == 1
    await tester.tap(await tester.find_by_key("login_submit"))
    await tester.pump_and_settle()
    # Ошибки полей отображаются без сетевого вызова.
    assert (await tester.find_by_text("Введите email")).count >= 1


@pytest.mark.parametrize("flet_app", [{"flet_app_main": login_main}], indirect=True)
async def test_login_success_reaches_home(flet_app: ftt.FletTestApp) -> None:
    tester = flet_app.tester
    await tester.pump_and_settle()
    await tester.enter_text(await tester.find_by_key("login_email"), "test@example.com")
    await tester.enter_text(await tester.find_by_key("login_password"), "password123")
    await tester.tap(await tester.find_by_key("login_submit"))
    await tester.pump_and_settle()
    assert (await tester.find_by_key("home_start_training")).count == 1


@pytest.mark.parametrize("flet_app", [{"flet_app_main": home_main}], indirect=True)
async def test_home_opens_setup(flet_app: ftt.FletTestApp) -> None:
    tester = flet_app.tester
    await tester.pump_and_settle()
    await tester.tap(await tester.find_by_key("home_start_training"))
    await tester.pump_and_settle()
    assert (await tester.find_by_key("setup_mode")).count == 1
    assert (await tester.find_by_key("setup_submit")).count == 1


@pytest.mark.parametrize("flet_app", [{"flet_app_main": result_main}], indirect=True)
async def test_training_result_visible_immediately(flet_app: ftt.FletTestApp) -> None:
    tester = flet_app.tester
    await tester.pump_and_settle()
    assert (await tester.find_by_text("Оценка ответа")).count >= 1
    assert (await tester.find_by_text("75")).count >= 1


@pytest.mark.parametrize(
    "flet_app", [{"flet_app_main": interview_hidden_main}], indirect=True
)
async def test_interview_evaluation_hidden(flet_app: ftt.FletTestApp) -> None:
    tester = flet_app.tester
    await tester.pump_and_settle()
    assert (await tester.find_by_text("Оценка скрыта")).count == 1


@pytest.mark.parametrize(
    "flet_app", [{"flet_app_main": partial_summary_main}], indirect=True
)
async def test_partial_summary_is_explicit(flet_app: ftt.FletTestApp) -> None:
    tester = flet_app.tester
    await tester.pump_and_settle()
    assert (await tester.find_by_text("Частичный результат")).count >= 1
    assert (await tester.find_by_key("summary_counts")).count == 1


@pytest.mark.parametrize("flet_app", [{"flet_app_main": offline_main}], indirect=True)
async def test_offline_banner(flet_app: ftt.FletTestApp) -> None:
    tester = flet_app.tester
    await tester.pump_and_settle()
    assert (await tester.find_by_key("offline_banner")).count == 1
    assert (await tester.find_by_key("app_error")).count == 1


@pytest.mark.parametrize(
    "flet_app", [{"flet_app_main": voice_denied_main}], indirect=True
)
async def test_microphone_denied_falls_back_to_text(flet_app: ftt.FletTestApp) -> None:
    tester = flet_app.tester
    await tester.pump_and_settle()
    await tester.tap(await tester.find_by_key("question_record"))
    await tester.pump_and_settle()
    assert (await tester.find_by_key("question_permission_error")).count == 1
    await tester.tap(await tester.find_by_key("question_text_fallback"))
    await tester.pump_and_settle()
    assert (await tester.find_by_key("question_text")).count == 1


@pytest.mark.parametrize(
    "flet_app", [{"flet_app_main": clarification_main}], indirect=True
)
async def test_clarification_skip_has_confirmation(flet_app: ftt.FletTestApp) -> None:
    tester = flet_app.tester
    await tester.pump_and_settle()
    # The skip button follows the multiline answer, below the QA AVD viewport.
    await tester.drag(await tester.find_by_key("clarification_card"), ft.Offset(0, -320))
    await tester.pump_and_settle()
    await tester.tap(await tester.find_by_key("clarification_skip"))
    await tester.pump_and_settle()
    assert (await tester.find_by_text("Пропустить уточнение?")).count >= 1
    await tester.tap(await tester.find_by_key("confirm_ok"))
    await tester.pump_and_settle()
    assert CURRENT_APP is not None
    assert any(call[0] == "skip_item" for call in CURRENT_APP.runtime.api.calls)
