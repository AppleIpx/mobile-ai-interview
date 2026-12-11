"""P4: outbox, worker claim/lease/fencing, retry, recovery и очистка аудио.

Внешний STT замокан: тесты доказывают доменную и файловую логику, а не live
распознавание. Реальные PostgreSQL/Redis-сценарии выполняются в общем наборе.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import os
from pathlib import Path
import tempfile
import uuid
from unittest.mock import patch

from django.db import connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.common.errors import APIError
from apps.interviews.audio import cleanup as audio_cleanup
from apps.interviews.audio import client as stt_client
from apps.interviews.audio.errors import AUDIO_UNAVAILABLE
from apps.interviews.models import (
    Answer,
    AnswerKind,
    AnswerState,
    AudioCleanup,
    Interview,
    InterviewItem,
    ItemState,
    Job,
    JobOutbox,
    JobStage,
    JobState,
)
from apps.interviews import outbox, worker
from apps.interviews.services import delete_user_audio, retry_answer
from tests.support import (
    PASSWORD,
    accept_consent,
    create_interview,
    login_user,
    make_catalog,
    new_key,
    register_user,
)


def generated_name() -> str:
    return uuid.uuid4().hex + ".audio"


class FixtureMixin:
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
            JOB_HEARTBEAT_SECONDS=3600,
            JOB_MAX_PHYSICAL_ATTEMPTS=3,
            AUDIO_STAGING_WINDOW_SECONDS=3600,
        )
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.catalog = make_catalog()
        self.user = User.objects.create_user(
            email=f"p4-{uuid.uuid4().hex[:10]}@example.com", password=PASSWORD
        )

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

    def make_audio_answer(self, interview, item, *, kind=AnswerKind.MAIN, write_file=True):
        name = generated_name()
        path = self.root / name
        if write_file:
            path.write_bytes(b"RIFF-fake-audio")
            os.chmod(path, 0o600)
        answer = Answer.objects.create(
            item=item,
            kind=kind,
            input_type="audio",
            state=AnswerState.TRANSCRIBING,
            audio_path=name,
        )
        item.state = (
            ItemState.MAIN_PROCESSING
            if kind == AnswerKind.MAIN
            else ItemState.CLARIFICATION_PROCESSING
        )
        item.save(update_fields=["state", "updated_at"])
        job = Job.objects.create(
            answer=answer,
            stage=JobStage.TRANSCRIPTION,
            attempt=1,
            state=JobState.PENDING,
            generation=interview.generation,
        )
        return answer, job, path


class WorkerUnitTests(FixtureMixin, TestCase):
    def test_claim_and_heartbeat_extend_then_reject_after_expiry(self):
        interview, item = self.make_interview()
        _answer, job, _path = self.make_audio_answer(interview, item)
        now = timezone.now()
        claim = worker.claim_job(job.pk, job.generation, now=now)
        self.assertIsNotNone(claim)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.PROCESSING)
        self.assertEqual(job.claim_token, claim.token)

        self.assertTrue(
            worker.heartbeat(
                job.pk, claim.token, claim.generation, now=now + timedelta(seconds=10)
            )
        )
        job.refresh_from_db()
        self.assertGreater(job.claim_expires_at, now + timedelta(seconds=300))

        Job.objects.filter(pk=job.pk).update(
            claim_expires_at=now - timedelta(seconds=1)
        )
        self.assertFalse(
            worker.heartbeat(
                job.pk, claim.token, claim.generation, now=now + timedelta(seconds=20)
            )
        )

    def test_heartbeat_does_not_extend_past_deadline(self):
        interview, item = self.make_interview()
        _answer, job, _path = self.make_audio_answer(interview, item)
        now = timezone.now()
        claim = worker.claim_job(job.pk, job.generation, now=now)
        Job.objects.filter(pk=job.pk).update(
            deadline=now + timedelta(seconds=40)
        )
        self.assertTrue(
            worker.heartbeat(
                job.pk, claim.token, claim.generation, now=now + timedelta(seconds=10)
            )
        )
        job.refresh_from_db()
        self.assertEqual(job.claim_expires_at, now + timedelta(seconds=40))

    def test_stale_commit_after_lease_loss_and_generation_change(self):
        interview, item = self.make_interview()
        _answer, job, _path = self.make_audio_answer(interview, item)
        now = timezone.now()
        claim = worker.claim_job(job.pk, job.generation, now=now)
        Job.objects.filter(pk=job.pk).update(
            claim_expires_at=now - timedelta(seconds=1)
        )
        self.assertEqual(worker._commit_success(claim, "text", now=now), "stale")
        self.assertIsNone(Answer.objects.get(item=item).transcript)

        Job.objects.filter(pk=job.pk).update(
            claim_expires_at=now + timedelta(seconds=300)
        )
        Interview.objects.filter(pk=interview.pk).update(generation=interview.generation + 1)
        self.assertEqual(worker._commit_success(claim, "text", now=now), "stale")

    def test_run_transcription_success_writes_domain_and_cleanup(self):
        interview, item = self.make_interview()
        answer, job, _path = self.make_audio_answer(interview, item)
        with patch.object(worker.stt_client, "transcribe", return_value="распознано"):
            self.assertEqual(worker.run_transcription(job.pk, job.generation), "completed")
        answer.refresh_from_db()
        item.refresh_from_db()
        job.refresh_from_db()
        self.assertEqual(answer.state, AnswerState.TRANSCRIPT_READY)
        self.assertEqual(answer.transcript, "распознано")
        self.assertEqual(item.state, ItemState.AWAITING_MAIN)
        self.assertEqual(job.state, JobState.COMPLETED)
        self.assertEqual(job.physical_attempts, 1)
        self.assertTrue(AudioCleanup.objects.filter(audio_name=answer.audio_path).exists())

    def test_retryable_failure_schedules_outbox_and_keeps_budget(self):
        interview, item = self.make_interview()
        answer, job, _path = self.make_audio_answer(interview, item)
        error = stt_client.STTError("STT_UNAVAILABLE", retryable=True, retry_after=7)
        with patch.object(worker.stt_client, "transcribe", side_effect=error):
            self.assertEqual(worker.run_transcription(job.pk, job.generation), "retry")
        job.refresh_from_db()
        answer.refresh_from_db()
        self.assertEqual(job.state, JobState.PENDING)
        self.assertEqual(job.physical_attempts, 1)
        self.assertIsNotNone(job.next_attempt_at)
        self.assertEqual(answer.state, AnswerState.TRANSCRIBING)
        self.assertGreaterEqual(JobOutbox.objects.filter(job=job).count(), 1)

    def test_exhausted_budget_fails_with_error_job(self):
        interview, item = self.make_interview()
        answer, job, _path = self.make_audio_answer(interview, item)
        Job.objects.filter(pk=job.pk).update(physical_attempts=3)
        self.assertEqual(worker.run_transcription(job.pk, job.generation), "failed")
        job.refresh_from_db()
        answer.refresh_from_db()
        item.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error_code, "STT_RETRY_EXHAUSTED")
        self.assertEqual(answer.state, AnswerState.FAILED)
        self.assertEqual(answer.error["error"]["code"], "SERVICE_UNAVAILABLE")
        self.assertEqual(answer.error_job_id, job.pk)
        self.assertEqual(item.state, ItemState.FAILED)

    def test_non_retryable_malformed_fails_without_retry(self):
        interview, item = self.make_interview()
        answer, job, _path = self.make_audio_answer(interview, item)
        error = stt_client.STTError("INVALID_AUDIO", retryable=False)
        with patch.object(worker.stt_client, "transcribe", side_effect=error):
            self.assertEqual(worker.run_transcription(job.pk, job.generation), "failed")
        answer.refresh_from_db()
        job.refresh_from_db()
        self.assertEqual(answer.error["error"]["code"], "INVALID_INPUT")
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.physical_attempts, 1)

    def test_fake_token_is_safe_non_retryable(self):
        interview, item = self.make_interview()
        answer, job, _path = self.make_audio_answer(interview, item)
        error = stt_client.STTError("STT_UNAUTHORIZED", retryable=False)
        with patch.object(worker.stt_client, "transcribe", side_effect=error):
            self.assertEqual(worker.run_transcription(job.pk, job.generation), "failed")
        answer.refresh_from_db()
        self.assertEqual(answer.error["error"]["code"], "UNAUTHENTICATED")
        self.assertNotIn("secret", str(answer.error))

    def test_missing_audio_fails_audio_unavailable(self):
        interview, item = self.make_interview()
        answer, job, path = self.make_audio_answer(interview, item, write_file=False)
        self.assertEqual(worker.run_transcription(job.pk, job.generation), "failed")
        answer.refresh_from_db()
        self.assertEqual(answer.error["error"]["code"], AUDIO_UNAVAILABLE)
        job.refresh_from_db()
        self.assertEqual(job.physical_attempts, 0)

    def test_recovery_requeues_without_resetting_budget(self):
        interview, item = self.make_interview()
        _answer, job, _path = self.make_audio_answer(interview, item)
        now = timezone.now()
        claim = worker.claim_job(job.pk, job.generation, now=now)
        worker.reserve_physical_attempt(job.pk, claim.token, claim.generation, now=now)
        Job.objects.filter(pk=job.pk).update(
            claim_expires_at=now - timedelta(seconds=1)
        )
        result = worker.recover_expired_jobs(now=now)
        self.assertEqual(result["recovered"], 1)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.PENDING)
        self.assertEqual(job.physical_attempts, 1)
        self.assertTrue(JobOutbox.objects.filter(job=job).exists())

    def test_recovery_after_deadline_fails(self):
        interview, item = self.make_interview()
        _answer, job, _path = self.make_audio_answer(interview, item)
        now = timezone.now()
        worker.claim_job(job.pk, job.generation, now=now)
        Job.objects.filter(pk=job.pk).update(
            claim_expires_at=now - timedelta(seconds=1),
            deadline=now - timedelta(seconds=1),
        )
        result = worker.recover_expired_jobs(now=now)
        self.assertEqual(result["failed"], 1)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error_code, "STT_DEADLINE_EXCEEDED")

    def test_retry_restores_stage_and_new_budget(self):
        interview, item = self.make_interview()
        answer, job, _path = self.make_audio_answer(interview, item)
        item.state = ItemState.FAILED
        item.save(update_fields=["state", "updated_at"])
        answer.state = AnswerState.FAILED
        answer.error = {"error": {"code": "SERVICE_UNAVAILABLE"}}
        answer.error_job = job
        answer.save(update_fields=["state", "error", "error_job", "updated_at"])
        job.state = JobState.FAILED
        job.save(update_fields=["state", "updated_at"])

        retried, retried_item, _interview = retry_answer(self.user, answer.pk)
        new_job = Job.objects.get(answer=answer, attempt=2)
        self.assertEqual(new_job.state, JobState.PENDING)
        self.assertEqual(new_job.physical_attempts, 0)
        self.assertEqual(new_job.generation, interview.generation)
        self.assertTrue(JobOutbox.objects.filter(job=new_job).exists())
        self.assertEqual(retried.state, AnswerState.TRANSCRIBING)
        self.assertEqual(retried_item.state, ItemState.MAIN_PROCESSING)

    def test_retry_after_audio_cleanup_is_audio_unavailable(self):
        interview, item = self.make_interview()
        answer, job, path = self.make_audio_answer(interview, item)
        item.state = ItemState.FAILED
        item.save(update_fields=["state", "updated_at"])
        answer.state = AnswerState.FAILED
        answer.error_job = job
        answer.save(update_fields=["state", "error_job", "updated_at"])
        job.state = JobState.FAILED
        job.save(update_fields=["state", "updated_at"])
        path.unlink()
        with self.assertRaises(APIError) as raised:
            retry_answer(self.user, answer.pk)
        self.assertEqual(raised.exception.error_code, AUDIO_UNAVAILABLE)


class WorkerConcurrencyTests(FixtureMixin, TransactionTestCase):
    reset_sequences = True

    def _claim(self, job_id, generation):
        try:
            return worker.claim_job(job_id, generation)
        finally:
            connections.close_all()

    def test_two_workers_claim_only_one(self):
        interview, item = self.make_interview()
        _answer, job, _path = self.make_audio_answer(interview, item)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(
                    lambda _: self._claim(job.pk, job.generation),
                    range(2),
                )
            )
        self.assertEqual(sum(result is not None for result in results), 1)


class OutboxTests(FixtureMixin, TestCase):
    def test_dispatch_publishes_once_and_skips_stale(self):
        interview, item = self.make_interview()
        _answer, job, _path = self.make_audio_answer(interview, item)
        entry = outbox.enqueue(job)
        calls = []

        def publish(job_id, generation, stage):
            calls.append((job_id, generation, stage))

        now = timezone.now()
        result = outbox.dispatch_once(now=now, publish=publish)
        self.assertEqual(result["published"], 1)
        self.assertEqual(calls, [(job.pk, job.generation, JobStage.TRANSCRIPTION)])
        entry.refresh_from_db()
        self.assertIsNotNone(entry.published_at)

        self.assertEqual(outbox.dispatch_once(now=now, publish=publish)["published"], 0)

        Job.objects.filter(pk=job.pk).update(state=JobState.CANCELLED)
        stale = outbox.enqueue(job)
        result = outbox.dispatch_once(now=timezone.now(), publish=publish)
        self.assertEqual(result["skipped"], 1)
        stale.refresh_from_db()
        self.assertIsNotNone(stale.published_at)
        self.assertEqual(len(calls), 1)

    def test_broker_failure_keeps_entry_unpublished(self):
        interview, item = self.make_interview()
        _answer, job, _path = self.make_audio_answer(interview, item)
        entry = outbox.enqueue(job)

        def broken(*args):
            raise RuntimeError("redis down")

        result = outbox.dispatch_once(now=timezone.now(), publish=broken)
        self.assertEqual(result["failed"], 1)
        entry.refresh_from_db()
        self.assertIsNone(entry.published_at)


class CleanupTests(FixtureMixin, TestCase):
    def test_cleanup_deletes_file_and_keeps_transcript(self):
        interview, item = self.make_interview()
        answer, _job, path = self.make_audio_answer(interview, item)
        answer.state = AnswerState.TRANSCRIPT_READY
        answer.transcript = "сохранённый текст"
        answer.save(update_fields=["state", "transcript", "updated_at"])
        marker = AudioCleanup.objects.create(audio_name=answer.audio_path)

        result = audio_cleanup.process_audio_cleanups()
        self.assertEqual(result["completed"], 1)
        self.assertFalse(path.exists())
        marker.refresh_from_db()
        self.assertIsNotNone(marker.completed_at)
        answer.refresh_from_db()
        self.assertEqual(answer.transcript, "сохранённый текст")

    def test_missing_file_is_idempotent_success(self):
        marker = AudioCleanup.objects.create(audio_name=generated_name())
        result = audio_cleanup.process_audio_cleanups()
        self.assertEqual(result["completed"], 1)
        marker.refresh_from_db()
        self.assertIsNotNone(marker.completed_at)

    def test_filesystem_error_keeps_marker_for_retry(self):
        marker = AudioCleanup.objects.create(audio_name=generated_name())
        (self.root / marker.audio_name).write_bytes(b"x")
        with patch.object(audio_cleanup.storage, "delete_audio", side_effect=OSError("denied")):
            result = audio_cleanup.process_audio_cleanups()
        self.assertEqual(result["errors"], 1)
        marker.refresh_from_db()
        self.assertIsNone(marker.completed_at)
        self.assertEqual(marker.attempts, 1)

        result = audio_cleanup.process_audio_cleanups()
        self.assertEqual(result["completed"], 1)
        marker.refresh_from_db()
        self.assertIsNotNone(marker.completed_at)

    def test_orphan_cleanup_respects_window_and_references(self):
        now = timezone.now()
        old = self.root / generated_name()
        recent = self.root / generated_name()
        referenced = self.root / generated_name()
        for path in (old, recent, referenced):
            path.write_bytes(b"x")
        old_ts = (now - timedelta(hours=2)).timestamp()
        os.utime(old, (old_ts, old_ts))
        interview, item = self.make_interview()
        Answer.objects.create(
            item=item,
            kind=AnswerKind.MAIN,
            input_type="audio",
            state=AnswerState.TRANSCRIPT_READY,
            audio_path=referenced.name,
        )
        removed = audio_cleanup.cleanup_orphaned_staging_files(now=now)
        self.assertEqual(removed, 1)
        self.assertFalse(old.exists())
        self.assertTrue(recent.exists())
        self.assertTrue(referenced.exists())


class AudioDeleteEndpointTests(FixtureMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        email, _ = register_user(self.client)
        tokens = login_user(self.client, email)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        accept_consent(self.client)
        interview = create_interview(self.client, self.catalog).json()
        self.interview_id = interview["id"]
        self.item_id = interview["items"][0]["id"]

    def _set_audio_state(self):
        from apps.interviews.models import Interview as InterviewModel
        from apps.interviews.models import InterviewItem as ItemModel

        interview = InterviewModel.objects.get(pk=self.interview_id)
        item = ItemModel.objects.get(pk=self.item_id)
        name = generated_name()
        (self.root / name).write_bytes(b"x")
        answer = Answer.objects.create(
            item=item,
            kind=AnswerKind.MAIN,
            input_type="audio",
            state=AnswerState.TRANSCRIBING,
            audio_path=name,
        )
        item.state = ItemState.MAIN_PROCESSING
        item.save(update_fields=["state", "updated_at"])
        job = Job.objects.create(
            answer=answer,
            stage=JobStage.TRANSCRIPTION,
            attempt=1,
            state=JobState.PENDING,
            generation=interview.generation,
        )
        return answer, job

    def test_delete_audio_revokes_jobs_and_keeps_ready_transcript(self):
        answer, job = self._set_audio_state()
        response = self.client.delete("/api/v1/me/audio", HTTP_IDEMPOTENCY_KEY=new_key())
        self.assertEqual(response.status_code, 202, response.content)
        self.assertEqual(response.json()["state"], "pending")

        answer.refresh_from_db()
        job.refresh_from_db()
        self.assertEqual(answer.state, AnswerState.FAILED)
        self.assertEqual(answer.error["error"]["code"], AUDIO_UNAVAILABLE)
        self.assertEqual(answer.error_job_id, job.pk)
        self.assertEqual(job.state, JobState.FAILED)
        self.assertTrue(
            AudioCleanup.objects.filter(audio_name=answer.audio_path).exists()
        )
        self.assertEqual(Answer.objects.get(pk=answer.pk).transcript, None)


class AccountDeletionAudioTests(FixtureMixin, TestCase):
    def test_account_deletion_keeps_durable_marker_and_removes_file(self):
        from apps.common.cleanup import process_account_deletions

        client = APIClient()
        email, _ = register_user(client)
        tokens = login_user(client, email)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        accept_consent(client)
        interview = create_interview(client, self.catalog).json()
        item = InterviewItem.objects.get(pk=interview["items"][0]["id"])
        name = generated_name()
        path = self.root / name
        path.write_bytes(b"x")
        Answer.objects.create(
            item=item,
            kind=AnswerKind.MAIN,
            input_type="audio",
            state=AnswerState.TRANSCRIBING,
            audio_path=name,
        )
        client.delete("/api/v1/me", HTTP_IDEMPOTENCY_KEY=new_key())
        succeeded, failed = process_account_deletions()
        self.assertEqual((succeeded, failed), (1, 0))
        self.assertFalse(User.objects.filter(email=email).exists())
        self.assertTrue(AudioCleanup.objects.filter(audio_name=name).exists())
        audio_cleanup.process_audio_cleanups()
        self.assertFalse(path.exists())
