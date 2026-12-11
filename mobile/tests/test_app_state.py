from __future__ import annotations

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from aiinterview.app import Route, SetupState
from aiinterview.errors import ApiError, AuthExpired, ValidationError
from aiinterview.models import (
    InterviewPage,
    Statistics,
    Tokens,
    TopicStats,
)
from fakes import answer, interview, make_app


@pytest.mark.asyncio
async def test_bootstrap_without_tokens_goes_to_login(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    api.tokens = None
    await app.bootstrap()
    assert app.current_route.name == "login"


@pytest.mark.asyncio
async def test_bootstrap_restores_session_and_home(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    api.tokens = Tokens(access="a", refresh="r")
    await app.bootstrap()
    assert app.current_route.name == "home"
    assert app.user is not None
    assert app.user.email == "test@example.com"


@pytest.mark.asyncio
async def test_bootstrap_with_active_interview_resumes(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    api.tokens = Tokens(access="a", refresh="r")
    api.active = interview(item_state="awaiting_main")
    await app.bootstrap()
    assert app.current_route.name == "question"
    assert app.current_interview is not None


@pytest.mark.asyncio
async def test_bootstrap_auth_expired_goes_to_login(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    api.tokens = Tokens(access="a", refresh="r")
    api.me = None
    await app.bootstrap()
    assert app.current_route.name == "login"


@pytest.mark.asyncio
async def test_login_without_consent_shows_consent_screen(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    from aiinterview.models import Me

    api.me = Me(user=api.me.user, consent_version=None)
    assert await app.login("test@example.com", "password123")
    assert app.current_route.name == "consent"


@pytest.mark.asyncio
async def test_consent_gate_blocks_action_until_accepted(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    app.consent_version = None
    called: list[bool] = []

    async def action() -> None:
        called.append(True)

    assert app.guard_consent(action) is False
    assert app.current_route.name == "consent"
    assert called == []
    app.consent_return = Route("home")
    assert await app.accept_consent()
    assert app.consent_version == "2026-12-04"
    assert called == [True]


@pytest.mark.asyncio
async def test_consent_version_mismatch_retries_with_server_version(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    app.consent_version = None

    async def accept(version: str, *, idempotency_key=None):
        if version != "2026-12-10":
            raise ValidationError(
                "Версия не совпадает",
                details={"consent_version": "2026-12-10"},
            )
        from aiinterview.models import ConsentReceipt

        return ConsentReceipt(version=version, accepted_at=None)

    api.accept_consent = accept
    app.consent_return = Route("home")
    assert await app.accept_consent()
    assert app.consent_version == "2026-12-10"


@pytest.mark.asyncio
async def test_setup_create_interview_opens_question(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    app.consent_version = "2026-12-04"
    app.setup = SetupState(
        mode="training",
        level="junior",
        specialization_id="s-1",
        topic_ids=["t-1"],
        question_count=2,
        catalog=api.catalog,
    )
    await app.create_interview_from_setup()
    assert app.current_route.name == "question"
    assert app.current_interview is not None
    assert any(call[0] == "create_interview" for call in api.calls)


@pytest.mark.asyncio
async def test_setup_shortage_does_not_create_interview(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    app.setup = SetupState(
        mode="interview",
        level="junior",
        specialization_id="s-1",
        topic_ids=["t-2"],
        question_count=10,
        catalog=api.catalog,
    )
    await app.create_interview_from_setup()
    assert app.setup.error is not None
    assert not any(call[0] == "create_interview" for call in api.calls)


@pytest.mark.asyncio
async def test_active_conflict_sets_continue_state(tmp_path: Path) -> None:
    from aiinterview.errors import ActiveInterviewExists

    app, api, *_ = make_app(tmp_path)
    app.consent_version = "2026-12-04"
    app.setup = SetupState(
        mode="training",
        level="junior",
        specialization_id="s-1",
        topic_ids=["t-1"],
        question_count=1,
        catalog=api.catalog,
    )
    api.create_error = ActiveInterviewExists("Уже есть")
    await app.create_interview_from_setup()
    assert app.setup.conflict is True


@pytest.mark.asyncio
async def test_submit_text_requires_consent_first(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    app.consent_version = None
    current = interview()
    app.current_interview = current
    item = current.items[0]
    await app.submit_text(item, "main", "Ответ")
    assert app.current_route.name == "consent"
    assert not any(call[0] == "create_text_answer" for call in api.calls)


@pytest.mark.asyncio
async def test_submit_text_creates_submits_and_clears_draft(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    app.consent_version = "2026-12-04"
    current = interview()
    app.current_interview = current
    item = current.items[0]
    app.save_text_draft(item.id, "main", "Ответ")
    await app.submit_text(item, "main", "Ответ")
    assert app.current_route.name == "processing"
    assert app.processing is not None
    assert any(call[0] == "create_text_answer" for call in api.calls)
    assert any(call[0] == "submit_answer" for call in api.calls)
    assert app.draft(item.id, "main").text == ""


@pytest.mark.asyncio
async def test_submit_existing_text_answer_patches_then_submits(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    app.consent_version = "2026-12-04"
    current = interview()
    item = current.items[0].__class__.from_dict(
        {
            "id": "i-1-q1",
            "ordinal": 1,
            "topic_id": "t-1",
            "question": "Вопрос",
            "state": "awaiting_main",
            "clarification": None,
            "main_answer": {
                "id": "a-1",
                "kind": "main",
                "input_type": "text",
                "state": "transcript_ready",
                "transcript": "Старый",
                "error": None,
            },
            "clarification_answer": None,
            "evaluation": None,
        }
    )
    app.current_interview = current
    await app.submit_text(item, "main", "Новый")
    assert any(call[0] == "patch_answer" for call in api.calls)
    assert any(call[0] == "submit_answer" for call in api.calls)


@pytest.mark.asyncio
async def test_submit_transcript_patches_changed_text(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    app.consent_version = "2026-12-04"
    current = interview()
    item = current.items[0].__class__.from_dict(
        {
            "id": "i-1-q1",
            "ordinal": 1,
            "topic_id": "t-1",
            "question": "Вопрос",
            "state": "awaiting_main",
            "clarification": None,
            "main_answer": {
                "id": "a-1",
                "kind": "main",
                "input_type": "audio",
                "state": "transcript_ready",
                "transcript": "Старый",
                "error": None,
            },
            "clarification_answer": None,
            "evaluation": None,
        }
    )
    app.current_interview = current
    await app.submit_transcript(item, "main", "Новый")
    assert any(call[0] == "patch_answer" for call in api.calls)
    assert any(call[0] == "submit_answer" for call in api.calls)


@pytest.mark.asyncio
async def test_skip_clarification_requires_consent(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    app.consent_version = None
    current = interview(mode="interview", item_state="awaiting_clarification")
    item = current.items[0].__class__.from_dict(
        {
            "id": "i-1-q1",
            "ordinal": 1,
            "topic_id": "t-1",
            "question": "Вопрос",
            "state": "awaiting_clarification",
            "clarification": "Уточните?",
            "main_answer": None,
            "clarification_answer": None,
            "evaluation": None,
        }
    )
    app.current_interview = current
    await app.skip_current_item(item, reason="clarification")
    assert app.current_route.name == "consent"
    assert not any(call[0] == "skip_item" for call in api.calls)


@pytest.mark.asyncio
async def test_finish_interview_routes_summary(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    app.consent_version = "2026-12-04"
    app.current_interview = interview()
    await app.finish_current()
    assert app.current_route.name == "summary"
    assert app.current_interview.state == "partial"


@pytest.mark.asyncio
async def test_retry_failed_item_starts_processing(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    app.consent_version = "2026-12-04"
    from aiinterview.models import Interview

    current = Interview.from_dict(
        {
            "id": "i-1",
            "mode": "training",
            "specialization_id": "s-1",
            "level": "junior",
            "topic_ids": ["t-1"],
            "question_count": 1,
            "state": "active",
            "created_at": "2026-12-05T10:00:00Z",
            "completed_at": None,
            "clarifications_used": 0,
            "items": [
                {
                    "id": "i-1-q1",
                    "ordinal": 1,
                    "topic_id": "t-1",
                    "question": "Вопрос",
                    "state": "failed",
                    "clarification": None,
                    "main_answer": {
                        "id": "a-1",
                        "kind": "main",
                        "input_type": "text",
                        "state": "failed",
                        "transcript": "Текст",
                        "error": {
                            "code": "SERVICE_UNAVAILABLE",
                            "message": "x",
                            "request_id": "r",
                        },
                    },
                    "clarification_answer": None,
                    "evaluation": None,
                }
            ],
            "summary": None,
        }
    )
    app.current_interview = current
    await app.retry_item(current.items[0])
    assert any(call[0] == "retry_answer" for call in api.calls)
    assert app.processing is not None


@pytest.mark.asyncio
async def test_history_loading_filter(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    api.history = InterviewPage(
        items=[
            interview(id="i-1", state="completed", evaluation=True),
            interview(id="i-2", state="active"),
        ],
        next_cursor="c1",
    )
    await app.load_history(True)
    assert len(app.history.items) == 2
    assert app.history.next_cursor == "c1"
    app.set_history_filter("active")
    assert [item.id for item in app.history.filtered] == ["i-2"]


@pytest.mark.asyncio
async def test_statistics_loading(tmp_path: Path) -> None:
    from aiinterview.ui.screens.statistics import statistics_screen

    app, api, *_ = make_app(tmp_path)
    api.statistics = Statistics(
        completed_interviews=3,
        topics=(
            TopicStats(
                topic_id="t-1",
                technology_id="tech-1",
                answers_count=3,
                percentage=50,
                status="weak",
                recommendations=("Повторить",),
            ),
        ),
    )
    await app.load_statistics()
    assert app.statistics.completed_interviews == 3
    assert app.catalog_index is not None
    screen = statistics_screen(app)
    assert any(control.key == "statistics_summary" for control in screen.controls)


@pytest.mark.asyncio
async def test_theme_saved_locally_and_remotely(tmp_path: Path) -> None:
    app, api, local, *_ = make_app(tmp_path)
    app.user = api.me.user
    await app.set_theme("dark")
    assert app.theme == "dark"
    assert local.settings.theme == "dark"
    assert any(call[0] == "patch_me" and call[2] == "dark" for call in api.calls)


@pytest.mark.asyncio
async def test_theme_reverts_on_error(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    app.user = api.me.user
    app.theme = "light"

    async def fail(**kwargs):
        raise ApiError("Не сохранилось")

    api.patch_me = fail
    await app.set_theme("dark")
    assert app.theme == "light"


@pytest.mark.asyncio
async def test_audio_upload_deletes_local_file_and_draft(tmp_path: Path) -> None:
    app, api, local, audio, *_ = make_app(tmp_path)
    app.consent_version = "2026-12-04"
    current = interview()
    app.current_interview = current
    item = current.items[0]
    path = local.new_audio_path(".wav")
    Path(path).write_bytes(b"RIFF" + b"\x00" * 200)
    local.save_audio_draft(app.draft_key(item.id, "main"), path)
    await app.submit_audio(item, "main", path)
    assert not Path(path).exists()
    assert local.load_draft(app.draft_key(item.id, "main")) is None
    assert any(call[0] == "create_audio_answer" for call in api.calls)


@pytest.mark.asyncio
async def test_logout_clears_local_user_data(tmp_path: Path) -> None:
    app, api, local, *_ = make_app(tmp_path)
    app.user = api.me.user
    app.consent_version = "2026-12-04"
    app.save_text_draft("k", "main", "Черновик")
    path = local.new_audio_path(".wav")
    Path(path).write_bytes(b"x")
    await app.logout()
    assert app.current_route.name == "login"
    assert app.user is None
    assert local.load_draft("k") is None
    assert not Path(path).exists()


@pytest.mark.asyncio
async def test_delete_account_clears_session(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    app.user = api.me.user
    await app.delete_account()
    assert app.current_route.name == "login"
    assert any(call[0] == "delete_me" for call in api.calls)


@pytest.mark.asyncio
async def test_failed_action_exposes_retry(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    app.consent_version = "2026-12-04"
    current = interview()
    app.current_interview = current
    item = current.items[0]

    async def fail(*args, **kwargs):
        raise ApiError("Сбой")

    api.create_text_answer = fail
    await app.submit_text(item, "main", "Ответ")
    assert app.last_error is not None
    assert app.retry_action is not None


def test_local_store_atomic_restore_and_cleanup(tmp_path: Path) -> None:
    from aiinterview.local_store import LocalStore

    root = tmp_path / "data"
    store = LocalStore(root)
    store.initialize()
    store.save_text_draft("main:q1", "Черновик")
    store.save_audio_draft("main:q1", str(root / "audio" / "old.wav"))
    reopened = LocalStore(root)
    reopened.initialize()
    draft = reopened.load_draft("main:q1")
    assert draft.text == "Черновик"
    assert draft.audio_path is None  # отсутствующий файл вычищен

    stale = reopened.audio_dir / "stale.wav"
    stale.write_bytes(b"x")
    old = time.time() - 2 * 24 * 60 * 60
    import os

    os.utime(stale, (old, old))
    assert reopened.cleanup_stale_audio() == 1
    assert not stale.exists()

@pytest.mark.asyncio
async def test_timer_stop_does_not_cancel_its_own_future(tmp_path: Path) -> None:
    app, _, _, audio, *_ = make_app(tmp_path)

    class Timer:
        cancelled = False

        def cancel(self):
            self.cancelled = True

    timer = Timer()
    app.recording_task = timer
    await app.stop_recording(from_timer=True)
    assert not timer.cancelled
    assert app.recording_task is None


def test_backend_settings_available_before_authentication(tmp_path: Path) -> None:
    from aiinterview.ui.screens import auth

    app, *_ = make_app(tmp_path)
    for screen in (auth.login_screen(app), auth.register_screen(app)):
        assert any(getattr(control, 'key', None) == 'profile_backend_url'
                   for group in screen.controls
                   for control in getattr(group, 'controls', []))
    startup = app._startup_error_screen().content
    assert any(getattr(control, 'key', None) == 'profile_backend_url'
               for group in startup.controls
               for control in getattr(group, 'controls', []))

@pytest.mark.asyncio
async def test_backend_check_keeps_unsaved_address_until_save(tmp_path, monkeypatch) -> None:
    from aiinterview.ui.screens.profile import backend_settings

    app, api, local, *_ = make_app(tmp_path)
    app.user = api.me.user
    original = app.backend_url
    requested = "https://10.0.2.2:28766"
    checked = []

    async def check(url, _ca_path):
        checked.append(url)
        return True

    monkeypatch.setattr("aiinterview.app.check_connection", check)
    screen = backend_settings(app)
    field = screen.controls[1]
    field.value = requested + "/"
    field.on_change(SimpleNamespace(control=field))

    await screen.controls[2].controls[0].on_click(None)
    assert checked == [requested]
    refreshed = backend_settings(app)
    assert refreshed.controls[1].value == requested + "/"
    assert refreshed.controls[3].content.value == "Соединение установлено."
    assert app.backend_url == original
    assert local.settings.backend_url != requested

    await refreshed.controls[2].controls[1].on_click(None)
    assert checked == [requested, requested]
    assert app.current_route.name == "login"
    assert app.user is None
    assert app.backend_url == requested
    assert app.backend_url_draft is None
    assert backend_settings(app).controls[3].content.value == (
        "Адрес сохранён, соединение установлено."
    )
    assert local.settings.backend_url == requested
    assert ("reconfigure", requested, app.ca_path) in api.calls
    restarted, *_ = make_app(tmp_path)
    assert backend_settings(restarted).controls[1].value == requested
    assert restarted.connection_message is None


@pytest.mark.parametrize("action", ["check_backend", "save_backend_url"])
@pytest.mark.asyncio
async def test_backend_failure_preserves_draft_and_saved_origin(tmp_path, monkeypatch, action) -> None:
    from aiinterview.ui.screens.profile import backend_settings

    app, api, local, *_ = make_app(tmp_path)
    original = app.backend_url
    saved = local.settings.backend_url
    requested = "https://example.test/"

    async def fail(url, _ca_path):
        assert url == "https://example.test"
        raise ApiError("Сервер недоступен")

    monkeypatch.setattr("aiinterview.app.check_connection", fail)
    assert not await getattr(app, action)(requested)
    refreshed = backend_settings(app)
    assert refreshed.controls[1].value == requested
    assert refreshed.controls[3].content.value == "Сервер недоступен"
    assert app.backend_url == original
    assert local.settings.backend_url == saved
    assert not any(call[0] == "reconfigure" for call in api.calls)


@pytest.mark.asyncio
async def test_backend_edit_immediately_hides_rendered_check_result(tmp_path, monkeypatch) -> None:
    from aiinterview.ui.screens.profile import backend_settings

    app, *_ = make_app(tmp_path)

    async def check(_url, _ca_path):
        return True

    monkeypatch.setattr("aiinterview.app.check_connection", check)
    assert await app.check_backend("https://first.example.test")
    screen = backend_settings(app)
    field, status = screen.controls[1], screen.controls[3]
    assert status.visible
    field.value = "https://second.example.test"
    field.on_change(SimpleNamespace(control=field))
    assert not status.visible
    assert app.connection_message is None
    assert backend_settings(app).controls[1].value == field.value


@pytest.mark.parametrize("fails", [False, True])
@pytest.mark.asyncio
async def test_backend_check_rejects_late_result_even_after_editing_back(tmp_path, monkeypatch, fails) -> None:
    app, *_ = make_app(tmp_path)
    started, release = asyncio.Event(), asyncio.Event()
    requested = "https://first.example.test"
    calls = []

    async def check(url, _ca_path):
        calls.append(url)
        if len(calls) == 1:
            started.set()
            await release.wait()
            if fails:
                raise ApiError("Устаревшая ошибка")
        return True

    monkeypatch.setattr("aiinterview.app.check_connection", check)
    obsolete = asyncio.create_task(app.check_backend(requested))
    await started.wait()
    app.edit_backend_url("https://second.example.test")
    app.edit_backend_url(requested)
    assert app.connection_message is None
    assert await app.check_backend(requested)
    release.set()
    assert not await obsolete
    assert app.connection_message == "Соединение установлено."
    assert calls == [requested, requested]


@pytest.mark.asyncio
async def test_logout_resets_backend_draft_and_discards_late_check(tmp_path, monkeypatch) -> None:
    from aiinterview.ui.screens.profile import backend_settings

    app, api, local, *_ = make_app(tmp_path)
    app.user = api.me.user
    saved = app.backend_url
    local.settings.backend_url = saved
    started, release = asyncio.Event(), asyncio.Event()

    async def check(_url, _ca_path):
        started.set()
        await release.wait()
        return True

    monkeypatch.setattr("aiinterview.app.check_connection", check)
    obsolete = asyncio.create_task(app.check_backend("https://draft.example.test"))
    await started.wait()
    await app.logout()
    release.set()
    assert not await obsolete
    assert app.current_route.name == "login"
    assert app.backend_url_draft is None
    assert app.connection_message is None
    assert backend_settings(app).controls[1].value == saved
    assert local.settings.backend_url == saved


@pytest.mark.asyncio
async def test_logout_clears_user_state_and_delayed_statistics(tmp_path: Path) -> None:
    import asyncio

    app, api, local, *_ = make_app(tmp_path)
    started, release = asyncio.Event(), asyncio.Event()
    async def delayed():
        started.set()
        await release.wait()
        return Statistics.from_dict({})
    api.get_statistics = delayed
    app.history.loaded = True
    local.save_text_draft('x', 'private')
    task = asyncio.create_task(app.load_statistics())
    await started.wait()
    await app.logout()
    release.set()
    await task
    assert app.statistics is None
    assert not app.history.loaded
    assert local.load_draft('x') is None
    assert api.tokens is None

@pytest.mark.asyncio
async def test_concurrent_answer_submission_is_single_flight(tmp_path: Path) -> None:
    import asyncio

    app, api, *_ = make_app(tmp_path)
    app.current_interview = interview()
    app.consent_version = "accepted"
    item = app.current_interview.current_item()
    entered, release = asyncio.Event(), asyncio.Event()
    calls = []
    async def create(*args, **kwargs):
        calls.append(1)
        entered.set()
        await release.wait()
        return answer()
    api.create_text_answer = create
    first = asyncio.create_task(app.submit_text(item, 'main', 'Достаточно длинный ответ'))
    await entered.wait()
    await app.submit_text(item, 'main', 'Достаточно длинный ответ')
    release.set()
    await first
    assert len(calls) == 1

@pytest.mark.asyncio
async def test_rerecord_removes_replaced_audio(tmp_path: Path) -> None:
    app, _, local, audio, *_ = make_app(tmp_path)
    old = local.new_audio_path('.wav')
    Path(old).write_bytes(b'old')
    local.save_audio_draft(app.draft_key('q', 'main'), old)
    new = local.new_audio_path('.wav')
    Path(new).write_bytes(b'new')
    audio.path = new
    audio.recording = True
    app.recording_key = ('q', 'main')
    await app.stop_recording()
    assert not Path(old).exists()
    assert Path(new).exists()
    assert app.pending_audio_path('q', 'main') == new


def test_pending_action_survives_restart_and_rejects_changed_body(tmp_path: Path) -> None:
    from aiinterview.actions import ActionKeys
    app, _, local, *_ = make_app(tmp_path)
    key = app.actions.bind('text:q:main', b'first')
    restored = ActionKeys(local)
    assert restored.bind('text:q:main', b'first') == key
    with pytest.raises(ValueError):
        restored.bind('text:q:main', b'changed')

@pytest.mark.asyncio
async def test_lost_create_response_reconciles_before_retry(tmp_path: Path) -> None:
    from dataclasses import replace
    from aiinterview.errors import NetworkError
    app, api, *_ = make_app(tmp_path)
    app.consent_version = 'accepted'
    current = interview()
    item = current.current_item()
    app.current_interview = current
    text = 'Достаточно длинный ответ'
    created = answer(transcript=text)
    saved_item = replace(item, main_answer=created)
    server = replace(current, items=[saved_item])
    calls = []
    async def create(*args, **kwargs):
        calls.append(1)
        raise NetworkError('response lost')
    async def get_interview(_id):
        return server
    api.create_text_answer = create
    api.get_interview = get_interview
    await app.submit_text(item, 'main', text)
    await app.submit_text(item, 'main', text)
    assert len(calls) == 1
    assert any(call[0] == 'submit_answer' for call in api.calls)

@pytest.mark.asyncio
async def test_changing_backend_clears_previous_tokens_before_reconfigure(tmp_path: Path, monkeypatch) -> None:
    import aiinterview.app as app_module
    app, api, *_ = make_app(tmp_path)
    api.tokens = Tokens(access='old', refresh='old')
    seen = []
    async def check(_url, _ca):
        return True
    def reconfigure(_url, _ca):
        seen.append(api.tokens)
    monkeypatch.setattr(app_module, 'check_connection', check)
    api.reconfigure = reconfigure
    assert await app.save_backend_url('https://192.168.1.20:18766')
    assert seen == [None]
    assert app.current_route.name == 'login'

@pytest.mark.asyncio
async def test_lifecycle_stops_recording_and_resumes_off_home(tmp_path: Path) -> None:
    import asyncio
    from types import SimpleNamespace
    import flet as ft
    app, api, _, audio, *_ = make_app(tmp_path)
    app.user = api.me.user
    app.route_stack = [Route('statistics')]
    audio.recording = True
    app._on_lifecycle(SimpleNamespace(state=ft.AppLifecycleState.PAUSE))
    await asyncio.sleep(0)
    assert not audio.recording
    app._on_lifecycle(SimpleNamespace(state=ft.AppLifecycleState.RESUME))
    await asyncio.sleep(0)
    assert any(call[0] == 'get_active_interview' for call in api.calls)

@pytest.mark.asyncio
async def test_restart_recovers_lost_patch_and_submit_without_repeating(tmp_path: Path) -> None:
    from dataclasses import replace
    from aiinterview.errors import NetworkError
    app, api, *_ = make_app(tmp_path)
    app.consent_version = 'accepted'
    current = interview()
    item = replace(current.current_item(), main_answer=answer(transcript='Старый текст'))
    current = replace(current, items=[item])
    app.current_interview = current
    text = 'Новый достаточно длинный текст'
    counts = {'patch': 0, 'submit': 0}
    async def patch(*args, **kwargs):
        counts['patch'] += 1
        raise NetworkError('patch response lost')
    api.patch_answer = patch
    await app.submit_transcript(item, 'main', text)
    restarted, api2, *_ = make_app(tmp_path)
    restarted.consent_version = 'accepted'
    restarted.current_interview = current
    async def get_answer(_id):
        return answer(transcript=text)
    async def submit(*args, **kwargs):
        counts['submit'] += 1
        raise NetworkError('submit response lost')
    api2.get_answer = get_answer
    api2.submit_answer = submit
    await restarted.submit_transcript(item, 'main', text)
    again, api3, *_ = make_app(tmp_path)
    again.consent_version = 'accepted'
    again.current_interview = current
    async def submitted(_id):
        return answer(state='submitted', transcript=text)
    async def get_interview(_id):
        return replace(current, items=[replace(item, state='evaluation_pending', main_answer=answer(state='submitted', transcript=text))])
    api3.get_answer = submitted
    api3.get_interview = get_interview
    await again.submit_transcript(item, 'main', text)
    assert counts == {'patch': 1, 'submit': 1}
    assert again.actions.peek('submit:a-1') is None
    assert again.actions.peek('patch:a-1') is None

@pytest.mark.asyncio
async def test_pause_during_start_stops_recording_after_start_finishes(tmp_path: Path) -> None:
    import asyncio
    from types import SimpleNamespace
    import flet as ft
    app, _, _, audio, *_ = make_app(tmp_path)
    entered, release = asyncio.Event(), asyncio.Event()
    start = audio.start
    async def delayed_start():
        entered.set()
        await release.wait()
        return await start()
    audio.start = delayed_start
    task = asyncio.create_task(app.start_recording('q', 'main'))
    await entered.wait()
    app._on_lifecycle(SimpleNamespace(state=ft.AppLifecycleState.PAUSE))
    release.set()
    await task
    await asyncio.sleep(0)
    assert not audio.recording
    assert Path(app.pending_audio_path('q', 'main')).exists()

@pytest.mark.asyncio
async def test_restart_recovers_create_and_lost_submit(tmp_path: Path) -> None:
    from dataclasses import replace
    from aiinterview.errors import NetworkError
    app, api, *_ = make_app(tmp_path)
    app.consent_version = 'accepted'
    current = interview()
    item = current.current_item()
    app.current_interview = current
    text = 'Достаточно длинный ответ для отправки'
    counts = {'create': 0, 'submit': 0}
    async def create(*args, **kwargs):
        counts['create'] += 1
        raise NetworkError('create response lost')
    api.create_text_answer = create
    await app.submit_text(item, 'main', text)
    restarted, api2, *_ = make_app(tmp_path)
    restarted.consent_version = 'accepted'
    restarted.current_interview = current
    ready = answer(transcript=text)
    server = replace(current, items=[replace(item, main_answer=ready)])
    async def get_interview(_id):
        return server
    async def submit(*args, **kwargs):
        counts['submit'] += 1
        raise NetworkError('submit response lost')
    api2.get_interview = get_interview
    api2.submit_answer = submit
    await restarted.submit_text(item, 'main', text)
    again, api3, *_ = make_app(tmp_path)
    again.consent_version = 'accepted'
    again.current_interview = server
    async def submitted(_id):
        return answer(state='submitted', transcript=text)
    async def completed(_id):
        return replace(current, items=[replace(item, state='evaluation_pending', main_answer=answer(state='submitted', transcript=text))])
    api3.get_answer = submitted
    api3.get_interview = completed
    await again.submit_text(server.items[0], 'main', text)
    assert counts == {'create': 1, 'submit': 1}
    assert again.actions.peek('submit:a-1') is None
    assert again.actions.peek(f'text:{item.id}:main') is None

@pytest.mark.asyncio
async def test_uncertain_upload_keeps_original_audio_and_blocks_rerecord(tmp_path: Path) -> None:
    import os
    app, _, local, audio, *_ = make_app(tmp_path)
    old = local.new_audio_path('.wav')
    Path(old).write_bytes(b'old')
    local.save_audio_draft(app.draft_key('q', 'main'), old)
    app.actions.bind('audio:q:main', b'old')
    previous = time.time() - 3 * 24 * 60 * 60
    os.utime(old, (previous, previous))
    local.initialize()
    await app.start_recording('q', 'main')
    assert Path(old).exists()
    assert not audio.recording
    assert app.pending_audio_path('q', 'main') == old

@pytest.mark.asyncio
async def test_audio_is_not_deleted_while_upload_reads_it(tmp_path: Path) -> None:
    import asyncio
    app, api, local, *_ = make_app(tmp_path)
    app.current_interview = interview()
    item = app.current_interview.current_item()
    path = local.new_audio_path('.wav')
    Path(path).write_bytes(b'RIFF' + b'\x00' * 100)
    local.save_audio_draft(app.draft_key(item.id, 'main'), path)
    entered, release = asyncio.Event(), asyncio.Event()
    async def upload(*args, **kwargs):
        entered.set()
        await release.wait()
        assert Path(path).exists()
        return answer(input_type='audio', state='transcribing')
    api.create_audio_answer = upload
    sending = asyncio.create_task(app.submit_audio(item, 'main', path))
    await entered.wait()
    deleting = asyncio.create_task(app.delete_pending_audio(item.id, 'main'))
    await asyncio.sleep(0)
    assert Path(path).exists()
    release.set()
    await sending
    await deleting
    assert not Path(path).exists()

@pytest.mark.asyncio
async def test_logout_during_recording_start_removes_file(tmp_path: Path) -> None:
    import asyncio
    app, _, local, audio, *_ = make_app(tmp_path)
    entered, release = asyncio.Event(), asyncio.Event()
    start = audio.start
    async def delayed_start():
        entered.set()
        await release.wait()
        return await start()
    audio.start = delayed_start
    recording = asyncio.create_task(app.start_recording('q', 'main'))
    await entered.wait()
    exiting = asyncio.create_task(app.logout())
    await asyncio.sleep(0)
    release.set()
    await asyncio.gather(recording, exiting)
    assert not audio.recording
    assert local.audio_files() == []
    assert app.pending_audio_path('q', 'main') is None

@pytest.mark.asyncio
async def test_old_session_lost_callback_does_not_clear_new_login(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    old_generation = app._session_generation
    assert await app.login('test@example.com', 'password123')
    user = app.user
    await app._handle_session_lost(old_generation)
    assert app.user == user
    assert api.tokens is not None

@pytest.mark.asyncio
async def test_logout_cancels_stale_profile_save(tmp_path: Path) -> None:
    import asyncio
    app, api, *_ = make_app(tmp_path)
    app.user = api.me.user
    entered, release = asyncio.Event(), asyncio.Event()
    async def patch_me(**kwargs):
        entered.set()
        await release.wait()
        return api.me.user
    api.patch_me = patch_me
    task = asyncio.create_task(app.save_profile_name('Старое имя'))
    await entered.wait()
    await app.logout()
    release.set()
    await task
    assert app.user is None
    assert app.current_route.name == 'login'

@pytest.mark.asyncio
async def test_changed_text_resolves_pending_patch_before_new_key(tmp_path: Path) -> None:
    from dataclasses import replace
    app, api, *_ = make_app(tmp_path)
    app.consent_version = 'accepted'
    current = interview()
    initial = answer(transcript='Исходный текст')
    item = replace(current.current_item(), main_answer=initial)
    app.current_interview = replace(current, items=(item,))
    old = 'Предыдущий изменённый текст'
    new = 'Новый изменённый текст ответа'
    old_key = app.actions.bind('patch:a-1', old.encode())
    calls = []
    async def get_interview(_id):
        return app.current_interview
    async def get_answer(_id):
        return initial
    async def patch(_id, text, *, idempotency_key):
        calls.append((text, idempotency_key))
        return answer(transcript=text)
    api.get_interview = get_interview
    api.get_answer = get_answer
    api.patch_answer = patch
    await app.submit_transcript(item, 'main', new)
    assert calls[0] == (old, old_key)
    assert calls[1][0] == new and calls[1][1] != old_key

@pytest.mark.asyncio
async def test_changed_text_is_preserved_if_previous_submit_was_accepted(tmp_path: Path) -> None:
    from dataclasses import replace
    app, api, *_ = make_app(tmp_path)
    app.consent_version = 'accepted'
    current = interview()
    item = replace(current.current_item(), main_answer=answer(transcript='Старый текст ответа'))
    app.current_interview = replace(current, items=(item,))
    app.actions.bind('submit:a-1', 'Старый текст ответа'.encode())
    app.actions.bind('patch:a-1', 'Старый текст ответа'.encode())
    changed = 'Новый текст который необходимо сохранить'
    async def get_interview(_id):
        return app.current_interview
    async def get_answer(_id):
        return answer(state='submitted', transcript='Старый текст ответа')
    api.get_interview = get_interview
    api.get_answer = get_answer
    await app.submit_transcript(item, 'main', changed)
    assert app.draft(item.id, 'main').text == changed
    assert app.actions.peek('submit:a-1') is None
    assert app.actions.peek('patch:a-1') is None
    assert not any(c[0] in ('submit_answer', 'create_text_answer', 'patch_answer') for c in api.calls)

@pytest.mark.asyncio
async def test_stop_then_rerecord_serializes_and_removes_old_file(tmp_path: Path) -> None:
    import asyncio
    app, _, local, audio, *_ = make_app(tmp_path)
    await app.start_recording('q', 'main')
    first = audio.path
    entered, release = asyncio.Event(), asyncio.Event()
    stop = audio.stop
    async def delayed_stop():
        entered.set()
        await release.wait()
        return await stop()
    audio.stop = delayed_stop
    stopping = asyncio.create_task(app.stop_recording())
    await entered.wait()
    starting = asyncio.create_task(app.start_recording('q', 'main'))
    await asyncio.sleep(0)
    assert audio.path == first
    release.set()
    await asyncio.gather(stopping, starting)
    second = audio.path
    assert second != first
    await app.stop_recording()
    assert not Path(first).exists()
    assert Path(second).exists()
    assert local.load_draft(app.draft_key('q', 'main')).audio_path == second

@pytest.mark.asyncio
async def test_hide_while_recording_start_finishes_safely(tmp_path: Path) -> None:
    import asyncio
    from types import SimpleNamespace
    import flet as ft
    app, _, _, audio, *_ = make_app(tmp_path)
    entered, release = asyncio.Event(), asyncio.Event()
    start = audio.start
    async def delayed():
        entered.set()
        await release.wait()
        return await start()
    audio.start = delayed
    task = asyncio.create_task(app.start_recording('q', 'main'))
    await entered.wait()
    app._on_lifecycle(SimpleNamespace(state=ft.AppLifecycleState.HIDE))
    release.set()
    await task
    await asyncio.sleep(0)
    assert not audio.recording
    assert Path(app.pending_audio_path('q', 'main')).exists()

@pytest.mark.asyncio
async def test_logout_cancels_upload_before_deleting_audio(tmp_path: Path) -> None:
    import asyncio
    app, api, local, *_ = make_app(tmp_path)
    app.current_interview = interview()
    item = app.current_interview.current_item()
    path = local.new_audio_path('.wav')
    Path(path).write_bytes(b'RIFF' + b'\x00' * 100)
    local.save_audio_draft(app.draft_key(item.id, 'main'), path)
    entered, cancelled = asyncio.Event(), asyncio.Event()
    async def upload(*args, **kwargs):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            assert Path(path).exists()
            cancelled.set()
    api.create_audio_answer = upload
    task = asyncio.create_task(app.submit_audio(item, 'main', path))
    await entered.wait()
    await app.logout()
    await asyncio.gather(task, return_exceptions=True)
    assert cancelled.is_set()
    assert not Path(path).exists()
    assert app.user is None

@pytest.mark.asyncio
async def test_changed_text_recovers_uncertain_create_with_original_body(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    app.consent_version = 'accepted'
    current = interview()
    item = current.current_item()
    app.current_interview = current
    old, new = 'Первый текст ответа', 'Обновлённый текст ответа'
    key = app.actions.bind(f'text:{item.id}:main', old.encode())
    calls = []
    async def get_interview(_id):
        return current
    async def create(_id, _kind, text, *, idempotency_key):
        calls.append(('create', text, idempotency_key))
        return answer(transcript=text)
    async def patch(_id, text, *, idempotency_key):
        calls.append(('patch', text, idempotency_key))
        return answer(transcript=text)
    api.get_interview = get_interview
    api.create_text_answer = create
    api.patch_answer = patch
    await app.submit_text(item, 'main', new)
    assert calls[0] == ('create', old, key)
    assert calls[1][0:2] == ('patch', new)
    assert calls[1][2] != key

@pytest.mark.asyncio
async def test_cancel_during_recording_start_removes_new_file(tmp_path: Path) -> None:
    import asyncio
    app, _, local, audio, *_ = make_app(tmp_path)
    entered, release = asyncio.Event(), asyncio.Event()
    start = audio.start
    async def delayed():
        entered.set()
        await release.wait()
        return await start()
    audio.start = delayed
    task = asyncio.create_task(app.start_recording('q', 'main'))
    await entered.wait()
    app.cancel_recording_if_any()
    release.set()
    await task
    await asyncio.sleep(0)
    assert not audio.recording
    assert not local.audio_files()

@pytest.mark.asyncio
async def test_changed_text_after_unaccepted_submit_uses_new_text(tmp_path: Path) -> None:
    from dataclasses import replace
    app, api, *_ = make_app(tmp_path)
    app.consent_version = 'accepted'
    current = interview()
    item = replace(current.current_item(), main_answer=answer(transcript='Старый текст ответа'))
    app.current_interview = replace(current, items=(item,))
    old_key = app.actions.bind('submit:a-1', 'Старый текст ответа'.encode())
    calls = []
    async def get_interview(_id): return app.current_interview
    async def get_answer(_id): return answer(transcript='Старый текст ответа')
    async def patch(_id, text, *, idempotency_key):
        calls.append(('patch', text, idempotency_key))
        return answer(transcript=text)
    async def submit(_id, *, idempotency_key):
        calls.append(('submit', idempotency_key))
        from aiinterview.models import ActionResult
        return ActionResult(answer=answer(state='submitted'), item_state='evaluation_pending')
    api.get_interview, api.get_answer, api.patch_answer, api.submit_answer = get_interview, get_answer, patch, submit
    await app.submit_transcript(item, 'main', 'Новый текст ответа')
    assert calls[0][0:2] == ('patch', 'Новый текст ответа')
    assert calls[1][0] == 'submit' and calls[1][1] != old_key

@pytest.mark.asyncio
async def test_legacy_missing_body_offers_confirmation_and_keeps_draft(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    app.consent_version = 'accepted'
    current = interview()
    item = current.current_item()
    app.current_interview = current
    action = f'text:{item.id}:main'
    app.actions.bind(action, 'Старый текст'.encode())
    app.actions._payloads.clear()
    async def get_interview(_id): return current
    api.get_interview = get_interview
    text = 'Новый сохранённый текст'
    await app.submit_text(item, 'main', text)
    assert app.draft(item.id, 'main').text == text
    assert app.actions.peek(action)
    assert app.page.dialogs

@pytest.mark.asyncio
async def test_failed_audio_unlink_keeps_reference_for_retry(tmp_path: Path, monkeypatch) -> None:
    app, _, local, *_ = make_app(tmp_path)
    path = local.new_audio_path('.wav')
    Path(path).write_bytes(b'old')
    local.save_audio_draft(app.draft_key('q', 'main'), path)
    original = local.delete_audio
    monkeypatch.setattr(local, 'delete_audio', lambda _path: False)
    await app.delete_pending_audio('q', 'main')
    assert app.pending_audio_path('q', 'main') == path
    assert Path(path).exists()
    monkeypatch.setattr(local, 'delete_audio', original)
    await app.delete_pending_audio('q', 'main')
    assert app.pending_audio_path('q', 'main') is None
    assert not Path(path).exists()

@pytest.mark.asyncio
async def test_delete_uncertain_upload_resolves_then_allows_recording(tmp_path: Path) -> None:
    app, api, local, audio, *_ = make_app(tmp_path)
    current = interview()
    item = current.current_item()
    app.current_interview = current
    path = local.new_audio_path('.wav')
    Path(path).write_bytes(b'RIFF' + b'\x00' * 100)
    local.save_audio_draft(app.draft_key(item.id, 'main'), path)
    key = app.actions.bind(f'audio:{item.id}:main', Path(path).read_bytes())
    async def get_interview(_id): return current
    seen = []
    async def upload(_id, _kind, _path, *, idempotency_key):
        seen.append((Path(_path).exists(), idempotency_key))
        return answer(input_type='audio', state='transcribing')
    api.get_interview, api.create_audio_answer = get_interview, upload
    await app.delete_pending_audio(item.id, 'main')
    assert seen == []
    assert Path(path).exists()
    assert app.actions.peek(f'audio:{item.id}:main') == key
    assert app.pending_audio_path(item.id, 'main') == path

@pytest.mark.asyncio
async def test_delete_after_413_does_not_upload_and_allows_new_recording(tmp_path: Path) -> None:
    app, api, local, audio, *_ = make_app(tmp_path)
    app.current_interview = interview()
    item = app.current_interview.current_item()
    path = local.new_audio_path('.wav')
    Path(path).write_bytes(b'RIFF' + b'\x00' * 100)
    local.save_audio_draft(app.draft_key(item.id, 'main'), path)
    calls = []
    async def upload(*args, **kwargs):
        calls.append(1)
        raise ApiError('too large', status_code=413)
    api.create_audio_answer = upload
    await app.submit_audio(item, 'main', path)
    await app.delete_pending_audio(item.id, 'main')
    assert calls == [1]
    assert not Path(path).exists()
    assert app.actions.peek(f'audio:{item.id}:main') is None
    await app.start_recording(item.id, 'main')
    assert audio.recording
    await app.cancel_recording()

@pytest.mark.asyncio
async def test_delete_accepted_audio_without_reupload(tmp_path: Path) -> None:
    from dataclasses import replace
    app, api, local, *_ = make_app(tmp_path)
    current = interview()
    item = current.current_item()
    app.current_interview = current
    path = local.new_audio_path('.wav')
    Path(path).write_bytes(b'RIFF' + b'\x00' * 100)
    local.save_audio_draft(app.draft_key(item.id, 'main'), path)
    app.actions.bind(f'audio:{item.id}:main', Path(path).read_bytes())
    async def get_interview(_id):
        return replace(current, items=(replace(item, main_answer=answer(input_type='audio', state='transcribing')),))
    async def upload(*args, **kwargs):
        raise AssertionError('delete must not upload')
    api.get_interview, api.create_audio_answer = get_interview, upload
    await app.delete_pending_audio(item.id, 'main')
    assert not Path(path).exists()
    assert app.actions.peek(f'audio:{item.id}:main') is None

@pytest.mark.asyncio
@pytest.mark.parametrize('refresh_fails', [False, True])
async def test_submitted_answer_stays_closed_after_stale_interview(tmp_path: Path, refresh_fails: bool) -> None:
    from dataclasses import replace
    from aiinterview.errors import NetworkError
    app, api, *_ = make_app(tmp_path)
    app.consent_version = 'accepted'
    current = interview()
    item = replace(current.current_item(), main_answer=answer(transcript='Старый текст ответа'))
    stale = replace(current, items=(item,))
    app.current_interview = stale
    app.actions.bind('submit:a-1', 'Старый текст ответа'.encode())
    app.actions.bind('patch:a-1', 'Старый текст ответа'.encode())
    reads = 0
    async def get_interview(_id):
        nonlocal reads
        reads += 1
        if reads > 1 and refresh_fails:
            raise NetworkError('offline')
        return stale
    async def get_answer(_id):
        return answer(state='submitted', transcript='Старый текст ответа')
    api.get_interview, api.get_answer = get_interview, get_answer
    changed = 'Изменённый сохранённый ответ'
    await app.submit_transcript(item, 'main', changed)
    await app.submit_transcript(item, 'main', changed)
    assert app.draft(item.id, 'main').text == changed
    assert app.actions.peek('submit:a-1') is None
    assert app.actions.peek('patch:a-1') is None
    assert app.current_interview.item(item.id).main_answer.state == 'submitted'
    assert not any(c[0] in ('patch_answer', 'submit_answer') for c in api.calls)


@pytest.mark.asyncio
async def test_summary_history_reloads_history_from_appbar_and_button(
    tmp_path: Path,
) -> None:
    from aiinterview.ui.screens.summary import summary_screen

    app, api, *_ = make_app(tmp_path)
    app.current_interview = interview(state="completed", evaluation=True)
    app.route_stack = [
        Route("summary", {"interview_id": app.current_interview.id})
    ]

    calls: list[str] = []
    app.switch_tab = lambda name: calls.append(name)  # type: ignore[assignment]

    appbar = app._build_appbar()
    assert appbar is not None
    appbar_history = next(
        action for action in appbar.actions if action.key == "summary_history_top"
    )
    appbar_history.on_click(None)

    controls = summary_screen(app)
    button = next(
        control
        for control in controls.controls
        if getattr(control, "key", None) == "summary_to_history"
    )
    button.on_click(None)

    assert calls == ["history", "history"]
