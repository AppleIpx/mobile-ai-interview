from __future__ import annotations

from pathlib import Path

import pytest

from aiinterview.app import ProcessingState, Route
from aiinterview.errors import NetworkError
from aiinterview.models import Interview
from conftest import FakeSleep
from fakes import make_app


def _interview(
    *,
    mode: str = "training",
    state: str = "active",
    item_state: str = "evaluation_pending",
    question_count: int = 1,
) -> Interview:
    items = []
    for index in range(question_count):
        items.append(
            {
                "id": f"i-1-q{index + 1}",
                "ordinal": index + 1,
                "topic_id": "t-1",
                "question": f"Вопрос {index + 1}",
                "state": item_state if index == 0 else "awaiting_main",
                "clarification": None,
                "main_answer": None,
                "clarification_answer": None,
                "evaluation": None,
            }
        )
    return Interview.from_dict(
        {
            "id": "i-1",
            "mode": mode,
            "specialization_id": "s-1",
            "level": "junior",
            "topic_ids": ["t-1"],
            "question_count": question_count,
            "state": state,
            "created_at": "2026-12-05T10:00:00Z",
            "completed_at": None,
            "clarifications_used": 0,
            "items": items,
            "summary": None,
        }
    )


def _prepare(app, *, expect: str = "result", kind: str = "main"):
    app.processing = ProcessingState(
        interview_id="i-1",
        item_id="i-1-q1",
        kind=kind,
        expect=expect,
        message="Обработка",
    )
    app.route_stack = [Route("processing")]
    app._poll_cancelled = False
    app._sleep = FakeSleep()
    routes: list[tuple[str, dict]] = []

    def replace(name, **params):
        routes.append((name, params))

    app.replace_route = replace
    return routes


@pytest.mark.asyncio
async def test_training_evaluated_routes_to_immediate_result(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    routes = _prepare(app)
    api.interview_sequence = [
        _interview(item_state="evaluation_pending"),
        _interview(item_state="evaluated"),
    ]
    await app._poll_loop()
    assert routes and routes[-1][0] == "result"
    assert routes[-1][1]["item_id"] == "i-1-q1"
    assert app.processing is None
    assert app._sleep.delays == [2.0]


@pytest.mark.asyncio
async def test_interview_evaluated_routes_to_next_question(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    routes = _prepare(app)
    two_items = _interview(mode="interview", item_state="evaluated", question_count=2)
    api.interview_sequence = [two_items]
    await app._poll_loop()
    assert routes and routes[-1][0] == "question"


@pytest.mark.asyncio
async def test_clarification_state_routes_to_clarification(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    routes = _prepare(app, expect="result")
    api.interview_sequence = [_interview(mode="interview", item_state="awaiting_clarification")]
    await app._poll_loop()
    assert routes[-1][0] == "clarification"


@pytest.mark.asyncio
async def test_transcript_ready_routes_to_transcript(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    routes = _prepare(app, expect="transcript")
    payload = {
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
                "state": "awaiting_main",
                "clarification": None,
                "main_answer": {
                    "id": "a-1",
                    "kind": "main",
                    "input_type": "audio",
                    "state": "transcript_ready",
                    "transcript": "Текст",
                    "error": None,
                },
                "clarification_answer": None,
                "evaluation": None,
            }
        ],
        "summary": None,
    }
    api.interview_sequence = [Interview.from_dict(payload)]
    await app._poll_loop()
    assert routes[-1] == ("transcript", {"item_id": "i-1-q1", "kind": "main"})


@pytest.mark.asyncio
async def test_failed_item_stops_polling_with_retry(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    _prepare(app)
    api.interview_sequence = [_interview(item_state="failed")]
    await app._poll_loop()
    assert app.processing is not None
    assert app.processing.failed is True
    assert app.processing.action_retry is True


@pytest.mark.asyncio
async def test_network_errors_keep_polling_with_backoff(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    routes = _prepare(app)
    api.interview_errors = [NetworkError("down")]
    api.interview_sequence = [_interview(item_state="evaluated")]
    await app._poll_loop()
    assert routes[-1][0] == "result"
    assert app._sleep.delays and app._sleep.delays[0] >= 2.0


@pytest.mark.asyncio
async def test_long_processing_backoff_caps_at_15_seconds(tmp_path: Path) -> None:
    app, api, *_ = make_app(tmp_path)
    _prepare(app)
    api.interview_sequence = [_interview(item_state="evaluation_pending") for _ in range(40)]
    await app._poll_loop()
    delays = app._sleep.delays
    assert delays
    assert max(delays) == 15.0
    assert all(delay >= 2.0 for delay in delays)

@pytest.mark.asyncio
async def test_polling_recovers_from_rate_limit(tmp_path: Path) -> None:
    from aiinterview.errors import RateLimited
    app, api, *_ = make_app(tmp_path)
    routes = _prepare(app)
    calls = 0
    async def get_interview(_id):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RateLimited('wait', retry_after=7)
        return _interview(item_state='evaluated')
    api.get_interview = get_interview
    await app._poll_loop()
    assert calls == 2
    assert app._sleep.delays == [7.0]
    assert routes[-1][0] == 'result'
