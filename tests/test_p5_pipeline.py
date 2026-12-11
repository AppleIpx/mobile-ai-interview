"""P5: decision/evaluation pipeline на детерминированном fake-провайдере."""

from __future__ import annotations

import uuid
from datetime import timedelta

from django.conf import settings
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.accounts.models import Consent
from apps.evaluation.llm import pipeline
from apps.evaluation.llm.errors import (
    LLMAuthError,
    LLMRefusalError,
    LLMSchemaError,
    LLMTransientError,
)
from apps.evaluation.models import Evaluation
from apps.interviews.models import (
    AnswerState,
    Interview,
    InterviewState,
    ItemState,
    Job,
    JobOutbox,
    JobStage,
    JobState,
)
from tests import fake_llm
from tests.p5_support import (
    create_job,
    create_llm_item,
    create_user,
    decision_payload,
    evaluation_payload,
    p5_rubric,
    p5_snapshot,
)
from tests.support import make_catalog


class PipelineFixture(TestCase):
    def setUp(self):
        self.catalog = make_catalog()
        self.user = create_user()
        Consent.objects.create(user=self.user, version=settings.CONSENT_VERSION)
        self.override = override_settings(
            LLM_PROVIDER_FACTORY="tests.fake_llm.factory",
            LLM_MAX_GENERATION_ATTEMPTS=3,
            LLM_MAX_OAUTH_ATTEMPTS=2,
            LLM_MAX_SCHEMA_RETRIES=1,
            LLM_MAX_RETRY_AFTER_SECONDS=30,
            LLM_MAX_PROMPT_CHARS=24000,
            LLM_MAX_OUTPUT_TOKENS=1200,
            CONSENT_VERSION=settings.CONSENT_VERSION,
        )
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.addCleanup(setattr, fake_llm, "CURRENT", None)

    def provider(self, responses, **kwargs):
        provider = fake_llm.FakeProvider(responses, **kwargs)
        fake_llm.CURRENT = provider
        return provider

    def make_decision(self, *, mode="interview", **kwargs):
        interview, item, main, clarification = create_llm_item(
            user=self.user,
            specialization=self.catalog.specialization,
            topic=self.catalog.topic,
            mode=mode,
            item_state=ItemState.DECISION_PENDING,
            answer_state=AnswerState.SUBMITTED,
            **kwargs,
        )
        job = create_job(
            answer=main,
            stage=JobStage.DECISION,
            generation=interview.generation,
        )
        return interview, item, main, clarification, job

    def make_evaluation(
        self,
        *,
        mode="training",
        answer_kind="main",
        item_state=ItemState.EVALUATION_PENDING,
        answer_state=AnswerState.SUBMITTED,
        with_clarification=False,
        clarifying=False,
        snapshot=None,
        stage=JobStage.EVALUATION,
    ):
        interview, item, main, clarification = create_llm_item(
            user=self.user,
            specialization=self.catalog.specialization,
            topic=self.catalog.topic,
            mode=mode,
            answer_kind=answer_kind,
            item_state=item_state,
            answer_state=answer_state,
            with_clarification=with_clarification,
            clarifying=clarifying,
            snapshot=snapshot,
        )
        answer = main if answer_kind == "main" else clarification
        job = create_job(
            answer=answer, stage=stage, generation=interview.generation
        )
        return interview, item, main, clarification, job

    def run_job(self, job, *, now=None):
        return pipeline.run_llm_job(job.pk, job.generation, now=now)


