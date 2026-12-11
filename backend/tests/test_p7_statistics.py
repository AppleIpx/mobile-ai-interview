"""P7: статистика владельца, окна последних 20 и контракт ``/statistics``."""

from __future__ import annotations

import copy
import itertools
import uuid
from datetime import datetime, timedelta, timezone as dt_timezone

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.analytics.services import build_statistics
from apps.catalog.models import (
    Question,
    QuestionRevision,
    Specialization,
    Technology,
    Topic,
)
from apps.evaluation.models import Evaluation
from apps.evaluation.scoring import validate_payload
from apps.interviews.models import (
    Answer,
    AnswerKind,
    AnswerState,
    Interview,
    InterviewItem,
    InterviewState,
    ItemState,
)
from tests.openapi_support import OpenAPIValidator
from tests.p5_support import p5_rubric

BASE = datetime(2026, 1, 1, 12, 0, tzinfo=dt_timezone.utc)
CRITERIA_IDS = ("correctness", "completeness", "principles", "terminology")
PASSWORD = "TestPass12345"

# Score рубрики всегда кратен 5; карта подбирает levels, дающие нужный балл.
_SCORE_LEVELS: dict[int, tuple[int, int, int, int]] = {}
for _levels in itertools.product(range(3), repeat=4):
    _normalized = validate_payload(
        {
            "criteria": [
                {"id": criterion_id, "level": level, "evidence": "e"}
                for criterion_id, level in zip(CRITERIA_IDS, _levels)
            ]
        }
    )
    _SCORE_LEVELS.setdefault(_normalized["score"], _levels)


def make_raw(score: int, recommendations: list[str] | None = None) -> dict:
    levels = _SCORE_LEVELS[score]
    raw = validate_payload(
        {
            "criteria": [
                {"id": criterion_id, "level": level, "evidence": "e"}
                for criterion_id, level in zip(CRITERIA_IDS, levels)
            ],
            "errors": [],
            "strengths": [],
            "recommendations": recommendations or [],
        }
    )
    assert raw["score"] == score
    return raw


def make_levels_raw(
    levels: tuple[int, int, int, int],
    recommendations: list[str] | None = None,
) -> dict:
    raw = validate_payload(
        {
            "criteria": [
                {"id": criterion_id, "level": level, "evidence": "e"}
                for criterion_id, level in zip(CRITERIA_IDS, levels)
            ],
            "errors": [],
            "strengths": [],
            "recommendations": recommendations or [],
        }
    )
    return raw


def rubric_variant(prefix: str) -> dict:
    rubric = copy.deepcopy(p5_rubric())
    for criterion in rubric["criteria"]:
        criterion["title"] = f"{prefix} {criterion['title']}"
        for entry in criterion["levels"].values():
            entry["descriptor"] = f"{prefix} {entry['descriptor']}"
    return rubric


def recommendation_snapshot(
    *,
    revision_id=None,
    sources: list[dict] | None = None,
    rubric: dict | None = None,
    text: str = "Вопрос?",
) -> dict:
    snapshot = {
        "text": text,
        "reference_answer": "Эталон.",
        "rubric": rubric if rubric is not None else p5_rubric(),
    }
    if revision_id is not None:
        snapshot["revision_id"] = str(revision_id)
    if sources is not None:
        snapshot["sources"] = sources
    return snapshot


def offset(minutes: int = 0) -> datetime:
    return BASE + timedelta(minutes=minutes)


