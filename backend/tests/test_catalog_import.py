"""Импорт production-каталога P3: идемпотентность, ревизии и snapshot."""

from __future__ import annotations

import copy
import io
import shutil
import tempfile
import uuid
from pathlib import Path

import yaml
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.accounts.models import User
from apps.analytics.services import build_statistics
from apps.catalog.content import SourceData, load_catalog_content
from apps.catalog.importing import (
    CatalogImportError,
    backfill_revision_sources,
    import_catalog,
    question_uuid,
)
from apps.catalog.models import (
    Question,
    QuestionRevision,
    Specialization,
    SpecializationTopic,
    Technology,
    Topic,
)
from apps.evaluation.models import Evaluation
from apps.evaluation.scoring import validate_payload
from apps.interviews.models import (
    Interview,
    InterviewItem,
    InterviewState,
    ItemState,
)
from apps.interviews.services import build_snapshot
from tests.catalog_support import authenticated_client, production_content
from tests.support import PASSWORD, new_key


def _post_interview(client, specialization, topic, *, level="junior", count=1):
    return client.post(
        "/api/v1/interviews",
        {
            "mode": "training",
            "specialization_id": str(specialization.pk),
            "level": level,
            "topic_ids": [str(topic.pk)],
            "question_count": count,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )


def _find_content_question(content, question_id):
    return next(
        question
        for question in content.questions
        if question_uuid(question.question_id) == question_id
    )


class CatalogImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.content_template = production_content()
        import_catalog(cls.content_template)

    def test_import_from_scratch_creates_full_catalog(self):
        self.assertEqual(Specialization.objects.count(), 4)
        self.assertEqual(Topic.objects.count(), 42)
        self.assertEqual(SpecializationTopic.objects.count(), 44)
        self.assertEqual(Question.objects.count(), 396)
        self.assertEqual(QuestionRevision.objects.count(), 396)
        self.assertEqual(
            Question.objects.filter(active_revision__isnull=True).count(), 0
        )
        self.assertEqual(
            Question.objects.filter(active_revision__verified=False).count(), 0
        )

    def test_reimport_is_noop(self):
        stats = import_catalog(self.content_template)

        self.assertEqual(stats.questions_created, 0)
        self.assertEqual(stats.revisions_created, 0)
        self.assertEqual(stats.questions_unchanged, 396)
        self.assertEqual(Question.objects.count(), 396)
        self.assertEqual(QuestionRevision.objects.count(), 396)

    def test_question_identity_is_deterministic(self):
        content = self.content_template
        first = content.questions[0]
        identifier = question_uuid(first.question_id)

        self.assertTrue(Question.objects.filter(pk=identifier).exists())
        self.assertEqual(identifier, question_uuid(first.question_id))
        self.assertEqual(
            Question.objects.get(pk=identifier).active_revision.text,
            first.statement,
        )

    def test_new_version_creates_and_activates_revision(self):
        content = copy.deepcopy(self.content_template)
        target = content.questions[0]
        target.version = 2
        target.statement = f"{target.statement} (ревизия 2)"

        import_catalog(content)

        revisions = list(
            QuestionRevision.objects.filter(
                question_id=question_uuid(target.question_id)
            ).order_by("revision")
        )
        self.assertEqual([revision.revision for revision in revisions], [1, 2])
        question = Question.objects.get(pk=question_uuid(target.question_id))
        self.assertEqual(question.active_revision_id, revisions[1].pk)
        self.assertEqual(question.active_revision.text, target.statement)
        # История сохраняется: появилась одна новая ревизия, старая не удалена.
        self.assertEqual(QuestionRevision.objects.count(), 397)

    def test_unverified_revision_is_created_but_not_activated(self):
        content = copy.deepcopy(self.content_template)
        target = content.questions[0]
        target.version = 2
        target.statement = f"{target.statement} (непроверенная редакция)"
        target.verification_status = "unverified"
        target.verification_note = "ожидает проверки"

        import_catalog(content)

        question = Question.objects.get(pk=question_uuid(target.question_id))
        self.assertEqual(question.active_revision.revision, 1)
        revision = QuestionRevision.objects.get(question=question, revision=2)
        self.assertFalse(revision.verified)

    def test_reimport_backfills_sources_without_new_revision(self):
        target = self.content_template.questions[0]
        identifier = question_uuid(target.question_id)
        QuestionRevision.objects.filter(
            question_id=identifier, revision=target.version
        ).update(sources=[])

        stats = import_catalog(self.content_template)

        self.assertEqual(stats.revisions_created, 0)
        revision = QuestionRevision.objects.get(
            question_id=identifier, revision=target.version
        )
        self.assertEqual(
            revision.sources,
            [
                {
                    "title": source.title,
                    "url": source.url,
                    "accessed": source.accessed,
                }
                for source in target.sources
            ],
        )
        self.assertEqual(
            QuestionRevision.objects.filter(question_id=identifier).count(), 1
        )

    def test_same_version_with_changed_sources_is_error_and_rolls_back(self):
        content = copy.deepcopy(self.content_template)
        target = content.questions[0]
        target.sources = [
            SourceData(
                title="Подменённый источник",
                url="https://changed.example.com/source",
                accessed="2026-12-05",
            )
        ]

        with self.assertRaises(CatalogImportError) as context:
            import_catalog(content)

        self.assertTrue(
            any("без повышения version" in error for error in context.exception.errors)
        )
        revision = QuestionRevision.objects.get(
            question_id=question_uuid(target.question_id),
            revision=target.version,
        )
        self.assertEqual(
            revision.sources,
            [
                {
                    "title": source.title,
                    "url": source.url,
                    "accessed": source.accessed,
                }
                for source in self.find_content_question(target.question_id).sources
            ],
        )

    def find_content_question(self, question_id):
        return _find_content_question(self.content_template, question_uuid(question_id))

    def test_same_version_with_changed_content_is_error_and_rolls_back(self):
        content = copy.deepcopy(self.content_template)
        target = content.questions[0]
        original_text = target.statement
        target.statement = f"{original_text} (изменено без версии)"

        with self.assertRaises(CatalogImportError) as context:
            import_catalog(content)

        self.assertTrue(
            any("без повышения version" in error for error in context.exception.errors)
        )
        self.assertEqual(Question.objects.count(), 396)
        self.assertEqual(QuestionRevision.objects.count(), 396)
        self.assertEqual(
            Question.objects.get(pk=question_uuid(target.question_id)).active_revision.text,
            original_text,
        )

    def test_downgrade_version_is_error(self):
        content = copy.deepcopy(self.content_template)
        target = content.questions[0]
        target.version = 2
        target.statement = f"{target.statement} (ревизия 2)"
        import_catalog(content)
        QuestionRevision.objects.filter(
            question_id=question_uuid(target.question_id), revision=1
        ).delete()

        original = copy.deepcopy(self.content_template)
        original_target = _find_content_question(
            original, question_uuid(target.question_id)
        )
        with self.assertRaises(CatalogImportError) as context:
            import_catalog(original)

        self.assertTrue(
            any("понижение version" in error for error in context.exception.errors)
        )
        self.assertEqual(
            QuestionRevision.objects.filter(
                question_id=question_uuid(original_target.question_id)
            ).count(),
            1,
        )

    def test_reimport_old_existing_version_does_not_downgrade_active(self):
        content = copy.deepcopy(self.content_template)
        target = content.questions[0]
        target.version = 2
        target.statement = f"{target.statement} (ревизия 2)"
        import_catalog(content)

        with self.assertRaises(CatalogImportError) as context:
            import_catalog(self.content_template)

        self.assertTrue(
            any("понижение version 1" in error for error in context.exception.errors)
        )
        question = Question.objects.get(pk=question_uuid(target.question_id))
        self.assertEqual(question.active_revision.revision, 2)

    def test_active_snapshot_survives_new_revision(self):
        client, _email = authenticated_client()
        specialization = Specialization.objects.get(slug="backend")
        topic = Topic.objects.get(
            technology__slug="python", slug="types-and-objects"
        )
        response = _post_interview(client, specialization, topic)
        self.assertEqual(response.status_code, 201, response.content)
        interview = response.json()
        item = InterviewItem.objects.get(pk=interview["items"][0]["id"])
        original_snapshot = copy.deepcopy(item.snapshot)

        content = copy.deepcopy(self.content_template)
        target = _find_content_question(
            content, uuid.UUID(original_snapshot["question_id"])
        )
        target.version = original_snapshot["revision"] + 1
        target.statement = f"{target.statement} (новая редакция)"
        import_catalog(content)

        restored = client.get("/api/v1/interviews/active").json()
        self.assertEqual(
            restored["items"][0]["question"], original_snapshot["text"]
        )
        item.refresh_from_db()
        self.assertEqual(item.snapshot, original_snapshot)

    def test_finished_interview_keeps_snapshot_reference_and_alternatives(self):
        client, _email = authenticated_client()
        specialization = Specialization.objects.get(slug="backend")
        topic = Topic.objects.get(
            technology__slug="python", slug="types-and-objects"
        )
        response = _post_interview(client, specialization, topic)
        self.assertEqual(response.status_code, 201, response.content)
        interview = response.json()
        item_payload = interview["items"][0]
        item = InterviewItem.objects.get(pk=item_payload["id"])
        original_snapshot = copy.deepcopy(item.snapshot)

        levels = (2, 1, 0, 1)
        payload = {
            "criteria": [
                {"id": criterion_id, "level": level, "evidence": "evidence"}
                for criterion_id, level in zip(
                    ("correctness", "completeness", "principles", "terminology"),
                    levels,
                )
            ]
        }
        normalized = validate_payload(payload)
        Evaluation.objects.create(
            item_id=item.pk,
            score=normalized["score"],
            status="completed",
            raw=normalized,
        )
        InterviewItem.objects.filter(pk=item.pk).update(state=ItemState.EVALUATED)
        finished = client.post(
            f"/api/v1/interviews/{interview['id']}/finish",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(finished.status_code, 200, finished.content)
        self.assertEqual(finished.json()["state"], "completed")

        content = copy.deepcopy(self.content_template)
        target = _find_content_question(
            content, uuid.UUID(original_snapshot["question_id"])
        )
        target.version = original_snapshot["revision"] + 1
        target.statement = f"{target.statement} (ещё одна редакция)"
        target.reference_answer = "Новый эталон после активации ревизии."
        target.accepted_alternatives = ["Новая альтернатива."]
        import_catalog(content)

        detail = client.get(f"/api/v1/interviews/{interview['id']}").json()
        self.assertEqual(detail["items"][0]["question"], original_snapshot["text"])
        evaluation = detail["items"][0]["evaluation"]
        self.assertIsNotNone(evaluation)
        self.assertEqual(
            evaluation["reference_answer"], original_snapshot["reference_answer"]
        )
        self.assertEqual(
            evaluation["alternative_answers"],
            original_snapshot["accepted_alternatives"],
        )


class CatalogSeedCommandTests(TestCase):
    def _run(self, *args, **kwargs):
        stdout, stderr = io.StringIO(), io.StringIO()
        call_command(
            "seed_catalog",
            *args,
            stdout=stdout,
            stderr=stderr,
            **kwargs,
        )
        return stdout.getvalue(), stderr.getvalue()

    def test_validate_catalog_command_passes_on_production_content(self):
        output = io.StringIO()
        call_command("validate_catalog", stdout=output)

        self.assertIn("validate_catalog: PASS", output.getvalue())

    def test_validate_catalog_command_reports_errors(self):
        content_root = Path(settings.CATALOG_CONTENT_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copyfile(content_root / "catalog.yaml", root / "catalog.yaml")
            with self.assertRaises(CommandError):
                call_command(
                    "validate_catalog",
                    content_root=str(root),
                    stdout=io.StringIO(),
                    stderr=io.StringIO(),
                )

    def test_seed_check_does_not_write(self):
        output, _ = self._run(check=True)

        self.assertIn("PASS", output)
        self.assertEqual(Question.objects.count(), 0)

    def test_seed_imports_full_catalog_and_reimport_is_idempotent(self):
        self._run()
        self.assertEqual(Question.objects.count(), 396)
        self.assertEqual(QuestionRevision.objects.count(), 396)

        self._run()
        self.assertEqual(Question.objects.count(), 396)
        self.assertEqual(QuestionRevision.objects.count(), 396)

    def test_failed_fresh_import_rolls_back_everything(self):
        content = production_content()
        content.questions[-1].version = 0

        with self.assertRaises(CatalogImportError):
            import_catalog(content)

        self.assertEqual(Specialization.objects.count(), 0)
        self.assertEqual(Technology.objects.count(), 0)
        self.assertEqual(Topic.objects.count(), 0)
        self.assertEqual(Question.objects.count(), 0)
        self.assertEqual(QuestionRevision.objects.count(), 0)

    def test_seed_fails_on_incomplete_content(self):
        content_root = Path(settings.CATALOG_CONTENT_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copyfile(content_root / "catalog.yaml", root / "catalog.yaml")
            with self.assertRaises(CommandError):
                self._run(content_root=str(root))
        self.assertEqual(Question.objects.count(), 0)

    def test_seed_refuses_unverified_content(self):
        content_root = Path(settings.CATALOG_CONTENT_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copyfile(content_root / "catalog.yaml", root / "catalog.yaml")
            shutil.copytree(content_root / "questions", root / "questions")
            question_path = sorted((root / "questions").glob("*/*.yaml"))[0]
            data = yaml.safe_load(question_path.read_text(encoding="utf-8"))
            data["questions"][0]["verification"] = {
                "status": "unverified",
                "method": "тестовая проверка",
                "note": "тестовая причина",
            }
            question_path.write_text(
                yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )

            with self.assertRaises(CommandError):
                self._run(content_root=str(root))
        self.assertEqual(Question.objects.count(), 0)


class HistoricalRevisionSourcesTests(TestCase):
    """Backfill of v1 sources from an exact historical catalog root."""

    V2_URL = "https://v2-source.example.com/historical"

    @classmethod
    def setUpTestData(cls):
        cls.content_template = production_content()
        import_catalog(cls.content_template)
        cls.target = cls.content_template.questions[0]
        cls.identifier = question_uuid(cls.target.question_id)
        cls.v1_sources = [
            {"title": source.title, "url": source.url, "accessed": source.accessed}
            for source in cls.target.sources
        ]

    def setUp(self):
        # Starting state: the v1 revision exists but has no stored sources.
        QuestionRevision.objects.filter(
            question_id=self.identifier, revision=self.target.version
        ).update(sources=[])

    # --- helpers --------------------------------------------------------
    def _temp_content_root(self) -> Path:
        content_root = Path(settings.CATALOG_CONTENT_ROOT)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        shutil.copyfile(content_root / "catalog.yaml", root / "catalog.yaml")
        shutil.copytree(content_root / "questions", root / "questions")
        return root

    def _edit_target(self, root: Path, **changes) -> None:
        path = (
            root
            / "questions"
            / self.target.specialization_slug
            / f"{self.target.topic_slug}.yaml"
        )
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        for entry in data["questions"]:
            if entry["question_id"] == self.target.question_id:
                entry.update(changes)
                break
        else:  # pragma: no cover - defensive
            raise AssertionError("target question not found")
        path.write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

    def _v2_root(self) -> Path:
        root = self._temp_content_root()
        self._edit_target(
            root,
            version=self.target.version + 1,
            statement=f"{self.target.statement} (ревизия 2)",
            sources=[
                {
                    "title": "V2 source",
                    "url": self.V2_URL,
                    "accessed": "2026-12-05",
                }
            ],
        )
        return root

    def _seed(self, content_root: Path, history_roots=()) -> str:
        stdout = io.StringIO()
        call_command(
            "seed_catalog",
            content_root=str(content_root),
            history_root=[str(path) for path in history_roots],
            stdout=stdout,
            stderr=io.StringIO(),
        )
        return stdout.getvalue()

    def _historical_snapshot(self) -> tuple[Specialization, dict]:
        question = Question.objects.select_related(
            "active_revision", "topic", "topic__technology", "specialization"
        ).get(pk=self.identifier)
        return question.specialization, build_snapshot(question, question.specialization)

    def _make_historical_evaluation(self, snapshot: dict) -> User:
        question = Question.objects.get(pk=self.identifier)
        user = User.objects.create_user(
            email=f"hist-{uuid.uuid4().hex[:10]}@example.com", password=PASSWORD
        )
        interview = Interview.objects.create(
            owner=user,
            specialization=question.specialization,
            level="junior",
            mode="interview",
            question_count=1,
            state=InterviewState.COMPLETED,
            completed_at=timezone.now(),
        )
        item = InterviewItem.objects.create(
            interview=interview,
            ordinal=1,
            topic=question.topic,
            snapshot=snapshot,
            state=ItemState.EVALUATED,
        )
        normalized = validate_payload(
            {
                "criteria": [
                    {
                        "id": criterion_id,
                        "level": 1 if criterion_id == "correctness" else 2,
                        "evidence": "e",
                    }
                    for criterion_id in (
                        "correctness",
                        "completeness",
                        "principles",
                        "terminology",
                    )
                ]
            }
        )
        Evaluation.objects.create(
            item=item,
            score=normalized["score"],
            status="completed",
            raw=normalized,
        )
        return user

    def _revision_sources(self, revision: int) -> list[dict]:
        return QuestionRevision.objects.get(
            question_id=self.identifier, revision=revision
        ).sources

    # --- regressions ----------------------------------------------------
    def test_history_root_restores_v1_sources_without_using_v2(self):
        _specialization, snapshot = self._historical_snapshot()
        self.assertEqual(snapshot["sources"], [])
        self.assertEqual(self._revision_sources(1), [])
        v1_url = self.v1_sources[0]["url"]
        user = self._make_historical_evaluation(snapshot)
        before = build_statistics(user)["topics"][0]["recommendations"]
        self.assertTrue(before)
        self.assertFalse(any("https://" in item for item in before))

        output = self._seed(
            self._v2_root(), history_roots=[settings.CATALOG_CONTENT_ROOT]
        )

        self.assertIn("backfilled_sources=1", output)
        self.assertEqual(self._revision_sources(1), self.v1_sources)
        self.assertEqual(
            self._revision_sources(2),
            [
                {
                    "title": "V2 source",
                    "url": self.V2_URL,
                    "accessed": "2026-12-05",
                }
            ],
        )
        self.assertNotIn(self.V2_URL, [source["url"] for source in self._revision_sources(1)])

        recommendations = build_statistics(user)["topics"][0]["recommendations"]
        self.assertTrue(any(v1_url in item for item in recommendations))
        self.assertFalse(any(self.V2_URL in item for item in recommendations))

        # A second identical seed changes nothing.
        revision_count = QuestionRevision.objects.count()
        second = self._seed(
            self._v2_root(), history_roots=[settings.CATALOG_CONTENT_ROOT]
        )
        self.assertIn("backfilled_sources=0", second)
        self.assertEqual(QuestionRevision.objects.count(), revision_count)
        self.assertEqual(self._revision_sources(1), self.v1_sources)
        self.assertEqual(
            InterviewItem.objects.get(interview__owner=user).snapshot, snapshot
        )

    def test_absent_history_root_leaves_sources_empty(self):
        _specialization, snapshot = self._historical_snapshot()
        user = self._make_historical_evaluation(snapshot)

        output = self._seed(self._v2_root())

        self.assertIn("backfilled_sources=0", output)
        self.assertEqual(self._revision_sources(1), [])
        recommendations = build_statistics(user)["topics"][0]["recommendations"]
        self.assertTrue(recommendations)
        self.assertFalse(any("http" in item for item in recommendations))

    def test_legacy_snapshot_without_sources_uses_backfilled_revision(self):
        _specialization, snapshot = self._historical_snapshot()
        snapshot.pop("sources")
        user = self._make_historical_evaluation(snapshot)
        self._seed(self._v2_root(), history_roots=[settings.CATALOG_CONTENT_ROOT])
        recommendations = build_statistics(user)["topics"][0]["recommendations"]
        self.assertTrue(any(self.v1_sources[0]["url"] in item for item in recommendations))
        self.assertFalse(any(self.V2_URL in item for item in recommendations))
        self.assertEqual(InterviewItem.objects.get(interview__owner=user).snapshot, snapshot)

    def test_mismatched_history_root_does_not_invent_sources(self):
        history_root = self._temp_content_root()
        self._edit_target(
            history_root,
            statement=f"{self.target.statement} (другая историческая редакция)",
        )

        output = self._seed(self._v2_root(), history_roots=[history_root])

        self.assertIn("backfilled_sources=0", output)
        self.assertEqual(self._revision_sources(1), [])

    def test_conflicting_historical_sources_are_not_backfilled(self):
        history_root = self._temp_content_root()
        self._edit_target(history_root, sources=[{
            "title": "Different source", "url": "https://different.example.com/source",
            "accessed": "2026-12-05",
        }])
        self._seed(self._v2_root(), history_roots=[settings.CATALOG_CONTENT_ROOT, history_root])
        self.assertEqual(self._revision_sources(1), [])

    def test_current_and_history_conflict_does_not_fill_empty_revision(self):
        _specialization, snapshot = self._historical_snapshot()
        user = self._make_historical_evaluation(snapshot)
        active_id = Question.objects.get(pk=self.identifier).active_revision_id
        revision_count = QuestionRevision.objects.count()
        history_root = self._temp_content_root()
        self._edit_target(history_root, sources=[{
            "title": "Different source", "url": "https://different.example.com/source",
            "accessed": "2026-12-05",
        }])
        for _ in range(2):
            output = self._seed(settings.CATALOG_CONTENT_ROOT, history_roots=[history_root])
            self.assertIn("backfilled_sources=0", output)
            self.assertEqual(self._revision_sources(1), [])
            self.assertEqual(Question.objects.get(pk=self.identifier).active_revision_id, active_id)
            self.assertEqual(QuestionRevision.objects.count(), revision_count)
            self.assertFalse(any("https://" in value for value in build_statistics(user)["topics"][0]["recommendations"]))

    def test_current_and_history_agree_fill_empty_revision(self):
        active_id = Question.objects.get(pk=self.identifier).active_revision_id
        revision_count = QuestionRevision.objects.count()
        for expected in (1, 0):
            output = self._seed(settings.CATALOG_CONTENT_ROOT, history_roots=[settings.CATALOG_CONTENT_ROOT])
            self.assertIn(f"backfilled_sources={expected}", output)
            self.assertEqual(self._revision_sources(1), self.v1_sources)
            self.assertEqual(Question.objects.get(pk=self.identifier).active_revision_id, active_id)
            self.assertEqual(QuestionRevision.objects.count(), revision_count)

    def test_exact_and_immutable_mismatch_cannot_restore_sources(self):
        history_root = self._temp_content_root()
        self._edit_target(history_root, statement=self.target.statement + " altered")
        self._seed(self._v2_root(), history_roots=[settings.CATALOG_CONTENT_ROOT, history_root])
        self.assertEqual(self._revision_sources(1), [])

    def test_source_order_does_not_create_conflict(self):
        content = copy.deepcopy(self.content_template)
        data = next(item for item in content.questions if item.question_id == self.target.question_id)
        data.sources.append(SourceData(title="Second", url="https://second.example.com", accessed="2026-12-05"))
        other = copy.deepcopy(content)
        next(item for item in other.questions if item.question_id == self.target.question_id).sources.reverse()
        stats = import_catalog(content, other)
        self.assertEqual(stats.sources_backfilled, 1)
        self.assertEqual(self._revision_sources(1)[0]["url"], data.sources[0].url)

    def test_new_revision_with_conflicting_archive_is_created_without_sources(self):
        current = load_catalog_content(self._v2_root())
        archive = copy.deepcopy(current)
        data = next(item for item in archive.questions if item.question_id == self.target.question_id)
        data.sources = [SourceData(title="Conflict", url="https://conflict.example.com", accessed="2026-12-05")]
        import_catalog(current, archive)
        self.assertEqual(self._revision_sources(2), [])
        question = Question.objects.get(pk=self.identifier)
        self.assertEqual(question.active_revision.revision, 2)
        self.assertTrue(question.active_revision.verified)

    def test_import_rolls_back_earlier_source_backfill_on_later_conflict(self):
        from unittest.mock import patch
        from apps.catalog import importing
        content = copy.deepcopy(self.content_template)
        first, second = sorted(content.questions, key=lambda q: question_uuid(q.question_id))[:2]
        first_id = question_uuid(first.question_id)
        second_id = question_uuid(second.question_id)
        QuestionRevision.objects.filter(question_id=first_id, revision=first.version).update(sources=[])
        QuestionRevision.objects.filter(question_id=second_id, revision=second.version).update(
            sources=[{"title": src.title, "url": src.url, "accessed": src.accessed} for src in second.sources]
        )
        second.sources = [SourceData(title="conflict", url="https://conflict.example.com", accessed="2026-12-05")]
        witnessed = []
        original = importing._fill_sources_locked
        def capture(question, revision, candidates):
            result = original(question, revision, candidates)
            if question.pk == first_id and result:
                witnessed.append(True)
            return result
        count = QuestionRevision.objects.count()
        active = dict(Question.objects.filter(pk__in=[first_id, second_id]).values_list("pk", "active_revision_id"))
        with patch.object(importing, "_fill_sources_locked", side_effect=capture):
            with self.assertRaises(CatalogImportError):
                import_catalog(content)
        self.assertEqual(witnessed, [True])
        self.assertEqual(QuestionRevision.objects.get(question_id=first_id, revision=first.version).sources, [])
        self.assertEqual(QuestionRevision.objects.count(), count)
        self.assertEqual(dict(Question.objects.filter(pk__in=[first_id, second_id]).values_list("pk", "active_revision_id")), active)

    def test_backfill_rejects_revision_mismatch_and_keeps_existing_sources(self):
        v2_root = self._v2_root()
        v2_content = load_catalog_content(v2_root)

        # No revision 2 exists yet; the v1 revision must stay untouched.
        self.assertEqual(backfill_revision_sources(v2_content), 0)
        self.assertEqual(self._revision_sources(1), [])

        existing = [
            {
                "title": "Existing",
                "url": "https://existing.example.com/source",
                "accessed": "2026-12-05",
            }
        ]
        QuestionRevision.objects.filter(
            question_id=self.identifier, revision=1
        ).update(sources=existing)
        self.assertEqual(backfill_revision_sources(self.content_template), 0)
        self.assertEqual(self._revision_sources(1), existing)


class ConcurrentRevisionSourcesTests(TransactionTestCase):
    def test_import_and_backfill_do_not_overwrite_locked_sources(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        from unittest.mock import patch
        from django.db import connections
        from apps.catalog import importing

        content = production_content()
        import_catalog(content)
        target = content.questions[0]
        question_id = question_uuid(target.question_id)
        QuestionRevision.objects.filter(question_id=question_id, revision=target.version).update(sources=[])
        other = copy.deepcopy(content)
        other.questions[0].sources = [SourceData(title='Other', url='https://other.example.com/source', accessed='2026-12-05')]
        other.questions.reverse()
        expected = [{'title': item.title, 'url': item.url, 'accessed': item.accessed} for item in target.sources]
        entered, release, pid_ready = threading.Event(), threading.Event(), threading.Event()
        pids = []
        original = importing._fill_sources_locked
        role = threading.local()

        def wrapped(question, version, candidates):
            if question.pk == question_id and getattr(role, "importer", False):
                entered.set()
                if not release.wait(20):
                    raise TimeoutError('import not released')
            return original(question, version, candidates)

        def run_import():
            try:
                role.importer = True
                with connections['default'].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '15s'")
                return import_catalog(content)
            finally:
                connections.close_all()

        def run_backfill():
            try:
                with connections['default'].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '15s'")
                    cursor.execute('SELECT pg_backend_pid()')
                    pids.append(cursor.fetchone()[0])
                pid_ready.set()
                return backfill_revision_sources(other)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            with patch.object(importing, '_fill_sources_locked', side_effect=wrapped):
                first = pool.submit(run_import)
                try:
                    self.assertTrue(entered.wait(20))
                    second = pool.submit(run_backfill)
                    self.assertTrue(pid_ready.wait(10))
                    blocked = False
                    for _ in range(100):
                        with connections['default'].cursor() as cursor:
                            cursor.execute('SELECT cardinality(pg_blocking_pids(%s))', [pids[0]])
                            blocked = cursor.fetchone()[0] > 0
                        if blocked:
                            break
                        threading.Event().wait(0.05)
                    self.assertTrue(blocked)
                finally:
                    release.set()
                first.result(timeout=30)
                self.assertEqual(second.result(timeout=30), 0)
        self.assertEqual(QuestionRevision.objects.get(question_id=question_id, revision=target.version).sources, expected)

    def test_backfill_first_forces_conflicting_import_to_roll_back(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        from unittest.mock import patch
        from django.db import connections
        from apps.catalog import importing
        content = production_content()
        import_catalog(content)
        target = min(content.questions, key=lambda data: question_uuid(data.question_id))
        question_id = question_uuid(target.question_id)
        QuestionRevision.objects.filter(question_id=question_id, revision=target.version).update(sources=[])
        changed = copy.deepcopy(content)
        next(data for data in changed.questions if data.question_id == target.question_id).sources = [
            SourceData(title='Other', url='https://other.example.com/source', accessed='2026-12-05')]
        changed.questions.reverse()
        expected = [{'title': item.title, 'url': item.url, 'accessed': item.accessed} for item in target.sources]
        entered, release, pid_ready = threading.Event(), threading.Event(), threading.Event()
        pids = []
        role = threading.local()
        original = importing._fill_sources_locked
        def wrapped(question, revision, candidates):
            if question.pk == question_id and getattr(role, 'backfill', False):
                entered.set()
                if not release.wait(20):
                    raise TimeoutError('backfill not released')
            return original(question, revision, candidates)
        def backfill():
            role.backfill = True
            try:
                with connections['default'].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '15s'")
                return backfill_revision_sources(content)
            finally:
                connections.close_all()
        def importer():
            try:
                with connections['default'].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '15s'")
                    cursor.execute('SELECT pg_backend_pid()')
                    pids.append(cursor.fetchone()[0])
                pid_ready.set()
                return import_catalog(changed)
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool, patch.object(importing, '_fill_sources_locked', side_effect=wrapped):
            first = pool.submit(backfill)
            try:
                self.assertTrue(entered.wait(20))
                second = pool.submit(importer)
                self.assertTrue(pid_ready.wait(10))
                for _ in range(200):
                    with connections['default'].cursor() as cursor:
                        cursor.execute('SELECT cardinality(pg_blocking_pids(%s))', [pids[0]])
                        blocked = cursor.fetchone()[0] > 0
                    if blocked:
                        break
                    threading.Event().wait(0.05)
                else:
                    self.fail('import did not wait for backfill')
            finally:
                release.set()
            self.assertEqual(first.result(timeout=30), 1)
            with self.assertRaises(CatalogImportError):
                second.result(timeout=30)
        self.assertEqual(QuestionRevision.objects.get(question_id=question_id, revision=target.version).sources, expected)

    def _assert_question_lock_allows_immediate_item_foreign_keys(self, *, standalone):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        from unittest.mock import patch
        from django.db import connections, transaction
        from apps.catalog import importing

        content = production_content()
        import_catalog(content)
        q1, q2 = list(Question.objects.select_related('topic', 'specialization').order_by('pk')[:2])
        target = next(data for data in content.questions if question_uuid(data.question_id) == q1.pk)
        QuestionRevision.objects.filter(question=q1, revision=target.version).update(sources=[])
        independent_technology = Technology.objects.create(slug='fk-test', name='FK test')
        independent_topic = Topic.objects.create(technology=independent_technology, slug='fk-test', name='FK test')
        user = User.objects.create_user(email=f'fk-{uuid.uuid4().hex}@example.com', password=PASSWORD, name='FK test')
        interview = Interview.objects.create(owner=user, specialization=q1.specialization, level='junior', mode='training', question_count=2)
        locked, release = threading.Event(), threading.Event()
        role = threading.local()
        original = importing._fill_sources_locked

        def pause(question, revision, candidates):
            if question.pk == q1.pk and getattr(role, 'writer', False):
                locked.set()
                if not release.wait(20):
                    raise TimeoutError('catalog writer was not released')
            return original(question, revision, candidates)

        def writer():
            role.writer = True
            try:
                with connections['default'].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '10s'")
                if standalone:
                    return backfill_revision_sources(content)
                return import_catalog(content)
            finally:
                connections.close_all()

        def insert_items():
            try:
                with transaction.atomic():
                    with connections['default'].cursor() as cursor:
                        cursor.execute("SET LOCAL lock_timeout = '3s'")
                        cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
                    for ordinal, question in enumerate((q2, q1), 1):
                        InterviewItem.objects.create(interview_id=interview.pk, ordinal=ordinal,
                            topic_id=independent_topic.pk, question_id=question.pk, snapshot={})
                return True
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool, patch.object(importing, '_fill_sources_locked', side_effect=pause):
            first = pool.submit(writer)
            try:
                self.assertTrue(locked.wait(15))
                self.assertTrue(pool.submit(insert_items).result(timeout=10))
                self.assertFalse(first.done())
            finally:
                release.set()
            first.result(timeout=30)
        self.assertEqual(InterviewItem.objects.filter(interview=interview).count(), 2)
        self.assertTrue(QuestionRevision.objects.get(question=q1, revision=target.version).sources)

    def test_import_question_lock_does_not_block_item_foreign_keys(self):
        self._assert_question_lock_allows_immediate_item_foreign_keys(standalone=False)

    def test_backfill_question_lock_does_not_block_item_foreign_keys(self):
        self._assert_question_lock_allows_immediate_item_foreign_keys(standalone=True)
