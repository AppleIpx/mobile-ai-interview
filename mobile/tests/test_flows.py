from __future__ import annotations

from aiinterview.flows import (
    decide_item_flow,
    format_percentage,
    next_flow,
    processing_message,
    setup_available_count,
    validate_setup,
)
from aiinterview.models import Catalog, Interview


def _interview(mode: str = "training", state: str = "active") -> Interview:
    items = [
        {
            "id": "q1",
            "ordinal": 1,
            "topic_id": "t1",
            "question": "Q1",
            "state": "awaiting_main",
            "clarification": None,
            "main_answer": None,
            "clarification_answer": None,
            "evaluation": None,
        },
        {
            "id": "q2",
            "ordinal": 2,
            "topic_id": "t1",
            "question": "Q2",
            "state": "awaiting_main",
            "clarification": None,
            "main_answer": None,
            "clarification_answer": None,
            "evaluation": None,
        },
    ]
    return Interview.from_dict(
        {
            "id": "i1",
            "mode": mode,
            "specialization_id": "s1",
            "level": "junior",
            "topic_ids": ["t1"],
            "question_count": 2,
            "state": state,
            "created_at": "2026-12-05T10:00:00Z",
            "completed_at": None,
            "clarifications_used": 0,
            "items": items,
            "summary": None,
        }
    )


def test_question_flow_for_new_item() -> None:
    interview = _interview()
    flow = decide_item_flow(interview, interview.current_item())
    assert flow.route == "question"


def test_processing_flow_for_decision_pending() -> None:
    payload = _interview().items[0]
    interview = _interview()
    item = interview.items[0].__class__.from_dict(
        {
            "id": "q1",
            "ordinal": 1,
            "topic_id": "t1",
            "question": "Q1",
            "state": "decision_pending",
            "clarification": None,
            "main_answer": None,
            "clarification_answer": None,
            "evaluation": None,
        }
    )
    flow = decide_item_flow(interview, item)
    assert flow.route == "processing"
    assert flow.expect == "result"


def test_flow_for_audio_transcript_ready() -> None:
    interview = _interview()
    item = interview.items[0].__class__.from_dict(
        {
            "id": "q1",
            "ordinal": 1,
            "topic_id": "t1",
            "question": "Q1",
            "state": "awaiting_main",
            "clarification": None,
            "main_answer": {
                "id": "a1",
                "kind": "main",
                "input_type": "audio",
                "state": "transcript_ready",
                "transcript": "Текст",
                "error": None,
            },
            "clarification_answer": None,
            "evaluation": None,
        }
    )
    flow = decide_item_flow(interview, item)
    assert flow.route == "transcript"
    assert flow.kind == "main"


def test_flow_for_clarification() -> None:
    interview = _interview(mode="interview")
    item = interview.items[0].__class__.from_dict(
        {
            "id": "q1",
            "ordinal": 1,
            "topic_id": "t1",
            "question": "Q1",
            "state": "awaiting_clarification",
            "clarification": "Что именно вы имели в виду?",
            "main_answer": None,
            "clarification_answer": None,
            "evaluation": None,
        }
    )
    assert decide_item_flow(interview, item).route == "clarification"


def test_next_flow_moves_to_next_question() -> None:
    interview = _interview()
    item = interview.items[0].__class__.from_dict(
        {
            "id": "q1",
            "ordinal": 1,
            "topic_id": "t1",
            "question": "Q1",
            "state": "evaluated",
            "clarification": None,
            "main_answer": None,
            "clarification_answer": None,
            "evaluation": None,
        }
    )
    from aiinterview.models import Interview as I

    updated = I.from_dict(
        {
            "id": interview.id,
            "mode": interview.mode,
            "specialization_id": interview.specialization_id,
            "level": interview.level,
            "topic_ids": list(interview.topic_ids),
            "question_count": interview.question_count,
            "state": "active",
            "created_at": "2026-12-05T10:00:00Z",
            "completed_at": None,
            "clarifications_used": 0,
            "items": [
                {
                    "id": "q1",
                    "ordinal": 1,
                    "topic_id": "t1",
                    "question": "Q1",
                    "state": "evaluated",
                    "clarification": None,
                    "main_answer": None,
                    "clarification_answer": None,
                    "evaluation": None,
                },
                {
                    "id": "q2",
                    "ordinal": 2,
                    "topic_id": "t1",
                    "question": "Q2",
                    "state": "awaiting_main",
                    "clarification": None,
                    "main_answer": None,
                    "clarification_answer": None,
                    "evaluation": None,
                },
            ],
            "summary": None,
        }
    )
    flow = next_flow(updated)
    assert flow.route == "question"


def test_closed_interview_goes_to_summary() -> None:
    interview = _interview(state="completed")
    flow = decide_item_flow(interview, interview.items[0])
    assert flow.route == "summary"


def test_processing_messages_and_percentage() -> None:
    assert "аудио" in processing_message("main_processing").lower()
    assert "оцениваем" in processing_message("evaluation_pending").lower()
    assert format_percentage(None) == "—"
    assert format_percentage(70.0) == "70%"
    assert format_percentage(70.5) == "70.5%"


def _catalog() -> Catalog:
    return Catalog.from_dict(
        {
            "levels": ["junior", "middle", "senior"],
            "specializations": [
                {
                    "id": "s1",
                    "slug": "backend",
                    "name": "Backend",
                    "topics": [
                        {
                            "id": "t1",
                            "slug": "sql",
                            "name": "SQL",
                            "technology": {"id": "tech1", "slug": "pg", "name": "PostgreSQL"},
                            "available_count": 3,
                        },
                        {
                            "id": "t2",
                            "slug": "redis",
                            "name": "Redis",
                            "technology": {"id": "tech2", "slug": "redis", "name": "Redis"},
                            "available_count": 2,
                        },
                    ],
                }
            ],
        }
    )


def test_setup_available_count_and_validation() -> None:
    catalog = _catalog()
    assert setup_available_count(catalog, "s1", ["t1", "t2"]) == 5
    assert (
        validate_setup(
            mode="training",
            specialization_id="s1",
            level="junior",
            topic_ids=["t1"],
            question_count=2,
            available_count=3,
        )
        is None
    )
    assert "ровно одну" in (
        validate_setup(
            mode="training",
            specialization_id="s1",
            level="junior",
            topic_ids=["t1", "t2"],
            question_count=2,
            available_count=5,
        )
        or ""
    )
    assert "Недостаточно" in (
        validate_setup(
            mode="interview",
            specialization_id="s1",
            level="junior",
            topic_ids=["t2"],
            question_count=5,
            available_count=2,
        )
        or ""
    )
    assert "нет доступных" in (
        validate_setup(
            mode="interview",
            specialization_id="s1",
            level="junior",
            topic_ids=["t1"],
            question_count=1,
            available_count=0,
        )
        or ""
    )