class StatisticsFixture(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email="stats-owner@example.com", password=PASSWORD, name="Owner"
        )
        self.other = get_user_model().objects.create_user(
            email="stats-other@example.com", password=PASSWORD, name="Other"
        )
        self.specialization = Specialization.objects.create(
            slug="backend", name="Backend"
        )
        self.other_specialization = Specialization.objects.create(
            slug="frontend", name="Frontend"
        )
        self.technology = Technology.objects.create(slug="python", name="Python")
        self.topic = Topic.objects.create(
            technology=self.technology, slug="types", name="Типы"
        )

    def make_topic(self, slug: str, technology: Technology | None = None) -> Topic:
        return Topic.objects.create(
            technology=technology or self.technology, slug=slug, name=slug
        )

    def make_interview(
        self,
        *,
        completed_at: datetime | None,
        state: str = InterviewState.COMPLETED,
        user=None,
        specialization: Specialization | None = None,
        created_at: datetime | None = None,
        mode: str = "interview",
    ) -> Interview:
        return Interview.objects.create(
            owner=user or self.user,
            specialization=specialization or self.specialization,
            level="junior",
            mode=mode,
            question_count=1,
            state=state,
            completed_at=completed_at,
            created_at=created_at or completed_at or offset(),
        )

    def add_evaluation(
        self,
        interview: Interview,
        *,
        score: int = 0,
        ordinal: int = 1,
        topic: Topic | None = None,
        recommendations: list[str] | None = None,
        status: str = "completed",
        levels: tuple[int, int, int, int] | None = None,
        snapshot: dict | None = None,
    ) -> Evaluation:
        if levels is not None:
            raw = make_levels_raw(levels, recommendations)
            score = raw["score"]
        else:
            raw = make_raw(score, recommendations)
        item = InterviewItem.objects.create(
            interview=interview,
            ordinal=ordinal,
            topic=topic or self.topic,
            snapshot=snapshot
            or {"text": f"Вопрос {ordinal}", "reference_answer": "Эталон."},
            state=ItemState.EVALUATED,
        )
        return Evaluation.objects.create(
            item=item,
            score=score,
            status=status,
            raw=raw,
        )

    def make_revision(self, *, verified: bool = True, sources=None) -> QuestionRevision:
        question = Question.objects.create(
            specialization=self.specialization,
            topic=self.topic,
            level="junior",
        )
        return QuestionRevision.objects.create(
            question=question,
            revision=1,
            text="Вопрос по теме?",
            reference_answer="Эталонный ответ.",
            accepted_alternatives=["Альтернатива."],
            rubric=p5_rubric(),
            sources=sources or [],
            verified=verified,
        )

    def add_answers(self, item: InterviewItem, kinds=(AnswerKind.MAIN,)) -> None:
        for kind in kinds:
            Answer.objects.create(
                item=item,
                kind=kind,
                input_type="text",
                state=AnswerState.SUBMITTED,
                transcript="Ответ.",
            )

    def topics_by_id(self, stats: dict) -> dict:
        return {topic["topic_id"]: topic for topic in stats["topics"]}

    def technologies_by_id(self, stats: dict) -> dict:
        return {
            technology["technology_id"]: technology
            for technology in stats["technologies"]
        }


class EmptyStatisticsTests(StatisticsFixture):
    def test_empty_state_returns_zero_and_empty_lists(self):
        self.assertEqual(
            build_statistics(self.user),
            {
                "completed_interviews": 0,
                "series": [],
                "topics": [],
                "technologies": [],
            },
        )

    def test_empty_state_matches_openapi(self):
        client = APIClient()
        client.force_authenticate(self.user)
        response = client.get("/api/v1/statistics")
        self.assertEqual(response.status_code, 200, response.content)
        validator = OpenAPIValidator()
        validator.validate_named(response.json(), "Statistics")
        validator.validate_operation_response(response, "/statistics", "get")


class TopicThresholdTests(StatisticsFixture):
    def test_60_percent_boundary_and_insufficient_data(self):
        interview = self.make_interview(completed_at=offset())
        topic_ok = self.make_topic("a-ok")
        topic_weak = self.make_topic("b-weak")
        topic_insufficient = self.make_topic("c-insufficient")

        ordinal = 1
        for score in (60, 60, 60):
            self.add_evaluation(interview, score=score, ordinal=ordinal, topic=topic_ok)
            ordinal += 1
        for score in (50, 55, 60):
            self.add_evaluation(
                interview, score=score, ordinal=ordinal, topic=topic_weak
            )
            ordinal += 1
        for score in (100, 100):
            self.add_evaluation(
                interview,
                score=score,
                ordinal=ordinal,
                topic=topic_insufficient,
            )
            ordinal += 1

        topics = self.topics_by_id(build_statistics(self.user))
        ok = topics[str(topic_ok.pk)]
        weak = topics[str(topic_weak.pk)]
        insufficient = topics[str(topic_insufficient.pk)]

        self.assertEqual(ok["answers_count"], 3)
        self.assertEqual(ok["percentage"], 60.0)
        self.assertEqual(ok["status"], "ok")

        self.assertEqual(weak["answers_count"], 3)
        self.assertEqual(weak["percentage"], 55.0)
        self.assertEqual(weak["status"], "weak")

        self.assertEqual(insufficient["answers_count"], 2)
        self.assertEqual(insufficient["percentage"], 100.0)
        self.assertEqual(insufficient["status"], "insufficient_data")


