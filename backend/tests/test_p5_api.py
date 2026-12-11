"""P5: продуктовые сценарии training/interview, consent и видимость оценки."""

from __future__ import annotations

from django.conf import settings
from django.test import TestCase, override_settings

from apps.accounts.models import Consent
from apps.evaluation.llm.errors import LLMAuthError
from apps.evaluation.models import Evaluation
from apps.interviews import worker
from apps.interviews.models import (
    Answer,
    AnswerState,
    Interview,
    ItemState,
    Job,
    JobOutbox,
    JobStage,
    JobState,
)
from tests import fake_llm
from tests.p5_support import decision_payload, evaluation_payload
from tests.support import bootstrap, new_key


class ApiFixture(TestCase):
    def setUp(self):
        self.override = override_settings(
            LLM_PROVIDER_FACTORY="tests.fake_llm.factory",
            LLM_MAX_GENERATION_ATTEMPTS=3,
            LLM_MAX_OAUTH_ATTEMPTS=2,
            LLM_MAX_SCHEMA_RETRIES=1,
            LLM_MAX_RETRY_AFTER_SECONDS=30,
        )
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.addCleanup(setattr, fake_llm, "CURRENT", None)

    def provider(self, responses, **kwargs):
        provider = fake_llm.FakeProvider(responses, **kwargs)
        fake_llm.CURRENT = provider
        return provider

    def post_answer(self, client, item_id, *, kind="main", text):
        response = client.post(
            f"/api/v1/items/{item_id}/answers",
            {"kind": kind, "text": text},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def submit(self, client, answer_id):
        response = client.post(
            f"/api/v1/answers/{answer_id}/submit",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(response.status_code, 202, response.content)
        return response.json()

    def run_latest_job(self, *, stage):
        job = (
            Job.objects.filter(stage=stage, state=JobState.PENDING)
            .order_by("-created_at")
            .first()
        )
        self.assertIsNotNone(job, f"нет pending job {stage}")
        return worker.run_job(job.pk, job.generation)


class TrainingApiTests(ApiFixture):
    def test_training_evaluation_visible_immediately(self):
        catalog, email, tokens, client, interview = bootstrap(
            mode="training", question_count=1
        )
        item = interview["items"][0]
        answer = self.post_answer(
            client, item["id"], text="Индекс ускоряет поиск за счёт структуры."
        )
        self.submit(client, answer["id"])
        self.provider([evaluation_payload((2, 2, 2, 2))])
        self.assertEqual(self.run_latest_job(stage=JobStage.EVALUATION), "completed")

        detail = client.get(f"/api/v1/interviews/{interview['id']}").json()
        self.assertEqual(detail["state"], "completed")
        evaluation = detail["items"][0]["evaluation"]
        self.assertIsNotNone(evaluation)
        self.assertEqual(evaluation["score"], 100)
        self.assertEqual(len(evaluation["criteria"]), 4)
        self.assertEqual(
            evaluation["reference_answer"],
            "Эталонный ответ.",
        )
        self.assertEqual(
            evaluation["alternative_answers"], ["Альтернативный корректный ответ."]
        )


class InterviewApiTests(ApiFixture):
    def test_decision_clarification_evaluation_and_hidden_score(self):
        catalog, email, tokens, client, interview = bootstrap(
            mode="interview", question_count=2
        )
        first = interview["items"][0]
        main = self.post_answer(client, first["id"], text="Короткий ответ.")
        self.submit(client, main["id"])
        self.provider(
            [
                decision_payload(
                    need=True,
                    criterion_id="completeness",
                    uncertainty="Не хватает деталей",
                    question="Какой именно механизм вы имели в виду?",
                )
            ]
        )
        self.assertEqual(self.run_latest_job(stage=JobStage.DECISION), "clarification")

        detail = client.get(f"/api/v1/interviews/{interview['id']}").json()
        first = detail["items"][0]
        self.assertNotIn("decision", first)
        self.assertEqual(first["state"], "awaiting_clarification")
        self.assertEqual(
            first["clarification"], "Какой именно механизм вы имели в виду?"
        )
        self.assertEqual(detail["clarifications_used"], 1)

        clarification = self.post_answer(
            client,
            first["id"],
            kind="clarification",
            text="Я имел в виду индекс по колонке.",
        )
        self.submit(client, clarification["id"])
        self.provider([evaluation_payload((2, 2, 2, 2))])
        self.assertEqual(self.run_latest_job(stage=JobStage.EVALUATION), "completed")

        active = client.get(f"/api/v1/interviews/{interview['id']}").json()
        self.assertEqual(active["state"], "active")
        self.assertIsNone(active["items"][0]["evaluation"])

        finish = client.post(
            f"/api/v1/interviews/{interview['id']}/finish",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(finish.status_code, 200, finish.content)
        closed = finish.json()
        self.assertEqual(closed["state"], "partial")
        self.assertEqual(closed["items"][0]["evaluation"]["score"], 100)

    def test_attached_evaluation_is_hidden_until_finish(self):
        catalog, email, tokens, client, interview = bootstrap(
            mode="interview", question_count=2
        )
        first = interview["items"][0]
        main = self.post_answer(client, first["id"], text="Полный ответ.")
        self.submit(client, main["id"])
        self.provider(
            [decision_payload(evaluation=evaluation_payload((2, 2, 2, 2)))]
        )
        self.assertEqual(self.run_latest_job(stage=JobStage.DECISION), "evaluated")

        active = client.get(f"/api/v1/interviews/{interview['id']}").json()
        self.assertEqual(active["state"], "active")
        self.assertIsNone(active["items"][0]["evaluation"])
        self.assertEqual(active["items"][0]["state"], "evaluated")

        finish = client.post(
            f"/api/v1/interviews/{interview['id']}/finish",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(finish.status_code, 200, finish.content)
        self.assertIsNotNone(finish.json()["items"][0]["evaluation"])


class ConsentApiTests(ApiFixture):
    def test_submit_without_consent_is_forbidden_without_job(self):
        catalog, email, tokens, client, interview = bootstrap(
            mode="interview", question_count=1, consent=False
        )
        item = interview["items"][0]
        answer = self.post_answer(client, item["id"], text="Ответ без согласия.")
        response = client.post(
            f"/api/v1/answers/{answer['id']}/submit",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(response.json()["error"]["code"], "CONSENT_REQUIRED")
        self.assertFalse(
            Job.objects.filter(answer_id=answer["id"]).exists()
        )
        self.assertFalse(
            JobOutbox.objects.filter(job__answer_id=answer["id"]).exists()
        )

    def test_retry_llm_without_consent_is_forbidden(self):
        catalog, email, tokens, client, interview = bootstrap(
            mode="interview", question_count=1
        )
        item = interview["items"][0]
        answer = self.post_answer(client, item["id"], text="Ответ.")
        self.submit(client, answer["id"])
        self.provider([LLMAuthError("401")])
        self.assertEqual(self.run_latest_job(stage=JobStage.DECISION), "failed")
        failed_job = Job.objects.get(
            answer_id=answer["id"], stage=JobStage.DECISION, state=JobState.FAILED
        )
        Consent.objects.filter(
            user__email=email, version=settings.CONSENT_VERSION
        ).delete()
        response = client.post(
            f"/api/v1/answers/{answer['id']}/retry",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(
            Job.objects.filter(answer_id=answer["id"], stage=JobStage.DECISION).count(),
            1,
        )


class WorkerApiVisibilityTests(ApiFixture):
    def test_worker_failure_keeps_answer_failed_and_no_score(self):
        catalog, email, tokens, client, interview = bootstrap(
            mode="training", question_count=1
        )
        item = interview["items"][0]
        answer = self.post_answer(client, item["id"], text="Ответ.")
        self.submit(client, answer["id"])
        self.provider([LLMAuthError("401")])
        self.assertEqual(self.run_latest_job(stage=JobStage.EVALUATION), "failed")

        detail = client.get(f"/api/v1/interviews/{interview['id']}").json()
        self.assertEqual(detail["items"][0]["state"], "failed")
        self.assertIsNone(detail["items"][0]["evaluation"])
        self.assertEqual(
            detail["items"][0]["main_answer"]["error"]["error"]["code"], "UNAUTHENTICATED"
        )
        self.assertFalse(Evaluation.objects.filter(item_id=item["id"]).exists())
