"""P4-P5 FIX: восстановление зависших ``pending`` Job после публикации.

Проверяем, что потерянное опубликованное сообщение не оставляет Job
незавершённым навсегда: recovery создаёт новую outbox-запись через
существующий transactional outbox, уважая grace, backoff/Retry-After,
deadline, generation/fencing и durable-лимит повторных публикаций.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import os
from pathlib import Path
import tempfile
import uuid
from unittest.mock import patch

from django.conf import settings
from django.db import connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.accounts.models import Consent, User
from apps.interviews import outbox, worker
from apps.interviews.models import (
    Answer,
    AnswerKind,
    AnswerState,
    Interview,
    InterviewItem,
    InterviewState,
    ItemState,
    Job,
    JobOutbox,
    JobStage,
    JobState,
)
from tests.p5_support import create_llm_item
from tests.support import PASSWORD, make_catalog

GRACE_SECONDS = 60
MAX_REPUBLICATIONS = 2


class FixFixture:
    """Общая фикстура: каталог, пользователь, согласие и медиакаталог."""

    def setUp(self):
        super().setUp()
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        self.root = Path(self.media.name)
        self.override = override_settings(
            PRIVATE_MEDIA_ROOT=self.root,
            STT_URL="http://host.docker.internal:18767/v1/transcriptions",
            STT_TOKEN="secret",
            JOB_LEASE_SECONDS=300,
            JOB_DEADLINE_SECONDS=1800,
            JOB_QUEUE_DEADLINE_SECONDS=3600,
            JOB_HEARTBEAT_SECONDS=3600,
            JOB_MAX_PHYSICAL_ATTEMPTS=3,
            JOB_PENDING_RECOVERY_GRACE_SECONDS=GRACE_SECONDS,
            JOB_MAX_REPUBLICATIONS=MAX_REPUBLICATIONS,
            LLM_MAX_GENERATION_ATTEMPTS=3,
            LLM_MAX_OAUTH_ATTEMPTS=2,
            LLM_MAX_SCHEMA_RETRIES=1,
            LLM_MAX_RETRY_AFTER_SECONDS=30,
        )
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.catalog = make_catalog()
        self.user = User.objects.create_user(
            email=f"fix-{uuid.uuid4().hex[:10]}@example.com", password=PASSWORD
        )
        Consent.objects.create(user=self.user, version=settings.CONSENT_VERSION)

    # --- fixtures -------------------------------------------------------
    def make_interview(self, *, mode="training"):
        interview = Interview.objects.create(
            owner=self.user,
            specialization=self.catalog.specialization,
            level="junior",
            mode=mode,
            question_count=1,
        )
        item = InterviewItem.objects.create(
            interview=interview,
            ordinal=1,
            topic=self.catalog.topic,
            snapshot={"text": "Вопрос?", "reference_answer": "ref"},
            state=ItemState.AWAITING_MAIN,
        )
        return interview, item

    def make_transcription_job(
        self,
        *,
        answer_state=AnswerState.TRANSCRIBING,
        item_state=ItemState.MAIN_PROCESSING,
    ):
        interview, item = self.make_interview()
        name = uuid.uuid4().hex + ".audio"
        path = self.root / name
        path.write_bytes(b"RIFF-fake-audio")
        os.chmod(path, 0o600)
        answer = Answer.objects.create(
            item=item,
            kind=AnswerKind.MAIN,
            input_type="audio",
            state=answer_state,
            audio_path=name,
        )
        item.state = item_state
        item.save(update_fields=["state", "updated_at"])
        job = Job.objects.create(
            answer=answer,
            stage=JobStage.TRANSCRIPTION,
            attempt=1,
            state=JobState.PENDING,
            generation=interview.generation,
        )
        return interview, item, answer, job

    def make_llm_job(self, stage):
        item_state = (
            ItemState.DECISION_PENDING
            if stage == JobStage.DECISION
            else ItemState.EVALUATION_PENDING
        )
        interview, item, main, _clarification = create_llm_item(
            user=self.user,
            specialization=self.catalog.specialization,
            topic=self.catalog.topic,
            item_state=item_state,
        )
        job = Job.objects.create(
            answer=main,
            stage=stage,
            attempt=1,
            state=JobState.PENDING,
            generation=interview.generation,
        )
        return interview, item, main, job

    def mark_published(self, job):
        """Смоделировать успешную публикацию, после которой сообщение потеряно."""
        entry = JobOutbox.objects.create(
            job=job, generation=job.generation, available_at=timezone.now()
        )
        JobOutbox.objects.filter(pk=entry.pk).update(published_at=timezone.now())
        entry.refresh_from_db()
        return entry

    def age(self, job, *, now, seconds=GRACE_SECONDS + 10):
        Job.objects.filter(pk=job.pk).update(
            updated_at=now - timedelta(seconds=seconds)
        )

    def unpublished(self, job):
        return JobOutbox.objects.filter(job=job, published_at__isnull=True)


class PendingRecoveryTests(FixFixture, TestCase):
    def test_lost_published_message_is_republished_for_transcription(self):
        interview, item, answer, job = self.make_transcription_job()
        published = self.mark_published(job)
        now = timezone.now()
        self.age(job, now=now)

        result = worker.recover_expired_jobs(now=now)

        self.assertEqual(result["republished"], 1)
        self.assertEqual(result["recovered"], 0)
        self.assertEqual(result["failed"], 0)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.PENDING)
        self.assertEqual(job.republish_count, 1)
        self.assertEqual(job.error_code, "STT_REPUBLISHED")
        # Re-publication never starts the processing deadline; the durable
        # queue deadline set at creation stays in force.
        self.assertIsNone(job.deadline)
        self.assertIsNotNone(job.queue_deadline)
        self.assertGreater(job.queue_deadline, now)
        # Физические бюджеты не трогаются восстановлением.
        self.assertEqual(job.physical_attempts, 0)
        self.assertEqual(job.oauth_attempts, 0)
        self.assertEqual(job.schema_retries, 0)

        entry = self.unpublished(job).get()
        self.assertEqual(entry.generation, job.generation)
        self.assertGreaterEqual(entry.available_at, now)
        published.refresh_from_db()
        self.assertIsNotNone(published.published_at)

    def test_worker_error_before_claim_is_equivalent_and_republished(self):
        # Сообщение доставлено, worker упал до claim: Job остаётся pending,
        # outbox-запись уже published. Recovery должна опубликовать снова.
        interview, item, answer, job = self.make_transcription_job()
        self.mark_published(job)
        now = timezone.now()
        self.age(job, now=now)

        self.assertEqual(worker.recover_expired_jobs(now=now)["republished"], 1)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.PENDING)
        self.assertEqual(self.unpublished(job).count(), 1)

    def test_not_republished_before_grace(self):
        interview, item, answer, job = self.make_transcription_job()
        self.mark_published(job)

        result = worker.recover_expired_jobs(now=timezone.now())

        self.assertEqual(result["republished"], 0)
        self.assertEqual(self.unpublished(job).count(), 0)
        job.refresh_from_db()
        self.assertEqual(job.republish_count, 0)
        self.assertIsNone(job.deadline)

    def test_respects_next_attempt_at_backoff(self):
        interview, item, answer, job = self.make_transcription_job()
        self.mark_published(job)
        base = timezone.now()
        due = base + timedelta(seconds=30)
        Job.objects.filter(pk=job.pk).update(
            next_attempt_at=due,
            updated_at=base - timedelta(seconds=GRACE_SECONDS + 10),
        )

        earlier = worker.recover_expired_jobs(now=base)
        self.assertEqual(earlier["republished"], 0)
        self.assertEqual(self.unpublished(job).count(), 0)

        later = worker.recover_expired_jobs(now=due + timedelta(seconds=1))
        self.assertEqual(later["republished"], 1)
        entry = self.unpublished(job).get()
        self.assertGreaterEqual(entry.available_at, due)

    def test_unpublished_outbox_prevents_duplicate_publication(self):
        interview, item, answer, job = self.make_transcription_job()
        pending_entry = outbox.enqueue(job)
        now = timezone.now()
        self.age(job, now=now)

        result = worker.recover_expired_jobs(now=now)

        self.assertEqual(result["republished"], 0)
        self.assertEqual(self.unpublished(job).count(), 1)
        pending_entry.refresh_from_db()
        self.assertIsNone(pending_entry.published_at)

    def test_stale_generation_is_not_republished(self):
        interview, item, answer, job = self.make_transcription_job()
        self.mark_published(job)
        now = timezone.now()
        self.age(job, now=now)
        Interview.objects.filter(pk=interview.pk).update(
            generation=interview.generation + 1
        )

        result = worker.recover_expired_jobs(now=now)

        self.assertEqual(result["republished"], 0)
        self.assertEqual(self.unpublished(job).count(), 0)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.PENDING)

    def test_cancelled_job_is_not_republished(self):
        interview, item, answer, job = self.make_transcription_job()
        self.mark_published(job)
        now = timezone.now()
        self.age(job, now=now)
        Job.objects.filter(pk=job.pk).update(state=JobState.CANCELLED)

        result = worker.recover_expired_jobs(now=now)

        self.assertEqual(result["republished"], 0)
        self.assertEqual(self.unpublished(job).count(), 0)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.CANCELLED)

    def test_answer_in_invalid_state_is_not_republished(self):
        interview, item, answer, job = self.make_transcription_job(
            answer_state=AnswerState.CANCELLED
        )
        self.mark_published(job)
        now = timezone.now()
        self.age(job, now=now)

        result = worker.recover_expired_jobs(now=now)

        self.assertEqual(result["republished"], 0)
        self.assertEqual(self.unpublished(job).count(), 0)

    def test_llm_item_in_invalid_state_is_not_republished(self):
        interview, item, main, job = self.make_llm_job(JobStage.DECISION)
        self.mark_published(job)
        now = timezone.now()
        self.age(job, now=now)
        # Answer всё ещё submitted, но item уже не ожидает decision.
        InterviewItem.objects.filter(pk=item.pk).update(state=ItemState.EVALUATED)

        result = worker.recover_expired_jobs(now=now)

        self.assertEqual(result["republished"], 0)
        self.assertEqual(self.unpublished(job).count(), 0)

    def test_decision_and_evaluation_republished_with_budgets_preserved(self):
        for stage in (JobStage.DECISION, JobStage.EVALUATION):
            with self.subTest(stage=stage):
                interview, item, main, job = self.make_llm_job(stage)
                self.mark_published(job)
                now = timezone.now()
                Job.objects.filter(pk=job.pk).update(
                    physical_attempts=1,
                    oauth_attempts=1,
                    schema_retries=1,
                    updated_at=now - timedelta(seconds=GRACE_SECONDS + 10),
                )

                result = worker.recover_expired_jobs(now=now)

                self.assertEqual(result["republished"], 1)
                job.refresh_from_db()
                self.assertEqual(job.state, JobState.PENDING)
                self.assertEqual(job.error_code, "LLM_REPUBLISHED")
                self.assertEqual(job.republish_count, 1)
                self.assertEqual(job.physical_attempts, 1)
                self.assertEqual(job.oauth_attempts, 1)
                self.assertEqual(job.schema_retries, 1)
                self.assertEqual(self.unpublished(job).count(), 1)
                Interview.objects.filter(pk=interview.pk).update(
                    state=InterviewState.COMPLETED
                )

    def test_republish_limit_stops_stream_then_deadline_fails(self):
        interview, item, answer, job = self.make_transcription_job()
        self.mark_published(job)
        now = timezone.now()
        Job.objects.filter(pk=job.pk).update(
            physical_attempts=1,
            oauth_attempts=2,
            schema_retries=1,
            republish_count=MAX_REPUBLICATIONS,
            queue_deadline=now + timedelta(seconds=10),
            updated_at=now - timedelta(seconds=GRACE_SECONDS + 10),
        )

        throttled = worker.recover_expired_jobs(now=now)

        self.assertEqual(throttled["republished"], 0)
        self.assertEqual(self.unpublished(job).count(), 0)
        job.refresh_from_db()
        self.assertEqual(job.republish_count, MAX_REPUBLICATIONS)
        self.assertEqual(job.state, JobState.PENDING)

        after_deadline = worker.recover_expired_jobs(
            now=now + timedelta(seconds=11)
        )
        self.assertEqual(after_deadline["failed"], 1)
        job.refresh_from_db()
        answer.refresh_from_db()
        item.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error_code, "STT_DEADLINE_EXCEEDED")
        self.assertEqual(job.physical_attempts, 1)
        self.assertEqual(job.oauth_attempts, 2)
        self.assertEqual(job.schema_retries, 1)
        self.assertEqual(answer.state, AnswerState.FAILED)
        self.assertEqual(answer.error["error"]["code"], "SERVICE_UNAVAILABLE")
        self.assertEqual(answer.error_job_id, job.pk)
        self.assertEqual(item.state, ItemState.FAILED)

    def test_llm_pending_deadline_fails_with_llm_code(self):
        for stage in (JobStage.DECISION, JobStage.EVALUATION):
            with self.subTest(stage=stage):
                interview, item, main, job = self.make_llm_job(stage)
                self.mark_published(job)
                now = timezone.now()
                Job.objects.filter(pk=job.pk).update(
                    physical_attempts=1,
                    oauth_attempts=1,
                    schema_retries=1,
                    queue_deadline=now - timedelta(seconds=1),
                    updated_at=now - timedelta(seconds=GRACE_SECONDS + 10),
                )

                result = worker.recover_expired_jobs(now=now)

                self.assertEqual(result["failed"], 1)
                job.refresh_from_db()
                main.refresh_from_db()
                item.refresh_from_db()
                self.assertEqual(job.state, JobState.FAILED)
                self.assertEqual(job.error_code, "LLM_DEADLINE_EXCEEDED")
                self.assertEqual(job.physical_attempts, 1)
                self.assertEqual(job.oauth_attempts, 1)
                self.assertEqual(job.schema_retries, 1)
                self.assertEqual(main.state, AnswerState.FAILED)
                self.assertEqual(main.error_job_id, job.pk)
                self.assertEqual(item.state, ItemState.FAILED)
                Interview.objects.filter(pk=interview.pk).update(
                    state=InterviewState.COMPLETED
                )

    def test_republished_message_runs_once_and_late_duplicate_is_ignored(self):
        interview, item, answer, job = self.make_transcription_job()
        self.mark_published(job)
        now = timezone.now()
        self.age(job, now=now)
        self.assertEqual(worker.recover_expired_jobs(now=now)["republished"], 1)

        with patch.object(worker.stt_client, "transcribe", return_value="распознано"):
            first = worker.run_job(job.pk, job.generation)
            late_duplicate = worker.run_job(job.pk, job.generation)

        self.assertEqual(first, "completed")
        self.assertEqual(late_duplicate, "not_claimed")
        job.refresh_from_db()
        answer.refresh_from_db()
        self.assertEqual(job.state, JobState.COMPLETED)
        self.assertEqual(job.physical_attempts, 1)
        self.assertEqual(answer.transcript, "распознано")
        self.assertEqual(answer.state, AnswerState.TRANSCRIPT_READY)