class WindowTests(StatisticsFixture):
    def test_only_latest_20_evaluations_are_counted(self):
        for index in range(21):
            interview = self.make_interview(completed_at=offset(index))
            self.add_evaluation(
                interview, score=0 if index == 0 else 100, ordinal=1
            )

        stats = build_statistics(self.user)
        self.assertEqual(stats["completed_interviews"], 21)
        self.assertEqual(len(stats["series"]), 21)
        self.assertEqual(stats["series"][0]["percentage"], 0.0)

        topic = stats["topics"][0]
        self.assertEqual(topic["answers_count"], 20)
        self.assertEqual(topic["percentage"], 100.0)
        technology = stats["technologies"][0]
        self.assertEqual(technology["answers_count"], 20)
        self.assertEqual(technology["percentage"], 100.0)

    def test_topic_and_technology_windows_are_independent(self):
        topic_a = self.topic
        topic_b = self.make_topic("b-topic")

        for index in range(21):
            interview = self.make_interview(completed_at=offset(index))
            self.add_evaluation(
                interview, score=10, ordinal=1, topic=topic_a
            )
        for index in (21, 22):
            interview = self.make_interview(completed_at=offset(index))
            self.add_evaluation(
                interview, score=100, ordinal=1, topic=topic_b
            )

        stats = build_statistics(self.user)
        topics = self.topics_by_id(stats)
        self.assertEqual(topics[str(topic_a.pk)]["answers_count"], 20)
        self.assertEqual(topics[str(topic_a.pk)]["percentage"], 10.0)
        self.assertEqual(topics[str(topic_b.pk)]["answers_count"], 2)
        self.assertEqual(topics[str(topic_b.pk)]["percentage"], 100.0)

        technology = self.technologies_by_id(stats)[str(self.technology.pk)]
        # 2 новых ответа B (100) + 18 самых новых A (10) = 380 / 20.
        self.assertEqual(technology["answers_count"], 20)
        self.assertEqual(technology["percentage"], 19.0)


class EligibilityTests(StatisticsFixture):
    def test_partial_included_cancelled_and_active_excluded(self):
        self.add_evaluation(
            self.make_interview(completed_at=offset(-1)), score=100
        )
        self.add_evaluation(
            self.make_interview(
                completed_at=offset(1), state=InterviewState.PARTIAL
            ),
            score=80,
        )
        self.add_evaluation(
            self.make_interview(
                completed_at=offset(2), state=InterviewState.CANCELLED
            ),
            score=0,
        )
        self.add_evaluation(
            self.make_interview(completed_at=None, state=InterviewState.ACTIVE),
            score=0,
        )

        stats = build_statistics(self.user)
        self.assertEqual(stats["completed_interviews"], 2)
        self.assertEqual(
            [series["percentage"] for series in stats["series"]], [100.0, 80.0]
        )
        topic = stats["topics"][0]
        self.assertEqual(topic["answers_count"], 2)
        self.assertEqual(topic["percentage"], 90.0)
        technology = stats["technologies"][0]
        self.assertEqual(technology["answers_count"], 2)
        self.assertEqual(technology["percentage"], 90.0)

    def test_other_owner_does_not_affect_statistics(self):
        self.add_evaluation(
            self.make_interview(completed_at=offset()), score=100
        )
        self.add_evaluation(
            self.make_interview(completed_at=offset(), user=self.other), score=0
        )

        own = build_statistics(self.user)
        other = build_statistics(self.other)
        self.assertEqual(own["completed_interviews"], 1)
        self.assertEqual(own["topics"][0]["percentage"], 100.0)
        self.assertEqual(other["completed_interviews"], 1)
        self.assertEqual(other["topics"][0]["percentage"], 0.0)

        client = APIClient()
        client.force_authenticate(self.user)
        response = client.get("/api/v1/statistics")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["topics"][0]["percentage"], 100.0)