class DecisionPipelineTests(PipelineFixture):
    def test_creates_one_clarification_under_limits(self):
        interview, item, main, _clarification, job = self.make_decision()
        self.provider(
            [
                decision_payload(
                    need=True,
                    criterion_id="correctness",
                    uncertainty="Неясно, что именно оптимизируется",
                    question="Что именно вы имели в виду под оптимизацией?",
                )
            ]
        )
        self.assertEqual(self.run_job(job), "clarification")
        item.refresh_from_db()
        interview.refresh_from_db()
        job.refresh_from_db()
        main.refresh_from_db()
        self.assertEqual(item.state, ItemState.AWAITING_CLARIFICATION)
        self.assertEqual(
            item.clarification, "Что именно вы имели в виду под оптимизацией?"
        )
        self.assertFalse(item.decision["fallback"])
        self.assertTrue(item.decision["clarification_created"])
        self.assertEqual(interview.clarifications_used, 1)
        self.assertEqual(job.state, JobState.COMPLETED)
        self.assertEqual(main.state, AnswerState.SUBMITTED)

    def test_limit_exhausted_goes_to_evaluation_without_clarification(self):
        interview, item, main, _clarification, job = self.make_decision()
        interview.clarifications_used = 3
        interview.save(update_fields=["clarifications_used"])
        self.provider(
            [
                decision_payload(
                    need=True,
                    criterion_id="completeness",
                    uncertainty="Неясно",
                    question="Что именно неясно?",
                )
            ]
        )
        self.assertEqual(self.run_job(job), "evaluation")
        item.refresh_from_db()
        job.refresh_from_db()
        self.assertIsNone(item.clarification)
        self.assertEqual(item.state, ItemState.EVALUATION_PENDING)
        self.assertEqual(job.state, JobState.COMPLETED)
        self.assertTrue(
            Job.objects.filter(
                answer=main, stage=JobStage.EVALUATION, state=JobState.PENDING
            ).exists()
        )
        self.assertTrue(JobOutbox.objects.filter(job__answer=main).exists())

    def test_existing_clarification_goes_to_evaluation(self):
        interview, item, main, _clarification, job = self.make_decision(
            with_clarification=True
        )
        self.provider(
            [
                decision_payload(
                    need=True,
                    criterion_id="principles",
                    uncertainty="Неясно",
                    question="Что именно неясно?",
                )
            ]
        )
        self.assertEqual(self.run_job(job), "evaluation")
        item.refresh_from_db()
        self.assertEqual(item.state, ItemState.EVALUATION_PENDING)
        self.assertEqual(item.clarification, "Уточните, что именно вы имеете в виду?")

    def test_attached_evaluation_is_saved_without_extra_call(self):
        interview, item, main, _clarification, job = self.make_decision()
        provider = self.provider(
            [decision_payload(evaluation=evaluation_payload((2, 2, 1, 0)))]
        )
        self.assertEqual(self.run_job(job), "evaluated")
        item.refresh_from_db()
        interview.refresh_from_db()
        job.refresh_from_db()
        evaluation = Evaluation.objects.get(item=item)
        self.assertEqual(evaluation.score, 80)
        self.assertEqual(item.state, ItemState.EVALUATED)
        self.assertEqual(job.state, JobState.COMPLETED)
        self.assertEqual(len(provider.calls), 1)
        self.assertFalse(
            Job.objects.filter(answer=main, stage=JobStage.EVALUATION).exists()
        )
        self.assertEqual(interview.state, InterviewState.COMPLETED)

    def test_no_attached_evaluation_creates_evaluation_job(self):
        interview, item, main, _clarification, job = self.make_decision()
        self.provider([decision_payload()])
        self.assertEqual(self.run_job(job), "evaluation")
        item.refresh_from_db()
        self.assertEqual(item.state, ItemState.EVALUATION_PENDING)
        self.assertTrue(
            Job.objects.filter(answer=main, stage=JobStage.EVALUATION).exists()
        )

    def test_schema_invalid_twice_falls_back_without_clarification(self):
        interview, item, main, _clarification, job = self.make_decision()
        provider = self.provider(["not json", "still not json"])
        self.assertEqual(self.run_job(job), "evaluation")
        item.refresh_from_db()
        job.refresh_from_db()
        self.assertEqual(len(provider.calls), 2)
        self.assertEqual(job.state, JobState.COMPLETED)
        self.assertEqual(job.error_code, "DECISION_SCHEMA_FALLBACK")
        self.assertEqual(job.schema_retries, 1)
        self.assertEqual(item.state, ItemState.EVALUATION_PENDING)
        self.assertIsNone(item.clarification)
        self.assertTrue(item.decision["fallback"])
        self.assertTrue(
            Job.objects.filter(answer=main, stage=JobStage.EVALUATION).exists()
        )

    def test_schema_invalid_once_then_valid(self):
        interview, item, _main, _clarification, job = self.make_decision()
        provider = self.provider(["bad json", decision_payload()])
        self.assertEqual(self.run_job(job), "evaluation")
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.COMPLETED)
        self.assertEqual(job.schema_retries, 1)
        self.assertEqual(job.physical_attempts, 2)
        self.assertEqual(provider.generation_http_calls, 2)
        self.assertEqual(len(provider.calls), 2)
        self.assertEqual(provider.calls[1]["messages"][1].content.count("bad json"), 0)
        self.assertIn("валидацию", provider.calls[1]["messages"][1].content)

    def test_provider_schema_error_is_retried_once(self):
        interview, item, _main, _clarification, job = self.make_decision()
        provider = self.provider(
            [
                LLMSchemaError("finish length", schema_errors=["finish_reason=length"]),
                decision_payload(),
            ]
        )
        self.assertEqual(self.run_job(job), "evaluation")
        job.refresh_from_db()
        self.assertEqual(job.physical_attempts, 2)
        self.assertEqual(job.schema_retries, 1)
        self.assertEqual(provider.generation_http_calls, 2)

    def test_transient_schedules_retry_and_keeps_budget(self):
        interview, item, _main, _clarification, job = self.make_decision()
        provider = self.provider(
            [LLMTransientError("429", retry_after=1), decision_payload()]
        )
        self.assertEqual(self.run_job(job), "retry")
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.PENDING)
        self.assertEqual(job.physical_attempts, 1)
        self.assertEqual(provider.generation_http_calls, 1)
        self.assertIsNotNone(job.next_attempt_at)
        self.assertTrue(JobOutbox.objects.filter(job=job).exists())

        Job.objects.filter(pk=job.pk).update(next_attempt_at=timezone.now() - timedelta(seconds=1))
        job.refresh_from_db()
        self.assertEqual(self.run_job(job), "evaluation")
        job.refresh_from_db()
        self.assertEqual(job.physical_attempts, 2)
        self.assertEqual(provider.generation_http_calls, 2)
        self.assertEqual(len(provider.calls), 2)

    def test_transient_exhausts_three_attempts(self):
        interview, item, main, _clarification, job = self.make_decision()
        provider = self.provider(
            [
                LLMTransientError("503"),
                LLMTransientError("503"),
                LLMTransientError("503"),
            ]
        )
        results = []
        for _ in range(3):
            Job.objects.filter(pk=job.pk).update(
                next_attempt_at=timezone.now() - timedelta(seconds=1)
            )
            job.refresh_from_db()
            results.append(self.run_job(job))
        job.refresh_from_db()
        item.refresh_from_db()
        main.refresh_from_db()
        self.assertEqual(results[:2], ["retry", "retry"])
        self.assertEqual(results[2], "failed")
        self.assertEqual(len(provider.calls), 3)
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error_code, "LLM_RETRY_EXHAUSTED")
        self.assertEqual(job.physical_attempts, 3)
        self.assertEqual(main.state, AnswerState.FAILED)
        self.assertEqual(main.error["error"]["code"], "SERVICE_UNAVAILABLE")
        self.assertEqual(main.error_job_id, job.pk)
        self.assertEqual(item.state, ItemState.FAILED)

    def test_retry_after_too_long_fails_without_waiting(self):
        interview, item, main, _clarification, job = self.make_decision()
        provider = self.provider([LLMTransientError("429", retry_after=31)])
        self.assertEqual(self.run_job(job), "failed")
        job.refresh_from_db()
        self.assertEqual(len(provider.calls), 1)
        self.assertEqual(job.error_code, "LLM_RETRY_AFTER_TOO_LONG")
        main.refresh_from_db()
        self.assertEqual(main.state, AnswerState.FAILED)

    def test_auth_failure_is_not_retried_and_not_scored(self):
        interview, item, main, _clarification, job = self.make_decision()
        provider = self.provider([LLMAuthError("401")])
        self.assertEqual(self.run_job(job), "failed")
        job.refresh_from_db()
        main.refresh_from_db()
        self.assertEqual(len(provider.calls), 1)
        self.assertEqual(job.physical_attempts, 1)
        self.assertEqual(provider.generation_http_calls, 1)
        self.assertEqual(job.error_code, "LLM_UNAUTHORIZED")
        self.assertEqual(main.error["error"]["code"], "UNAUTHENTICATED")
        self.assertFalse(Evaluation.objects.filter(item=item).exists())

    def test_refusal_fails_without_score(self):
        interview, item, main, _clarification, job = self.make_decision()
        self.provider([LLMRefusalError("blacklist")])
        self.assertEqual(self.run_job(job), "failed")
        job.refresh_from_db()
        self.assertEqual(job.error_code, "LLM_REFUSAL")
        self.assertFalse(Evaluation.objects.filter(item=item).exists())

    def test_oauth_budget_is_exhausted_before_third_network(self):
        interview, item, main, _clarification, job = self.make_decision()
        provider = self.provider([decision_payload()], oauth_reservations=3)
        self.assertEqual(self.run_job(job), "failed")
        job.refresh_from_db()
        self.assertEqual(job.error_code, "LLM_OAUTH_EXHAUSTED")
        self.assertEqual(job.oauth_attempts, 2)
        self.assertEqual(job.physical_attempts, 0)
        self.assertEqual(provider.oauth_calls, 2)
        self.assertEqual(provider.generation_http_calls, 0)

    def test_missing_consent_fails_without_calling_provider(self):
        Consent.objects.filter(user=self.user).delete()
        interview, item, main, _clarification, job = self.make_decision()
        provider = self.provider([decision_payload()])
        self.assertEqual(self.run_job(job), "failed")
        job.refresh_from_db()
        main.refresh_from_db()
        self.assertEqual(len(provider.calls), 0)
        self.assertEqual(job.error_code, "CONSENT_REQUIRED")
        self.assertEqual(main.error["error"]["code"], "CONSENT_REQUIRED")

    def test_oauth_transient_exhaustion_does_not_consume_generation(self):
        interview, item, main, _clarification, job = self.make_decision()
        provider = self.provider(
            [],
            oauth_reservations=2,
            pre_generation_exception=LLMTransientError(
                "oauth down", retry_after=1
            ),
        )
        self.assertEqual(self.run_job(job), "failed")
        job.refresh_from_db()
        main.refresh_from_db()
        item.refresh_from_db()
        self.assertEqual(job.physical_attempts, 0)
        self.assertEqual(job.oauth_attempts, 2)
        self.assertEqual(provider.generation_http_calls, 0)
        self.assertEqual(job.error_code, "LLM_OAUTH_EXHAUSTED")
        self.assertEqual(main.state, AnswerState.FAILED)
        self.assertEqual(item.state, ItemState.FAILED)

    def test_oauth_auth_failure_does_not_consume_generation(self):
        interview, item, main, _clarification, job = self.make_decision()
        provider = self.provider(
            [],
            oauth_reservations=1,
            pre_generation_exception=LLMAuthError("oauth 401"),
        )
        self.assertEqual(self.run_job(job), "failed")
        job.refresh_from_db()
        main.refresh_from_db()
        self.assertEqual(job.physical_attempts, 0)
        self.assertEqual(job.oauth_attempts, 1)
        self.assertEqual(provider.generation_http_calls, 0)
        self.assertEqual(job.error_code, "LLM_UNAUTHORIZED")
        self.assertEqual(main.error["error"]["code"], "UNAUTHENTICATED")

    def test_missing_config_does_not_consume_generation(self):
        ca_bundle = settings.GIGACHAT_CA_BUNDLE
        first = self.make_decision()
        with override_settings(
            LLM_PROVIDER_FACTORY="apps.evaluation.llm.factory.build_provider",
            GIGACHAT_CREDENTIALS="secret",
            GIGACHAT_CA_BUNDLE="/missing/ca.pem",
        ):
            self.assertEqual(self.run_job(first[4]), "failed")
        first_job = Job.objects.get(pk=first[4].pk)
        self.assertEqual(first_job.physical_attempts, 0)
        self.assertEqual(first_job.error_code, "LLM_CONFIG")
        Interview.objects.filter(pk=first[0].pk).update(
            state=InterviewState.COMPLETED
        )

        second = self.make_decision()
        with override_settings(
            LLM_PROVIDER_FACTORY="apps.evaluation.llm.factory.build_provider",
            GIGACHAT_CREDENTIALS="",
            GIGACHAT_CA_BUNDLE=ca_bundle,
        ):
            self.assertEqual(self.run_job(second[4]), "failed")
        second_job = Job.objects.get(pk=second[4].pk)
        self.assertEqual(second_job.physical_attempts, 0)
        self.assertEqual(second_job.error_code, "LLM_CONFIG")

    def test_success_records_exactly_one_generation(self):
        interview, item, _main, _clarification, job = self.make_decision()
        provider = self.provider([decision_payload()])
        self.assertEqual(self.run_job(job), "evaluation")
        job.refresh_from_db()
        self.assertEqual(job.physical_attempts, 1)
        self.assertEqual(provider.generation_http_calls, 1)

    def test_prompt_too_long_fails_without_generation(self):
        interview, item, main, _clarification, job = self.make_decision()
        provider = self.provider([decision_payload()])
        with override_settings(LLM_MAX_PROMPT_CHARS=10):
            self.assertEqual(self.run_job(job), "failed")
        job.refresh_from_db()
        self.assertEqual(job.physical_attempts, 0)
        self.assertEqual(len(provider.calls), 0)
        self.assertEqual(provider.generation_http_calls, 0)
        self.assertEqual(job.error_code, "LLM_INPUT_INVALID")

    def test_claim_lost_in_generation_callback_does_not_commit(self):
        interview, item, main, _clarification, job = self.make_decision()

        def lose_claim():
            Job.objects.filter(pk=job.pk).update(claim_token=uuid.uuid4())

        provider = self.provider(
            [decision_payload()], before_generation_attempt=lose_claim
        )
        self.assertEqual(self.run_job(job), "lease_lost")
        job.refresh_from_db()
        item.refresh_from_db()
        main.refresh_from_db()
        self.assertEqual(job.physical_attempts, 0)
        self.assertEqual(provider.generation_http_calls, 0)
        self.assertEqual(job.state, JobState.PROCESSING)
        self.assertEqual(item.state, ItemState.DECISION_PENDING)
        self.assertIsNone(item.decision)
        self.assertEqual(main.state, AnswerState.SUBMITTED)

    def test_bad_snapshot_rubric_fails_without_provider_call(self):
        bad = p5_rubric()
        bad["criteria"][0]["weight"] = 50
        interview, item, main, _clarification, job = self.make_decision(
            snapshot=p5_snapshot(rubric=bad)
        )
        provider = self.provider([decision_payload()])
        self.assertEqual(self.run_job(job), "failed")
        job.refresh_from_db()
        self.assertEqual(len(provider.calls), 0)
        self.assertEqual(job.error_code, "LLM_SCHEMA_INVALID")

    def test_training_mode_decision_is_rejected(self):
        interview, item, main, _clarification, job = self.make_decision(
            mode="training"
        )
        provider = self.provider([decision_payload()])
        self.assertEqual(self.run_job(job), "failed")
        self.assertEqual(len(provider.calls), 0)
        job.refresh_from_db()
        self.assertEqual(job.error_code, "LLM_INVALID_STAGE")

    def test_stale_generation_does_not_commit(self):
        interview, item, main, _clarification, job = self.make_decision()

        def bump():
            from apps.interviews.models import Interview

            Interview.objects.filter(pk=interview.pk).update(
                generation=interview.generation + 1
            )

        self.provider([decision_payload()], before_generate=bump)
        self.assertEqual(self.run_job(job), "stale")
        item.refresh_from_db()
        self.assertEqual(item.state, ItemState.DECISION_PENDING)
        self.assertIsNone(item.decision)

    def test_worker_run_job_dispatches_llm_stage(self):
        from apps.interviews import worker

        interview, item, _main, _clarification, job = self.make_decision()
        self.provider([decision_payload()])
        self.assertEqual(
            worker.run_job(job.pk, job.generation), "evaluation"
        )


