"""Live UI E2E на Android AVD через реальное приложение и backend.

Запуск только в device mode:
    flet test android --device-id emulator-5556 -- -m live_ui -s

Не использует mock API: приложение ходит в реальный HTTPS backend. Если
GigaChat не сконфигурирован, сценарий доходит до failed и проверяет retry,
итог cancelled, историю, профиль и голосовую запись.
"""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path

import pytest

try:
    import flet.testing as ftt
except ImportError:  # unit-окружение
    ftt = None

pytestmark = [
    pytest.mark.live_ui,
    pytest.mark.skipif(
        os.environ.get("FLET_TEST_DEVICE_MODE", "").lower() not in ("1", "true"),
        reason="live UI требует flet test android (device mode)",
    ),
]


async def _pump(tester, ms: int = 500) -> None:
    await tester.pump(ms)


async def _save_shot(tester, name: str) -> None:
    try:
        data = await tester.take_screenshot(name)
        target_dir = (
            Path(os.environ["P8_UI_SCREENSHOTS"])
            if "P8_UI_ORIGIN" in os.environ
            else Path("../experiments/p6/artifacts/screenshots")
        )
        target = target_dir / f"{name}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        print(f"live screenshot: {target}")
    except Exception as exc:  # noqa: BLE001
        print(f"live screenshot failed: {type(exc).__name__}")


async def _wait_finder(tester, finder, timeout: float = 180.0, label: str = "") -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        await _pump(tester, 500)
        if (await finder()).count:
            return True
    print(f"wait timeout: {label}")
    return False


async def _wait_key(tester, key: str, timeout: float = 180.0) -> bool:
    return await _wait_finder(
        tester, lambda: tester.find_by_key(key), timeout=timeout, label=key
    )


async def _wait_text(tester, text: str, timeout: float = 180.0) -> bool:
    return await _wait_finder(
        tester, lambda: tester.find_by_text(text), timeout=timeout, label=text
    )


async def _wait_text_containing(tester, text: str, timeout: float = 60.0) -> bool:
    return await _wait_finder(
        tester,
        lambda: tester.find_by_text_containing(text),
        timeout=timeout,
        label=f"~{text}",
    )


async def _wait_either(
    tester, keys: list[str], timeout: float = 120.0
) -> str | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        await _pump(tester, 500)
        for key in keys:
            if (await tester.find_by_key(key)).count:
                return key
    return None


async def _tap_key(tester, key: str, timeout: float = 60.0) -> None:
    assert await _wait_key(tester, key, timeout), f"не найден ключ {key}"
    for attempt in range(3):
        try:
            await _pump(tester, 250)
            await tester.tap(await tester.find_by_key(key))
            await _pump(tester, 900)
            return
        except Exception:  # noqa: BLE001 - Flutter может не успеть layout
            if attempt == 2:
                raise
            await _pump(tester, 1200)


async def _tap_text(tester, text: str, timeout: float = 60.0) -> None:
    assert await _wait_text(tester, text, timeout), f"не найден текст {text}"
    for attempt in range(3):
        try:
            await _pump(tester, 250)
            await tester.tap(await tester.find_by_text(text))
            await _pump(tester, 900)
            return
        except Exception:  # noqa: BLE001
            if attempt == 2:
                raise
            await _pump(tester, 1200)


async def _confirm(tester) -> None:
    assert await _wait_key(tester, "confirm_ok", 30), "нет диалога подтверждения"
    for attempt in range(3):
        try:
            await _pump(tester, 250)
            await tester.tap(await tester.find_by_key("confirm_ok"))
            await _pump(tester, 1000)
            return
        except Exception:  # noqa: BLE001
            if attempt == 2:
                raise
            await _pump(tester, 1200)


async def _finish_current(tester) -> bool:
    """Завершает активный вопрос/обработку, если приложение восстановило сессию."""
    if (await tester.find_by_key("processing_error")).count:
        await _tap_key(tester, "processing_finish")
        await _confirm(tester)
        return True
    if (await tester.find_by_key("question_finish")).count:
        await _tap_key(tester, "question_finish")
        await _confirm(tester)
        return True
    if (await tester.find_by_key("home_continue")).count:
        await _tap_key(tester, "home_continue")
        await _pump(tester, 2000)
        if (await tester.find_by_key("question_finish")).count:
            await _tap_key(tester, "question_finish")
            await _confirm(tester)
            return True
        if (await tester.find_by_key("processing_finish")).count:
            await _tap_key(tester, "processing_finish")
            await _confirm(tester)
            return True
    if (await tester.find_by_key("summary_home_button")).count:
        await _tap_key(tester, "summary_home_button")
        return True
    return False