class ClarificationTests(StatisticsFixture):
    def test_clarification_answer_is_not_a_separate_result(self):
        interview = self.make_interview(completed_at=offset())
        item = InterviewItem.objects.create(
            interview=interview,
            ordinal=1,
            topic=self.topic,
            snapshot={"text": "Вопрос", "reference_answer": "Эталон."},
            state=ItemState.EVALUATED,
        )
        self.add_answers(
            item, kinds=(AnswerKind.MAIN, AnswerKind.CLARIFICATION)
        )
        Evaluation.objects.create(
            item=item, score=100, status="completed", raw=make_raw(100)
        )

        stats = build_statistics(self.user)
        self.assertEqual(stats["completed_interviews"], 1)
        self.assertEqual(stats["topics"][0]["answers_count"], 1)
        self.assertEqual(stats["topics"][0]["percentage"], 100.0)
        self.assertEqual(stats["technologies"][0]["answers_count"], 1)
        self.assertEqual(
            Answer.objects.filter(item=item).count(), 2
        )


class SeriesTests(StatisticsFixture):
    def test_series_is_chronological_with_percentages_and_specialization(self):
        later_partial = self.make_interview(
            completed_at=offset(60),
            state=InterviewState.PARTIAL,
            specialization=self.other_specialization,
        )
        self.add_evaluation(later_partial, score=60, ordinal=1)

        earlier_completed = self.make_interview(completed_at=offset(0))
        self.add_evaluation(earlier_completed, score=100, ordinal=1)
        self.add_evaluation(earlier_completed, score=50, ordinal=2)

        series = build_statistics(self.user)["series"]
        self.assertEqual(len(series), 2)
        self.assertEqual(series[0]["interview_id"], str(earlier_completed.pk))
        self.assertEqual(series[0]["percentage"], 75.0)
        self.assertEqual(
            series[0]["specialization_id"], str(self.specialization.pk)
        )
        self.assertEqual(series[0]["completed_at"], earlier_completed.completed_at)
        self.assertEqual(series[1]["interview_id"], str(later_partial.pk))
        self.assertEqual(series[1]["percentage"], 60.0)
        self.assertEqual(
            series[1]["specialization_id"], str(self.other_specialization.pk)
        )
        self.assertEqual(series[1]["completed_at"], later_partial.completed_at)


