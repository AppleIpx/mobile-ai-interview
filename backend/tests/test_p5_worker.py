"""P5: обобщённый claim, durable-бюджеты и recovery LLM-стадий."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.accounts.models import Consent
from apps.common.errors import APIError
from apps.interviews import outbox, worker
from apps.interviews.models import (
    AnswerState,
    Interview,
    ItemState,
    Job,
    JobOutbox,
    JobStage,
    JobState,
)
from apps.interviews.services import retry_answer
from tests.p5_support import (
    create_job,
    create_llm_item,
    create_user,
    p5_snapshot,
)
from tests.support import make_catalog


class WorkerFixture(TestCase):
    def setUp(self):
        self.catalog = make_catalog()
        self.user = create_user()
        self.override = override_settings(
            JOB_LEASE_SECONDS=300,
            JOB_DEADLINE_SECONDS=1800,
            JOB_HEARTBEAT_SECONDS=3600,
            LLM_MAX_GENERATION_ATTEMPTS=3,
            LLM_MAX_OAUTH_ATTEMPTS=2,
            LLM_MAX_SCHEMA_RETRIES=1,
        )
        self.override.enable()
        self.addCleanup(self.override.disable)
        Consent.objects.create(user=self.user, version=settings.CONSENT_VERSION)

    def make_job(
        self,
        *,
        stage,
        item_state,
        answer_state=AnswerState.SUBMITTED,
        snapshot=None,
    ):
        interview, item, main, clarification = create_llm_item(
            user=self.user,
            specialization=self.catalog.specialization,
            topic=self.catalog.topic,
            item_state=item_state,
            answer_state=answer_state,
            snapshot=snapshot,
        )
        answer = main if stage == JobStage.DECISION else main
        job = create_job(
            answer=answer, stage=stage, generation=interview.generation
        )
        return interview, item, main, job


class ClaimTests(WorkerFixture):
    def test_claim_decision_and_evaluation(self):
        for stage, state in (
            (JobStage.DECISION, ItemState.DECISION_PENDING),
            (JobStage.EVALUATION, ItemState.EVALUATION_PENDING),
        ):
            with self.subTest(stage=stage):
                interview, item, main, job = self.make_job(
                    stage=stage, item_state=state
                )
                claim = worker.claim_job(job.pk, job.generation)
                self.assertIsNotNone(claim)
                job.refresh_from_db()
                self.assertEqual(job.state, JobState.PROCESSING)
                Interview.objects.filter(pk=interview.pk).update(state="completed")

    def test_clarification_stage_is_not_claimable(self):
        interview, item, main, clarification = create_llm_item(
            user=self.user,
            specialization=self.catalog.specialization,
            topic=self.catalog.topic,
            item_state=ItemState.AWAITING_CLARIFICATION,
        )
        job = create_job(
            answer=main, stage=JobStage.CLARIFICATION, generation=interview.generation
        )
        self.assertIsNone(worker.claim_job(job.pk, job.generation))

    def test_claim_requires_submitted_answer(self):
        interview, item, main, job = self.make_job(
            stage=JobStage.DECISION,
            item_state=ItemState.DECISION_PENDING,
            answer_state=AnswerState.TRANSCRIPT_READY,
        )
        self.assertIsNone(worker.claim_job(job.pk, job.generation))

    def test_claim_rejects_stale_generation(self):
        interview, item, main, job = self.make_job(
            stage=JobStage.DECISION, item_state=ItemState.DECISION_PENDING
        )
        Interview.objects.filter(pk=interview.pk).update(
            generation=interview.generation + 1
        )
        self.assertIsNone(worker.claim_job(job.pk, job.generation))


class TranscriptionStageGuardTests(WorkerFixture):
    def test_run_transcription_does_not_claim_llm_stages(self):
        for stage, state in (
            (JobStage.DECISION, ItemState.DECISION_PENDING),
            (JobStage.EVALUATION, ItemState.EVALUATION_PENDING),
        ):
            with self.subTest(stage=stage):
                interview, item, main, _clarification = create_llm_item(
                    user=self.user,
                    specialization=self.catalog.specialization,
                    topic=self.catalog.topic,
                    item_state=state,
                )
                job = create_job(
                    answer=main,
                    stage=stage,
                    generation=interview.generation,
                )
                with patch.object(worker.stt_client, "transcribe") as transcribe:
                    self.assertEqual(
                        worker.run_transcription(job.pk, job.generation),
                        "not_claimed",
                    )
                    transcribe.assert_not_called()
                job.refresh_from_db()
                self.assertEqual(job.state, JobState.PENDING)
                Interview.objects.filter(pk=interview.pk).update(
                    state="completed"
                )


class ReserveTests(WorkerFixture):
    def test_generation_budget_is_three(self):
        interview, item, main, job = self.make_job(
            stage=JobStage.DECISION, item_state=ItemState.DECISION_PENDING
        )
        claim = worker.claim_job(job.pk, job.generation)
        counts = [
            worker.reserve_llm_generation_attempt(
                job.pk, claim.token, claim.generation
            )
            for _ in range(4)
        ]
        self.assertEqual(counts, [1, 2, 3, None])
        job.refresh_from_db()
        self.assertEqual(job.physical_attempts, 3)

    def test_oauth_budget_is_two(self):
        interview, item, main, job = self.make_job(
            stage=JobStage.EVALUATION, item_state=ItemState.EVALUATION_PENDING
        )
        claim = worker.claim_job(job.pk, job.generation)
        counts = [
            worker.reserve_oauth_attempt(job.pk, claim.token, claim.generation)
            for _ in range(3)
        ]
        self.assertEqual(counts, [1, 2, None])
        job.refresh_from_db()
        self.assertEqual(job.oauth_attempts, 2)

    def test_schema_retry_budget_is_one(self):
        interview, item, main, job = self.make_job(
            stage=JobStage.EVALUATION, item_state=ItemState.EVALUATION_PENDING
        )
        claim = worker.claim_job(job.pk, job.generation)
        self.assertEqual(
            worker.reserve_schema_retry(job.pk, claim.token, claim.generation), 1
        )
        self.assertIsNone(
            worker.reserve_schema_retry(job.pk, claim.token, claim.generation)
        )

    def test_reservation_requires_valid_claim(self):
        import uuid

        interview, item, main, job = self.make_job(
            stage=JobStage.DECISION, item_state=ItemState.DECISION_PENDING
        )
        claim = worker.claim_job(job.pk, job.generation)
        wrong = uuid.uuid4()
        self.assertIsNone(
            worker.reserve_llm_generation_attempt(job.pk, wrong, claim.generation)
        )
        job.refresh_from_db()
        self.assertEqual(job.physical_attempts, 0)


class RecoveryTests(WorkerFixture):
    def test_recovery_requeues_llm_without_resetting_budgets(self):
        interview, item, main, job = self.make_job(
            stage=JobStage.DECISION, item_state=ItemState.DECISION_PENDING
        )
        now = timezone.now()
        claim = worker.claim_job(job.pk, job.generation, now=now)
        worker.reserve_llm_generation_attempt(job.pk, claim.token, claim.generation, now=now)
        worker.reserve_oauth_attempt(job.pk, claim.token, claim.generation, now=now)
        worker.reserve_schema_retry(job.pk, claim.token, claim.generation, now=now)
        Job.objects.filter(pk=job.pk).update(
            claim_expires_at=now - timedelta(seconds=1)
        )
        result = worker.recover_expired_jobs(now=now)
        self.assertEqual(result["recovered"], 1)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.PENDING)
        self.assertEqual(job.error_code, "LLM_LEASE_EXPIRED")
        self.assertEqual(job.physical_attempts, 1)
        self.assertEqual(job.oauth_attempts, 1)
        self.assertEqual(job.schema_retries, 1)
        self.assertTrue(JobOutbox.objects.filter(job=job).exists())

    def test_recovery_after_deadline_fails_llm(self):
        interview, item, main, job = self.make_job(
            stage=JobStage.EVALUATION, item_state=ItemState.EVALUATION_PENDING
        )
        now = timezone.now()
        worker.claim_job(job.pk, job.generation, now=now)
        Job.objects.filter(pk=job.pk).update(
            claim_expires_at=now - timedelta(seconds=1),
            deadline=now - timedelta(seconds=1),
        )
        result = worker.recover_expired_jobs(now=now)
        self.assertEqual(result["failed"], 1)
        job.refresh_from_db()
        main.refresh_from_db()
        item.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error_code, "LLM_DEADLINE_EXCEEDED")
        self.assertEqual(main.state, AnswerState.FAILED)
        self.assertEqual(main.error_job_id, job.pk)
        self.assertEqual(item.state, ItemState.FAILED)

    def test_recovery_exhausted_llm_fails(self):
        interview, item, main, job = self.make_job(
            stage=JobStage.EVALUATION, item_state=ItemState.EVALUATION_PENDING
        )
        now = timezone.now()
        worker.claim_job(job.pk, job.generation, now=now)
        Job.objects.filter(pk=job.pk).update(
            physical_attempts=3,
            claim_expires_at=now - timedelta(seconds=1),
        )
        result = worker.recover_expired_jobs(now=now)
        self.assertEqual(result["failed"], 1)
        job.refresh_from_db()
        self.assertEqual(job.error_code, "LLM_RETRY_EXHAUSTED")


class OutboxQueueTests(WorkerFixture):
    def test_llm_stages_publish_to_default_queue(self):
        import config.celery as celery_module

        interview, item, main, job = self.make_job(
            stage=JobStage.DECISION, item_state=ItemState.DECISION_PENDING
        )

        class FakeApp:
            def __init__(self):
                self.calls = []

            def send_task(self, name, args, queue, **kwargs):
                self.calls.append((name, args, queue))

        fake = FakeApp()
        with patch.object(celery_module, "app", fake):
            outbox._publish(job.pk, job.generation, JobStage.DECISION)
            outbox._publish(job.pk, job.generation, JobStage.EVALUATION)
            outbox._publish(job.pk, job.generation, JobStage.TRANSCRIPTION)
        self.assertEqual(
            [call[2] for call in fake.calls],
            ["default", "default", "transcription"],
        )


class CancellationTests(WorkerFixture):
    def test_account_cancellation_cancels_llm_jobs(self):
        from django.db import transaction

        from apps.interviews.services import cancel_pending_work_for_user

        interview, item, main, job = self.make_job(
            stage=JobStage.DECISION, item_state=ItemState.DECISION_PENDING
        )
        with transaction.atomic():
            cancel_pending_work_for_user(self.user, timezone.now())
        job.refresh_from_db()
        interview.refresh_from_db()
        self.assertEqual(job.state, JobState.CANCELLED)
        self.assertEqual(interview.generation, 1)


class UserRetryTests(WorkerFixture):
    def _mark_failed(self, *, answer, item, job, attempt=1):
        job.state = JobState.FAILED
        job.attempt = attempt
        job.physical_attempts = 3
        job.oauth_attempts = 2
        job.schema_retries = 1
        job.save(
            update_fields=[
                "state",
                "attempt",
                "physical_attempts",
                "oauth_attempts",
                "schema_retries",
                "updated_at",
            ]
        )
        answer.state = AnswerState.FAILED
        answer.error = {"error": {"code": "SERVICE_UNAVAILABLE"}}
        answer.error_job = job
        answer.save(update_fields=["state", "error", "error_job", "updated_at"])
        item.state = ItemState.FAILED
        item.save(update_fields=["state", "updated_at"])

    def test_llm_retry_gets_new_budget(self):
        interview, item, main, job = self.make_job(
            stage=JobStage.DECISION, item_state=ItemState.DECISION_PENDING
        )
        self._mark_failed(answer=main, item=item, job=job, attempt=1)
        retried, retried_item, _interview = retry_answer(self.user, main.pk)
        new_job = Job.objects.get(answer=main, stage=JobStage.DECISION, attempt=2)
        self.assertEqual(new_job.state, JobState.PENDING)
        self.assertEqual(new_job.physical_attempts, 0)
        self.assertEqual(new_job.oauth_attempts, 0)
        self.assertEqual(new_job.schema_retries, 0)
        self.assertEqual(retried.state, AnswerState.SUBMITTED)
        self.assertEqual(retried_item.state, ItemState.DECISION_PENDING)
        self.assertTrue(JobOutbox.objects.filter(job=new_job).exists())

    def test_third_user_retry_is_rejected(self):
        interview, item, main, job = self.make_job(
            stage=JobStage.EVALUATION, item_state=ItemState.EVALUATION_PENDING
        )
        self._mark_failed(answer=main, item=item, job=job, attempt=3)
        with self.assertRaises(APIError):
            retry_answer(self.user, main.pk)