async def _to_home(tester) -> None:
    if (await tester.find_by_key("home_start_training")).count or (
        await tester.find_by_key("home_continue")
    ).count:
        return
    # AppBar back всегда виден (в отличие от кнопок внизу длинного экрана).
    if (await tester.find_by_key("appbar_back")).count:
        await _tap_key(tester, "appbar_back")
        if await _wait_either(tester, ["home_start_training", "home_continue"], 30):
            return
    if (await tester.find_by_key("summary_home_button")).count:
        await _tap_key(tester, "summary_home_button")
        await _wait_either(tester, ["home_start_training", "home_continue"], 30)


async def _ensure_authenticated(tester) -> str:
    if (await tester.find_by_key("login_title")).count:
        await _tap_key(tester, "login_register_link")
        email = f"p6live{int(time.time())}@example.com"
        await tester.enter_text(await tester.find_by_key("register_name"), "P6 Live")
        await tester.enter_text(await tester.find_by_key("register_email"), email)
        await tester.enter_text(
            await tester.find_by_key("register_password"), f"Zx9!{uuid.uuid4().hex[:12]}Aa"
        )
        await _tap_key(tester, "register_submit")
        status = "new"
    else:
        email = "existing-session"
        status = "existing"
    # Registration renders Home briefly before opening the consent screen.
    expected = ["consent_accept"] if status == "new" else ["consent_accept", "home_start_training"]
    reached = await _wait_either(tester, expected, timeout=120)
    assert reached is not None, "регистрация не дошла до consent/home"
    if reached == "consent_accept":
        await _tap_key(tester, "consent_accept")
        assert await _wait_key(tester, "home_start_training", 60), "consent не принят"
    return status


async def _start_training(tester) -> None:
    await _tap_key(tester, "home_start_training")
    assert await _wait_key(tester, "setup_mode", 120), "setup не открылся"
    if await _wait_key(tester, "setup_loading", 5):
        await _pump(tester, 1500)
    assert await _wait_key(tester, "setup_topic_option_1", 120), "нет тем в setup"
    await _tap_key(tester, "setup_topic_option_1")
    # По умолчанию 5 вопросов, у темы доступно 3: уменьшаем явно (без тихого автосокращения).
    await _tap_key(tester, "setup_count_minus")
    await _tap_key(tester, "setup_count_minus")
    print(
        "setup validation after topic:",
        (await tester.find_by_key("setup_validation")).count,
        "shortage:",
        (await tester.find_by_key("setup_shortage")).count,
    )
    await _save_shot(tester, "live-setup-after-topic")
    await _tap_key(tester, "setup_submit")
    await _pump(tester, 3000)
    print(
        "after submit: question_text",
        (await tester.find_by_key("question_text")).count,
        "app_error",
        (await tester.find_by_key("app_error")).count,
        "setup_validation",
        (await tester.find_by_key("setup_validation")).count,
        "processing",
        (await tester.find_by_key("processing_state")).count,
    )
    await _save_shot(tester, "live-after-submit")
    reached = await _wait_either(
        tester, ["question_text", "app_error", "summary_counts"], timeout=120
    )
    assert reached == "question_text", f"вопрос не открылся: {reached}"


async def _text_scenario(tester) -> None:
    print("live: text scenario")
    await _start_training(tester)
    await tester.enter_text(
        await tester.find_by_key("question_text"),
        "Индекс ускоряет поиск по ключу, но требует дополнительного места "
        "и замедляет вставку и обновление данных.",
    )
    await _pump(tester, 1000)
    await _save_shot(tester, "live-question-filled")
    await _tap_key(tester, "question_send_top")
    await _pump(tester, 2000)
    print(
        "after send: processing_state",
        (await tester.find_by_key("processing_state")).count,
        "processing_error",
        (await tester.find_by_key("processing_error")).count,
        "app_error",
        (await tester.find_by_key("app_error")).count,
        "question_text",
        (await tester.find_by_key("question_text")).count,
    )
    await _save_shot(tester, "live-after-send")
    assert await _wait_finder(
        tester,
        lambda: tester.find_by_key("processing_state"),
        timeout=60,
        label="processing",
    ) or (await tester.find_by_key("processing_error")).count, "нет экрана обработки"
    assert await _wait_key(tester, "processing_error", 240), "оценка не завершилась failed"
    await _tap_key(tester, "processing_retry")
    assert await _wait_key(tester, "processing_state", 30) or (
        await tester.find_by_key("processing_error")
    ).count
    assert await _wait_key(tester, "processing_error", 240), "retry не завершился failed"
    await _tap_key(tester, "processing_finish")
    await _confirm(tester)
    assert await _wait_key(tester, "summary_counts", 60), "нет итога"
    assert (await tester.find_by_text("Сессия отменена")).count >= 1