class RecommendationsTests(StatisticsFixture):
    def test_strong_criteria_give_none_and_weak_mention_the_title(self):
        strong = self.make_interview(completed_at=offset(0))
        self.add_evaluation(
            strong,
            levels=(2, 2, 2, 2),
            snapshot=recommendation_snapshot(text="Сильный ответ"),
        )
        self.assertEqual(build_statistics(self.user)["topics"][0]["recommendations"], [])

        weak = self.make_interview(completed_at=offset(1))
        self.add_evaluation(
            weak,
            levels=(1, 2, 2, 2),
            snapshot=recommendation_snapshot(text="Слабый correctness"),
        )

        recommendations = build_statistics(self.user)["topics"][0]["recommendations"]
        self.assertEqual(len(recommendations), 1)
        self.assertIn("Техническая правильность", recommendations[0])

    def test_verified_revision_source_is_used(self):
        source = {
            "title": "Python docs",
            "url": "https://docs.example.com/revision",
            "accessed": "2026-12-05",
        }
        revision = self.make_revision(sources=[source])
        interview = self.make_interview(completed_at=offset())
        self.add_evaluation(
            interview,
            levels=(1, 2, 2, 2),
            snapshot=recommendation_snapshot(revision_id=revision.pk),
        )

        recommendations = build_statistics(self.user)["topics"][0]["recommendations"]
        self.assertTrue(any(source["url"] in item for item in recommendations))

    def test_empty_snapshot_sources_use_exact_revision(self):
        source = {"title": "Docs", "url": "https://docs.example.com/source", "accessed": "2026-12-05"}
        revision = self.make_revision(sources=[source])
        self.add_evaluation(
            self.make_interview(completed_at=offset()), levels=(1, 2, 2, 2),
            snapshot=recommendation_snapshot(revision_id=revision.pk, sources=[]),
        )
        recommendations = build_statistics(self.user)["topics"][0]["recommendations"]
        self.assertTrue(recommendations)
        self.assertTrue(any(source["url"] in item for item in recommendations))

    def test_bad_revision_identity_keeps_recommendation_without_link(self):
        source = {"title": "Docs", "url": "https://docs.example.com/source", "accessed": "2026-12-05"}
        revision = self.make_revision(sources=[source])
        for index, fields in enumerate((
            {"revision_id": "invalid"},
            {"revision_id": str(uuid.uuid4())},
            {"revision_id": str(revision.pk), "question_id": str(uuid.uuid4())},
            {"revision_id": str(revision.pk), "revision": 99},
        )):
            snapshot = recommendation_snapshot()
            snapshot.update(fields)
            self.add_evaluation(self.make_interview(completed_at=offset(index)),
                                levels=(1, 2, 2, 2), topic=self.make_topic(f"bad-{index}"), snapshot=snapshot)
        for topic in build_statistics(self.user)["topics"]:
            self.assertTrue(topic["recommendations"])
            self.assertFalse(any("https://" in value for value in topic["recommendations"]))

    def test_invalid_snapshot_urls_fall_back_to_exact_revision(self):
        source = {"title": "Docs", "url": "https://docs.example.com/source", "accessed": "2026-12-05"}
        revision = self.make_revision(sources=[source])
        snapshot = recommendation_snapshot(revision_id=revision.pk, sources=[{"url": "https:///missing-host"}])
        self.add_evaluation(self.make_interview(completed_at=offset()), levels=(1, 2, 2, 2), snapshot=snapshot)
        recommendations = build_statistics(self.user)["topics"][0]["recommendations"]
        self.assertTrue(any(source["url"] in value for value in recommendations))
        self.assertFalse(any("missing-host" in value for value in recommendations))

    def test_historical_snapshot_source_wins_over_active_revision(self):
        old_source = {
            "title": "Old docs",
            "url": "https://docs.example.com/old",
            "accessed": "2026-12-05",
        }
        new_source = {
            "title": "New docs",
            "url": "https://docs.example.com/new",
            "accessed": "2026-12-05",
        }
        question = Question.objects.create(
            specialization=self.specialization,
            topic=self.topic,
            level="junior",
        )
        old_revision = QuestionRevision.objects.create(
            question=question,
            revision=1,
            text="Старая редакция?",
            reference_answer="Старый эталон.",
            accepted_alternatives=["Альтернатива."],
            rubric=p5_rubric(),
            sources=[old_source],
            verified=True,
        )
        new_revision = QuestionRevision.objects.create(
            question=question,
            revision=2,
            text="Новая редакция?",
            reference_answer="Новый эталон.",
            accepted_alternatives=["Альтернатива."],
            rubric=p5_rubric(),
            sources=[new_source],
            verified=True,
        )
        question.active_revision = new_revision
        question.save(update_fields=["active_revision"])

        interview = self.make_interview(completed_at=offset())
        snapshot_source = {"title": "Snapshot", "url": "https://docs.example.com/snapshot"}
        self.add_evaluation(
            interview,
            levels=(1, 2, 2, 2),
            snapshot=recommendation_snapshot(revision_id=old_revision.pk, sources=[snapshot_source]),
        )

        recommendations = build_statistics(self.user)["topics"][0]["recommendations"]
        self.assertTrue(any(snapshot_source["url"] in item for item in recommendations))
        self.assertFalse(any(old_source["url"] in item for item in recommendations))
        self.assertFalse(
            any(new_source["url"] in item for item in recommendations)
        )

    def test_raw_recommendations_and_unverified_sources_are_ignored(self):
        fake_url = "https://invented.example.com/fake"
        unverified = self.make_revision(
            verified=False,
            sources=[
                {
                    "title": "Unverified",
                    "url": "https://unverified.example.com/source",
                    "accessed": "2026-12-05",
                }
            ],
        )
        interview = self.make_interview(completed_at=offset())
        self.add_evaluation(
            interview,
            levels=(1, 1, 1, 1),
            recommendations=[fake_url, "Выдуманная рекомендация"],
            snapshot=recommendation_snapshot(revision_id=unverified.pk),
        )

        recommendations = build_statistics(self.user)["topics"][0]["recommendations"]
        self.assertTrue(recommendations)
        self.assertNotIn("Выдуманная рекомендация", recommendations)
        self.assertFalse(any("http" in item for item in recommendations))
        self.assertFalse(any(fake_url in item for item in recommendations))

    def test_other_owner_sources_do_not_leak(self):
        other_source = {
            "title": "Other docs",
            "url": "https://docs.example.com/other",
            "accessed": "2026-12-05",
        }
        own = self.make_interview(completed_at=offset())
        self.add_evaluation(
            own,
            levels=(1, 2, 2, 2),
            snapshot=recommendation_snapshot(text="Свой ответ"),
        )
        other = self.make_interview(completed_at=offset(1), user=self.other)
        self.add_evaluation(
            other,
            levels=(1, 2, 2, 2),
            snapshot=recommendation_snapshot(sources=[other_source]),
        )

        own_stats = build_statistics(self.user)
        topic = own_stats["topics"][0]
        self.assertEqual(topic["answers_count"], 1)
        self.assertFalse(
            any(other_source["url"] in item for item in topic["recommendations"])
        )
        other_stats = build_statistics(self.other)
        self.assertTrue(
            any(
                other_source["url"] in item
                for item in other_stats["topics"][0]["recommendations"]
            )
        )

    def test_recommendations_are_deduplicated(self):
        for minutes in (0, 1):
            interview = self.make_interview(completed_at=offset(minutes))
            self.add_evaluation(
                interview,
                levels=(1, 1, 1, 1),
                snapshot=recommendation_snapshot(text="Одинаковый ответ"),
            )

        recommendations = build_statistics(self.user)["topics"][0]["recommendations"]
        self.assertEqual(len(recommendations), 4)
        self.assertEqual(len(set(recommendations)), 4)

    def test_recommendations_are_newest_first_and_capped_at_ten(self):
        # Три строки по четыре уникальных слабых критерия = 12 кандидатов.
        for index, minutes in enumerate((0, 1, 2)):
            interview = self.make_interview(completed_at=offset(minutes))
            self.add_evaluation(
                interview,
                levels=(1, 1, 1, 1),
                snapshot=recommendation_snapshot(
                    rubric=rubric_variant(f"Строка{index}")
                ),
            )

        recommendations = build_statistics(self.user)["topics"][0]["recommendations"]
        self.assertEqual(len(recommendations), 10)
        # Новейшая строка идёт первой, внутри строки — порядок критериев.
        self.assertTrue(recommendations[0].startswith("Строка2 Техническая"))
        self.assertTrue(recommendations[4].startswith("Строка1 Техническая"))


