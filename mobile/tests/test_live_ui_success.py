"""Live UI success path on Android AVD with real GigaChat.

Запуск:
    flet test android --device-id emulator-5556 -- -m live_ui_success -s

Проверяет регистрацию, consent, training, оценку и критерии, следующий вопрос,
partial-итог, историю и экран статистики (P7-агрегаты зависят от deployed
backend; экран проверяется отдельно). Failed/retry проверяется в
tests/test_live_ui.py без credentials.
"""

from __future__ import annotations

import os
import time
import uuid

import pytest

try:
    import flet.testing as ftt
except ImportError:  # unit-окружение
    ftt = None

pytestmark = [
    pytest.mark.live_ui_success,
    pytest.mark.skipif(
        os.environ.get("FLET_TEST_DEVICE_MODE", "").lower() not in ("1", "true"),
        reason="live UI требует flet test android (device mode)",
    ),
]


async def _pump(tester, ms: int = 500) -> None:
    await tester.pump(ms)


async def _wait_either(tester, keys: list[str], timeout: float = 120.0) -> str | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        await _pump(tester, 500)
        for key in keys:
            if (await tester.find_by_key(key)).count:
                return key
    return None


async def _wait_key(tester, key: str, timeout: float = 120.0) -> bool:
    return await _wait_either(tester, [key], timeout) == key


async def _tap_key(tester, key: str, timeout: float = 60.0) -> None:
    assert await _wait_key(tester, key, timeout), f"не найден ключ {key}"
    for attempt in range(3):
        try:
            await _pump(tester, 250)
            await tester.tap(await tester.find_by_key(key))
            await _pump(tester, 900)
            return
        except Exception:  # noqa: BLE001
            if attempt == 2:
                raise
            await _pump(tester, 1200)


async def _tap_text(tester, text: str, timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    finder = None
    while time.monotonic() < deadline:
        await _pump(tester, 500)
        finder = await tester.find_by_text(text)
        if finder.count:
            break
    assert finder is not None and finder.count, f"не найден текст {text}"
    await tester.tap(finder)
    await _pump(tester, 900)


async def _confirm(tester) -> None:
    assert await _wait_key(tester, "confirm_ok", 30), "нет диалога подтверждения"
    await _tap_key(tester, "confirm_ok")


async def _register_and_consent(tester) -> None:
    new_account = (await tester.find_by_key("login_title")).count > 0
    if new_account:
        await _tap_key(tester, "login_register_link")
        email = f"p6ok{int(time.time())}@example.com"
        await tester.enter_text(await tester.find_by_key("register_name"), "P6 OK")
        await tester.enter_text(await tester.find_by_key("register_email"), email)
        await tester.enter_text(
            await tester.find_by_key("register_password"), f"Zx9!{uuid.uuid4().hex[:12]}Aa"
        )
        await _tap_key(tester, "register_submit")
    # Registration renders Home briefly before opening the consent screen.
    expected = ["consent_accept"] if new_account else ["consent_accept", "home_start_training"]
    reached = await _wait_either(tester, expected, timeout=120)
    assert reached is not None, "не дошли до consent/home"
    if reached == "consent_accept":
        await _tap_key(tester, "consent_accept")
        assert await _wait_key(tester, "home_start_training", 60)


async def _start_training(tester) -> None:
    await _tap_key(tester, "home_start_training")
    assert await _wait_key(tester, "setup_mode", 120), "setup не открылся"
    assert await _wait_key(tester, "setup_topic_option_1", 120), "нет тем"
    await _tap_key(tester, "setup_topic_option_1")
    # 5 -> 3, чтобы не было тихого уменьшения при available_count=3.
    await _tap_key(tester, "setup_count_minus")
    await _tap_key(tester, "setup_count_minus")
    await _tap_key(tester, "setup_submit")
    assert await _wait_key(tester, "question_text", 120), "вопрос не открылся"


async def test_live_success_flow(flet_app: "ftt.FletTestApp") -> None:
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
    await _register_and_consent(tester)

    await _start_training(tester)
    await tester.enter_text(
        await tester.find_by_key("question_text"),
        "Индекс ускоряет поиск по ключу, но занимает дополнительное место "
        "и увеличивает стоимость вставки и обновления данных.",
    )
    await _pump(tester, 800)
    await _tap_key(tester, "question_send_top")
    assert await _wait_key(tester, "processing_state", 60), "нет экрана обработки"
    reached = await _wait_either(
        tester,
        ["result_next", "result_summary", "result_back_question", "processing_error"],
        timeout=300,
    )
    assert reached in {"result_next", "result_summary", "result_back_question"}, (
        f"оценка не появилась: {reached}"
    )
    assert (await tester.find_by_text("Оценка ответа")).count >= 1
    assert (await tester.find_by_text("Критерии")).count >= 1
    assert (await tester.find_by_text_containing("из 100")).count >= 1

    if reached == "result_next":
        await _tap_key(tester, "result_next_top")
        assert await _wait_key(tester, "question_text", 60), "нет следующего вопроса"
        await _tap_key(tester, "question_finish")
        await _confirm(tester)
    else:
        await _tap_key(tester, "result_summary")

    assert await _wait_key(tester, "summary_counts", 60), "нет итога"
    assert (await tester.find_by_text("Частичный результат")).count >= 1

    await _tap_key(tester, "summary_history_top")
    assert await _wait_key(tester, "history_filter", 60), "нет истории"
    assert (await tester.find_by_text_containing("Частичный")).count >= 1

    nav = await tester.find_by_text("Статистика")
    assert nav.count >= 1
    await tester.tap(nav.last)
    stats = await _wait_either(
        tester, ["statistics_summary", "statistics_empty", "statistics_error"], 60
    )
    assert stats is not None, "экран статистики не открылся"
    if "P8_UI_ORIGIN" in os.environ:
        assert stats == "statistics_summary"
    elif stats == "statistics_empty":
        print("live success: statistics empty (P7 analytics not in deployed backend)")

    nav = await tester.find_by_text("Профиль")
    assert nav.count >= 1
    await tester.tap(nav.last)
    assert await _wait_key(tester, "profile_theme", 30)
    await _tap_key(tester, "profile_logout_top")
    await _confirm(tester)
    assert await _wait_key(tester, "login_title", 60), "logout не вернул вход"