async def _voice_scenario(tester) -> None:
    print("live: voice scenario")
    await _to_home(tester)
    await _start_training(tester)
    await _tap_text(tester, "Голос")
    assert await _wait_key(tester, "question_record", 30), "нет кнопки записи"
    started = None
    for _attempt in range(3):
        if (await tester.find_by_key("question_stop_record")).count:
            started = "question_stop_record"
            break
        if (await tester.find_by_key("question_permission_error")).count:
            started = "question_permission_error"
            break
        await _tap_key(tester, "question_record")
        started = await _wait_either(
            tester, ["question_stop_record", "question_permission_error"], timeout=20
        )
        if started:
            break
    if started == "question_permission_error":
        print("live: microphone permission denied -> text fallback")
        await _tap_key(tester, "question_text_fallback")
        assert await _wait_key(tester, "question_text", 30)
        await _finish_current(tester)
        return
    assert started == "question_stop_record", "запись не началась"
    await _pump(tester, 2500)
    await _tap_key(tester, "question_stop_record")
    assert await _wait_key(tester, "question_audio_ready", 30), "нет готовой записи"
    await _tap_key(tester, "question_play")
    await _pump(tester, 1500)
    await _tap_key(tester, "question_delete_audio")
    assert await _wait_key(tester, "question_record", 30), "удаление не вернуло запись"
    await _tap_key(tester, "question_record")
    assert await _wait_key(tester, "question_stop_record", 30)
    await _pump(tester, 1500)
    await _tap_key(tester, "question_stop_record")
    assert await _wait_key(tester, "question_audio_ready", 30)
    await _tap_key(tester, "question_rerecord")
    assert await _wait_key(tester, "question_stop_record", 30)
    await _pump(tester, 1500)
    await _tap_key(tester, "question_stop_record")
    assert await _wait_key(tester, "question_audio_ready", 30)
    await _tap_key(tester, "question_upload")
    if await _wait_key(tester, "transcript_text", 240):
        print("live: transcript ready")
        await _tap_key(tester, "transcript_submit")
        assert await _wait_key(tester, "processing_error", 240) or (
            await tester.find_by_key("summary_counts")
        ).count
    else:
        assert await _wait_key(tester, "processing_error", 240) or (
            await tester.find_by_key("summary_counts")
        ).count, "голосовой ответ не завершился"
    if (await tester.find_by_key("processing_error")).count:
        await _tap_key(tester, "processing_finish")
        await _confirm(tester)


async def _profile_scenario(tester) -> None:
    print("live: profile scenario")
    await _to_home(tester)
    assert await _wait_either(tester, ["home_start_training", "home_continue"], 60)
    nav = await tester.find_by_text("Профиль")
    assert nav.count >= 1, "нет вкладки Профиль"
    await tester.tap(nav.last)
    assert await _wait_key(tester, "profile_theme", 30), "профиль не открылся"
    await _tap_text(tester, "Тёмная")
    await _pump(tester, 1000)
    await _tap_key(tester, "profile_check_backend")
    assert await _wait_key(tester, "profile_connection_message", 60), "нет результата проверки backend"
    assert (await tester.find_by_text("Соединение установлено.")).count >= 1
    await _tap_key(tester, "profile_logout_top")
    await _confirm(tester)
    assert await _wait_key(tester, "login_title", 60), "logout не вернул вход"


async def test_live_flow(flet_app: "ftt.FletTestApp") -> None:
    tester = flet_app.tester
    await _pump(tester, 1000)
    if "P8_UI_ORIGIN" in os.environ:
        origin = os.environ["P8_UI_ORIGIN"]
        assert await _wait_key(tester, "login_title", 60)
        await tester.enter_text(await tester.find_by_key("profile_backend_url"), origin)
        await _tap_key(tester, "profile_check_backend")
        assert await _wait_key(tester, "profile_connection_message", 60)
        assert (await tester.find_by_text("Соединение установлено.")).count == 1
        assert (await tester.find_by_text(origin)).count == 1
        await _tap_key(tester, "profile_save_backend")
        assert await _wait_key(tester, "profile_connection_message", 60)
        for _ in range(60):
            if (await tester.find_by_text("Адрес сохранён, соединение установлено.")).count:
                break
            await _pump(tester, 1000)
        else:
            raise AssertionError("controlled origin was not saved")
    assert await _wait_key(tester, "login_title", 60) or await _wait_key(
        tester, "home_start_training", 10
    ), "стартовый экран не появился"
    await _finish_current(tester)
    await _ensure_authenticated(tester)
    await _text_scenario(tester)
    await _voice_scenario(tester)
    await _profile_scenario(tester)