class EvaluationPipelineTests(PipelineFixture):
    def test_deterministic_score_and_feedback(self):
        interview, item, main, _clarification, job = self.make_evaluation()
        shuffled = evaluation_payload(
            (1, 2, 1, 0),
            ids=("terminology", "correctness", "completeness", "principles"),
        )
        self.provider([shuffled])
        self.assertEqual(self.run_job(job), "completed")
        item.refresh_from_db()
        job.refresh_from_db()
        evaluation = Evaluation.objects.get(item=item)
        self.assertEqual(evaluation.score, 60)
        self.assertEqual(
            [criterion["id"] for criterion in evaluation.raw["criteria"]],
            ["correctness", "completeness", "principles", "terminology"],
        )
        self.assertEqual(
            [criterion["points"] for criterion in evaluation.raw["criteria"]],
            [40, 15, 0, 5],
        )
        self.assertEqual(evaluation.raw["errors"][0]["issue"], "issue")
        self.assertEqual(evaluation.status, "completed")
        self.assertEqual(evaluation.model, "GigaChat-Fake")
        self.assertEqual(evaluation.prompt_version, "p5-evaluation-v1")
        self.assertEqual(evaluation.rubric_version, "revision-1")
        self.assertEqual(item.state, ItemState.EVALUATED)
        self.assertEqual(job.state, JobState.COMPLETED)

    def test_boundaries_zero_and_hundred(self):
        for levels, expected in (((0, 0, 0, 0), 0), ((2, 2, 2, 2), 100)):
            with self.subTest(levels=levels):
                interview, item, _main, _clarification, job = self.make_evaluation(
                    snapshot=p5_snapshot(text=f"Вопрос {expected}?")
                )
                self.provider([evaluation_payload(levels)])
                self.assertEqual(self.run_job(job), "completed")
                self.assertEqual(Evaluation.objects.get(item=item).score, expected)

    def test_schema_invalid_twice_fails_without_evaluation(self):
        interview, item, main, _clarification, job = self.make_evaluation()
        provider = self.provider(["bad", "bad"])
        self.assertEqual(self.run_job(job), "failed")
        item.refresh_from_db()
        main.refresh_from_db()
        job.refresh_from_db()
        self.assertEqual(len(provider.calls), 2)
        self.assertEqual(job.error_code, "LLM_SCHEMA_INVALID")
        self.assertEqual(main.state, AnswerState.FAILED)
        self.assertEqual(item.state, ItemState.FAILED)
        self.assertFalse(Evaluation.objects.filter(item=item).exists())

    def test_schema_invalid_once_then_valid(self):
        interview, item, _main, _clarification, job = self.make_evaluation()
        provider = self.provider(["bad", evaluation_payload((2, 2, 2, 2))])
        self.assertEqual(self.run_job(job), "completed")
        job.refresh_from_db()
        self.assertEqual(job.schema_retries, 1)
        self.assertEqual(len(provider.calls), 2)
        self.assertEqual(Evaluation.objects.get(item=item).score, 100)

    def test_duplicate_delivery_does_not_overwrite_completed_evaluation(self):
        interview, item, main, _clarification, job = self.make_evaluation()
        self.provider([evaluation_payload((2, 1, 0, 1))])
        self.assertEqual(self.run_job(job), "completed")
        original = Evaluation.objects.get(item=item)
        original_raw = original.raw

        duplicate = create_job(
            answer=main,
            stage=JobStage.EVALUATION,
            generation=interview.generation,
            attempt=2,
        )
        item.state = ItemState.EVALUATION_PENDING
        item.save(update_fields=["state", "updated_at"])
        self.provider([evaluation_payload((0, 0, 0, 0))])
        self.assertEqual(self.run_job(duplicate), "duplicate")
        duplicate.refresh_from_db()
        refreshed = Evaluation.objects.get(item=item)
        self.assertEqual(refreshed.score, original.score)
        self.assertEqual(refreshed.raw, original_raw)
        self.assertEqual(duplicate.state, JobState.COMPLETED)
        item.refresh_from_db()
        self.assertEqual(item.state, ItemState.EVALUATED)

    def test_stale_commit_does_not_create_evaluation(self):
        interview, item, _main, _clarification, job = self.make_evaluation()

        def bump():
            from apps.interviews.models import Interview

            Interview.objects.filter(pk=interview.pk).update(
                generation=interview.generation + 1
            )

        self.provider([evaluation_payload((2, 2, 2, 2))], before_generate=bump)
        self.assertEqual(self.run_job(job), "stale")
        self.assertFalse(Evaluation.objects.filter(item=item).exists())

    def test_clarification_evaluation_uses_both_answers(self):
        interview, item, _main, clarification, job = self.make_evaluation(
            mode="interview",
            answer_kind="clarification",
            with_clarification=True,
            clarifying=True,
            item_state=ItemState.EVALUATION_PENDING,
        )
        provider = self.provider([evaluation_payload((2, 2, 2, 2))])
        self.assertEqual(self.run_job(job), "completed")
        user = provider.calls[0]["messages"][1].content
        self.assertIn("BEGIN_MAIN_ANSWER", user)
        self.assertIn("BEGIN_CLARIFICATION_ANSWER", user)
        self.assertIn("Основной ответ кандидата.", user)
        self.assertIn("Уточняющий ответ кандидата.", user)

    def test_declined_clarification_evaluates_main_only(self):
        interview, item, _main, _clarification, job = self.make_evaluation(
            mode="interview",
            with_clarification=True,
            item_state=ItemState.EVALUATION_PENDING,
        )
        provider = self.provider([evaluation_payload((2, 2, 2, 2))])
        self.assertEqual(self.run_job(job), "completed")
        user = provider.calls[0]["messages"][1].content
        self.assertIn("BEGIN_MAIN_ANSWER", user)
        self.assertNotIn("CLARIFICATION_ANSWER", user)

    def test_missing_consent_does_not_call_provider(self):
        Consent.objects.filter(user=self.user).delete()
        interview, item, _main, _clarification, job = self.make_evaluation()
        provider = self.provider([evaluation_payload()])
        self.assertEqual(self.run_job(job), "failed")
        self.assertEqual(len(provider.calls), 0)
        self.assertFalse(Evaluation.objects.filter(item=item).exists())

    def test_reference_and_alternatives_come_from_snapshot(self):
        snapshot = p5_snapshot(
            reference="Эталон из snapshot.",
            alternatives=["Альтернатива из snapshot."],
        )
        interview, item, _main, _clarification, job = self.make_evaluation(
            snapshot=snapshot
        )
        provider = self.provider([evaluation_payload((2, 2, 2, 2))])
        self.assertEqual(self.run_job(job), "completed")
        system = provider.calls[0]["messages"][0].content
        self.assertIn("Эталон из snapshot.", system)
        self.assertIn("Альтернатива из snapshot.", system)
        evaluation = Evaluation.objects.get(item=item)
        self.assertNotIn("reference_answer", evaluation.raw)
