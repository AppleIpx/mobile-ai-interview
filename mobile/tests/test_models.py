from __future__ import annotations

import pytest

from aiinterview.models import (
    Catalog,
    CatalogIndex,
    Interview,
    InterviewPage,
    Statistics,
)


def _interview_payload() -> dict:
    return {
        "id": "i-1",
        "mode": "training",
        "specialization_id": "s-1",
        "level": "junior",
        "topic_ids": ["t-1"],
        "question_count": 2,
        "state": "active",
        "created_at": "2026-12-05T10:00:00Z",
        "completed_at": None,
        "clarifications_used": 0,
        "items": [
            {
                "id": "i-1-q1",
                "ordinal": 1,
                "topic_id": "t-1",
                "question": "Что такое индекс?",
                "state": "evaluated",
                "clarification": None,
                "main_answer": {
                    "id": "a-1",
                    "kind": "main",
                    "input_type": "text",
                    "state": "submitted",
                    "transcript": "Индекс ускоряет поиск.",
                    "error": None,
                },
                "clarification_answer": None,
                "evaluation": {
                    "score": 80,
                    "max_score": 100,
                    "criteria": [
                        {
                            "id": "correctness",
                            "level": 2,
                            "points": 40,
                            "evidence": "Верно",
                        }
                    ],
                    "errors": [],
                    "strengths": ["Ясно"],
                    "recommendations": ["Упомянуть цену записи"],
                    "reference_answer": "Эталон",
                    "alternative_answers": ["Альтернатива"],
                },
            },
            {
                "id": "i-1-q2",
                "ordinal": 2,
                "topic_id": "t-1",
                "question": "Что такое транзакция?",
                "state": "awaiting_main",
                "clarification": None,
                "main_answer": None,
                "clarification_answer": None,
                "evaluation": None,
            },
        ],
        "summary": None,
    }


def test_interview_parsing_and_current_item() -> None:
    interview = Interview.from_dict(_interview_payload())
    assert interview.id == "i-1"
    assert interview.is_active
    assert interview.created_at is not None
    assert interview.current_item() is not None
    assert interview.current_item().id == "i-1-q2"
    assert interview.items[0].evaluation.score == 80
    assert interview.items[0].main_answer.transcript == "Индекс ускоряет поиск."


def test_interview_current_item_none_when_all_terminal() -> None:
    payload = _interview_payload()
    payload["items"][1]["state"] = "skipped"
    interview = Interview.from_dict(payload)
    assert interview.current_item() is None
    assert [item.id for item in interview.ordered_items()] == ["i-1-q1", "i-1-q2"]


def test_closed_interview_summary() -> None:
    payload = _interview_payload()
    payload["state"] = "partial"
    payload["summary"] = {
        "score": 80,
        "max_score": 100,
        "percentage": 80.0,
        "evaluated_count": 1,
        "skipped_count": 1,
        "failed_count": 0,
        "unanswered_count": 0,
    }
    interview = Interview.from_dict(payload)
    assert interview.is_closed
    assert interview.summary.percentage == 80.0


def test_catalog_index_and_counts() -> None:
    catalog = Catalog.from_dict(
        {
            "levels": ["junior", "middle", "senior"],
            "specializations": [
                {
                    "id": "s-1",
                    "slug": "backend",
                    "name": "Backend",
                    "topics": [
                        {
                            "id": "t-1",
                            "slug": "sql",
                            "name": "SQL",
                            "technology": {
                                "id": "tech-1",
                                "slug": "postgresql",
                                "name": "PostgreSQL",
                            },
                            "available_count": 3,
                        }
                    ],
                }
            ],
        }
    )
    assert catalog.topic_name("t-1") == "SQL"
    index = CatalogIndex.from_catalogs([catalog])
    assert index.specializations["s-1"] == "Backend"
    assert index.topics["t-1"] == "SQL"
    assert index.technologies["tech-1"] == "PostgreSQL"


def test_interview_page_and_statistics_parsing() -> None:
    page = InterviewPage.from_dict(
        {"items": [_interview_payload()], "next_cursor": "c1"}
    )
    assert page.next_cursor == "c1"
    assert len(page.items) == 1

    statistics = Statistics.from_dict(
        {
            "completed_interviews": 2,
            "series": [
                {
                    "interview_id": "i-1",
                    "completed_at": "2026-12-05T10:00:00Z",
                    "percentage": 70,
                    "specialization_id": "s-1",
                }
            ],
            "topics": [
                {
                    "topic_id": "t-1",
                    "technology_id": "tech-1",
                    "answers_count": 3,
                    "percentage": 55.5,
                    "status": "weak",
                    "recommendations": ["Повторить индексы"],
                }
            ],
            "technologies": [
                {"technology_id": "tech-1", "answers_count": 3, "percentage": 55.5}
            ],
        }
    )
    assert statistics.completed_interviews == 2
    assert statistics.topics[0].status == "weak"
    assert statistics.technologies[0].percentage == 55.5


def test_unknown_fields_are_ignored() -> None:
    payload = _interview_payload()
    payload["unknown"] = {"nested": True}
    interview = Interview.from_dict(payload)
    assert interview.id == "i-1"