class ContractTests(StatisticsFixture):
    def test_statistics_response_matches_schema_and_operation(self):
        interview = self.make_interview(completed_at=offset())
        self.add_evaluation(
            interview, score=100, recommendations=["Повторить индексы"]
        )

        client = APIClient()
        client.force_authenticate(self.user)
        response = client.get("/api/v1/statistics")
        self.assertEqual(response.status_code, 200, response.content)

        validator = OpenAPIValidator()
        try:
            validator.validate_named(response.json(), "Statistics")
            validator.validate_operation_response(response, "/statistics", "get")
        except AssertionError as exc:
            self.fail(f"Statistics: {exc}")


class QueryCountTests(StatisticsFixture):
    def test_revision_outside_window_does_not_trigger_query(self):
        revision = self.make_revision(sources=[{"title": "Docs", "url": "https://docs.example.com/old", "accessed": "2026-12-05"}])
        self.add_evaluation(self.make_interview(completed_at=offset(-1)), levels=(1, 2, 2, 2),
                            snapshot=recommendation_snapshot(revision_id=revision.pk))
        for index in range(20):
            self.add_evaluation(self.make_interview(completed_at=offset(index)), levels=(1, 2, 2, 2),
                                snapshot=recommendation_snapshot(sources=[{"url": "https://docs.example.com/current"}]))
        with self.assertNumQueries(1):
            statistics = build_statistics(self.user)
        self.assertEqual(statistics["topics"][0]["answers_count"], 20)

    def test_statistics_uses_single_database_query(self):
        interview = self.make_interview(completed_at=offset())
        self.add_evaluation(interview, score=100)
        self.add_evaluation(
            self.make_interview(completed_at=offset(1)),
            score=50,
            topic=self.make_topic("another"),
        )

        with self.assertNumQueries(1):
            stats = build_statistics(self.user)
        self.assertEqual(stats["completed_interviews"], 2)

    def test_revision_sources_batch_query_does_not_grow_with_rows(self):
        revision = self.make_revision(
            sources=[
                {
                    "title": "Docs",
                    "url": "https://docs.example.com/batch",
                    "accessed": "2026-12-05",
                }
            ]
        )
        snapshot = recommendation_snapshot(revision_id=revision.pk)
        self.add_evaluation(
            self.make_interview(completed_at=offset()),
            levels=(1, 2, 2, 2),
            snapshot=snapshot,
        )

        # Один запрос оценок + один batched-запрос источников ревизий.
        with self.assertNumQueries(2):
            build_statistics(self.user)

        # Больше тем и строк не добавляют запросов.
        for index, minutes in enumerate((1, 2, 3)):
            other_revision = QuestionRevision.objects.create(
                question=revision.question, revision=index + 2,
                text=revision.text, reference_answer=revision.reference_answer,
                rubric=revision.rubric, max_score=revision.max_score,
                verified=True, sources=revision.sources,
            )
            self.add_evaluation(
                self.make_interview(completed_at=offset(minutes)),
                levels=(1, 2, 2, 2),
                topic=self.make_topic(f"batch-{index}"),
                snapshot=recommendation_snapshot(revision_id=other_revision.pk),
            )
        with self.assertNumQueries(2):
            stats = build_statistics(self.user)
        self.assertEqual(len(stats["topics"]), 4)


