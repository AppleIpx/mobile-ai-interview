"""Целостность каталога: общая тема, available_count и snapshot."""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.test import APIClient

from apps.catalog.models import (
    Question,
    QuestionRevision,
    Specialization,
    SpecializationTopic,
)
from tests.support import (
    accept_consent,
    create_interview,
    login_user,
    make_catalog,
    register_user,
)


class CatalogIntegrityTests(TestCase):
    def setUp(self):
        self.catalog = make_catalog(questions=1)
        self.first_question = Question.objects.get(
            specialization=self.catalog.specialization
        )
        self.second_spec = Specialization.objects.create(
            slug="frontend", name="Frontend"
        )
        SpecializationTopic.objects.create(
            specialization=self.second_spec, topic=self.catalog.topic
        )
        self.second_question = Question.objects.create(
            specialization=self.second_spec,
            topic=self.catalog.topic,
            level="junior",
        )
        self.second_revision = QuestionRevision.objects.create(
            question=self.second_question,
            revision=1,
            text="Общий вопрос второй специальности?",
            reference_answer="Эталон второй.",
            accepted_alternatives=[],
            rubric={},
            verified=True,
        )
        self.second_question.active_revision = self.second_revision
        self.second_question.save(update_fields=["active_revision"])

        self.client = APIClient()
        email, _ = register_user(self.client)
        tokens = login_user(self.client, email)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        accept_consent(self.client)

    def test_available_count_matches_selection_for_shared_topic(self):
        body = self.client.get("/api/v1/catalog?level=junior").json()
        counts = {
            spec["id"]: spec["topics"][0]["available_count"]
            for spec in body["specializations"]
        }
        self.assertEqual(counts[str(self.catalog.specialization.pk)], 1)
        self.assertEqual(counts[str(self.second_spec.pk)], 1)

        created = create_interview(
            self.client, self.catalog, question_count=1
        )
        self.assertEqual(created.status_code, 201, created.content)
        item = created.json()["items"][0]
        self.assertEqual(
            item["question"], self.first_question.active_revision.text
        )

    def test_active_revision_cannot_belong_to_another_question(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Question.objects.filter(pk=self.first_question.pk).update(
                    active_revision=self.second_revision
                )
        with self.assertRaises(ValueError):
            self.first_question.activate_revision(self.second_revision)

    def test_snapshot_does_not_change_after_active_revision_switch(self):
        created = create_interview(self.client, self.catalog, question_count=1)
        self.assertEqual(created.status_code, 201, created.content)
        original_text = created.json()["items"][0]["question"]

        new_revision = QuestionRevision.objects.create(
            question=self.first_question,
            revision=2,
            text="Новая редакция вопроса?",
            reference_answer="Новый эталон.",
            accepted_alternatives=["Новая альтернатива."],
            rubric={},
            verified=True,
        )
        self.first_question.activate_revision(new_revision)

        restored = self.client.get("/api/v1/interviews/active").json()
        self.assertEqual(restored["items"][0]["question"], original_text)
        self.assertNotEqual(restored["items"][0]["question"], new_revision.text)