class HistoryTests(StatisticsFixture):
    def test_interview_history_returns_completed_and_partial_with_summary(self):
        completed = self.make_interview(
            completed_at=offset(5), created_at=offset(0)
        )
        self.add_evaluation(completed, score=100)

        partial = self.make_interview(
            completed_at=offset(65),
            state=InterviewState.PARTIAL,
            created_at=offset(60),
        )
        self.add_evaluation(partial, score=50)

        client = APIClient()
        client.force_authenticate(self.user)

        first = client.get("/api/v1/interviews?limit=1")
        self.assertEqual(first.status_code, 200, first.content)
        first_body = first.json()
        self.assertEqual(len(first_body["items"]), 1)
        self.assertEqual(first_body["items"][0]["state"], "partial")
        self.assertIsNotNone(first_body["items"][0]["summary"])
        self.assertIsNotNone(first_body["next_cursor"])

        second = client.get(
            f"/api/v1/interviews?limit=1&cursor={first_body['next_cursor']}"
        )
        self.assertEqual(second.status_code, 200, second.content)
        second_body = second.json()
        self.assertEqual(len(second_body["items"]), 1)
        self.assertEqual(second_body["items"][0]["state"], "completed")
        self.assertIsNotNone(second_body["items"][0]["summary"])
        self.assertIsNone(second_body["next_cursor"])

        self.assertEqual(
            {first_body["items"][0]["state"], second_body["items"][0]["state"]},
            {"completed", "partial"},
        )
        self.assertEqual(
            second_body["items"][0]["summary"]["percentage"], 100.0
        )
