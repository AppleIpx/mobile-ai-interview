"""P4-P5 FIX 2: queue/processing deadlines, recovery independence, starvation.

The tests exercise the durable deadline split:

* ``queue_deadline`` bounds the wait for the first claim and is fixed at
  creation from the originally scheduled start;
* ``deadline`` is the processing budget fixed at the first successful claim.

Recovery passes are independent: expired deadlines always terminate, expired
leases are requeued, and only eligible pending jobs are re-published. Physical
attempts, OAuth attempts, schema retries and Retry-After stay untouched.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import threading
import time
from unittest.mock import patch

from django.conf import settings
from django.db import connections, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.accounts.services import deactivate_account
from apps.interviews import outbox, worker
from apps.interviews.worker import claims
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
from apps.interviews.services import cancel_pending_work_for_user, lock_user
from tests.test_p4_p5_fix import (
    GRACE_SECONDS,
    MAX_REPUBLICATIONS,
    FixFixture,
)

TRANSCRIPTION = JobStage.TRANSCRIPTION
LLM_STAGES = (JobStage.DECISION, JobStage.EVALUATION)


class DeadlineSemanticsTests(FixFixture, TestCase):
    def test_queue_deadline_is_set_at_creation_and_processing_on_claim(self):
        _interview, _item, _answer, job = self.make_transcription_job()

        self.assertIsNotNone(job.queue_deadline)
        self.assertIsNone(job.deadline)
        queue_deadline = job.queue_deadline

        now = timezone.now()
        claim = worker.claim_job(job.pk, job.generation, now=now)
        self.assertIsNotNone(claim)
        job.refresh_from_db()
        self.assertEqual(job.queue_deadline, queue_deadline)
        self.assertEqual(
            job.deadline,
            now + timedelta(seconds=settings.JOB_DEADLINE_SECONDS),
        )

    def test_republish_keeps_queue_deadline_and_does_not_start_processing(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        self.mark_published(job)
        now = timezone.now()
        self.age(job, now=now)
        queue_deadline = job.queue_deadline

        result = worker.recover_expired_jobs(now=now)

        self.assertEqual(result["republished"], 1)
        job.refresh_from_db()
        self.assertEqual(job.queue_deadline, queue_deadline)
        self.assertIsNone(job.deadline)

    def test_expired_queue_deadline_fails_all_stages_and_keeps_budgets(self):
        now = timezone.now()
        for stage in (TRANSCRIPTION, *LLM_STAGES):
            with self.subTest(stage=stage):
                if stage == TRANSCRIPTION:
                    interview, item, answer, job = self.make_transcription_job()
                else:
                    interview, item, answer, job = self.make_llm_job(stage)
                Job.objects.filter(pk=job.pk).update(
                    queue_deadline=now - timedelta(seconds=1),
                    deadline=None,
                    physical_attempts=1,
                    oauth_attempts=1,
                    schema_retries=1,
                )

                result = worker.recover_expired_jobs(now=now)

                self.assertEqual(result["failed"], 1)
                job.refresh_from_db()
                answer.refresh_from_db()
                item.refresh_from_db()
                self.assertEqual(job.state, JobState.FAILED)
                expected_code = (
                    "STT_DEADLINE_EXCEEDED"
                    if stage == TRANSCRIPTION
                    else "LLM_DEADLINE_EXCEEDED"
                )
                self.assertEqual(job.error_code, expected_code)
                self.assertEqual(job.physical_attempts, 1)
                self.assertEqual(job.oauth_attempts, 1)
                self.assertEqual(job.schema_retries, 1)
                self.assertEqual(answer.state, AnswerState.FAILED)
                self.assertEqual(answer.error_job_id, job.pk)
                self.assertEqual(item.state, ItemState.FAILED)
                Interview.objects.filter(pk=interview.pk).update(
                    state=InterviewState.COMPLETED
                )

    def test_expired_processing_deadline_fails_with_live_lease(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        now = timezone.now()
        claim = worker.claim_job(job.pk, job.generation, now=now)
        self.assertIsNotNone(claim)
        Job.objects.filter(pk=job.pk).update(
            deadline=now - timedelta(seconds=1),
            claim_expires_at=now + timedelta(seconds=300),
        )

        result = worker.recover_expired_jobs(now=now)

        self.assertEqual(result["failed"], 1)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error_code, "STT_DEADLINE_EXCEEDED")
        self.assertIsNone(job.claim_token)
        self.assertIsNone(job.claim_expires_at)

    def test_claim_rejects_and_fails_expired_queue_job(self):
        _interview, _item, answer, job = self.make_transcription_job()
        now = timezone.now()
        Job.objects.filter(pk=job.pk).update(
            queue_deadline=now - timedelta(seconds=1)
        )

        claim = worker.claim_job(job.pk, job.generation, now=now)

        self.assertIsNone(claim)
        job.refresh_from_db()
        answer.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error_code, "STT_DEADLINE_EXCEEDED")
        self.assertIsNone(job.claim_token)
        self.assertIsNone(job.claim_expires_at)
        self.assertEqual(job.physical_attempts, 0)
        self.assertEqual(answer.state, AnswerState.FAILED)

    def test_claim_rejects_and_fails_expired_processing_job(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        now = timezone.now()
        claim = worker.claim_job(job.pk, job.generation, now=now)
        self.assertIsNotNone(claim)
        # Simulate a requeued job whose original processing deadline passed.
        Job.objects.filter(pk=job.pk).update(
            state=JobState.PENDING,
            deadline=now - timedelta(seconds=1),
            claim_token=None,
            claim_expires_at=None,
        )

        self.assertIsNone(worker.claim_job(job.pk, job.generation, now=now))

        job.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error_code, "STT_DEADLINE_EXCEEDED")

    def test_claim_after_republish_limit_but_before_queue_deadline(self):
        now = timezone.now()
        for stage in (TRANSCRIPTION, *LLM_STAGES):
            with self.subTest(stage=stage):
                if stage == TRANSCRIPTION:
                    interview, _item, _answer, job = self.make_transcription_job()
                else:
                    interview, _item, _answer, job = self.make_llm_job(stage)
                Job.objects.filter(pk=job.pk).update(
                    republish_count=MAX_REPUBLICATIONS,
                    queue_deadline=now + timedelta(seconds=60),
                )

                claim = worker.claim_job(job.pk, job.generation, now=now)

                self.assertIsNotNone(claim)
                job.refresh_from_db()
                self.assertEqual(job.state, JobState.PROCESSING)
                self.assertEqual(job.republish_count, MAX_REPUBLICATIONS)
                Interview.objects.filter(pk=interview.pk).update(
                    state=InterviewState.COMPLETED
                )


class RecoveryIndependenceTests(FixFixture, TestCase):
    def test_deadline_fails_with_unpublished_outbox(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        now = timezone.now()
        entry = outbox.enqueue(job)
        Job.objects.filter(pk=job.pk).update(
            queue_deadline=now - timedelta(seconds=1)
        )

        result = worker.recover_expired_jobs(now=now)

        self.assertEqual(result["failed"], 1)
        job.refresh_from_db()
        entry.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertIsNone(entry.published_at)

    def test_deadline_fails_when_broker_is_unavailable(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        now = timezone.now()
        outbox.enqueue(job, available_at=now)
        Job.objects.filter(pk=job.pk).update(
            queue_deadline=now - timedelta(seconds=1)
        )

        def unavailable(*_args, **_kwargs):
            raise RuntimeError("redis unavailable")

        dispatched = outbox.dispatch_once(now=now, publish=unavailable)
        self.assertEqual(dispatched["failed"], 1)

        result = worker.recover_expired_jobs(now=now)

        self.assertEqual(result["failed"], 1)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(self.unpublished(job).count(), 1)

    def test_deadline_fails_after_republish_limit(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        now = timezone.now()
        self.mark_published(job)
        Job.objects.filter(pk=job.pk).update(
            republish_count=MAX_REPUBLICATIONS,
            queue_deadline=now - timedelta(seconds=1),
        )

        result = worker.recover_expired_jobs(now=now)

        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["republished"], 0)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)

    def test_deadline_fails_without_waiting_for_grace(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        now = timezone.now()
        # Only the deadline changes: updated_at stays inside the grace window.
        Job.objects.filter(pk=job.pk).update(
            queue_deadline=now - timedelta(seconds=1)
        )

        result = worker.recover_expired_jobs(now=now)

        self.assertEqual(result["failed"], 1)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)

    def test_late_and_duplicate_messages_do_not_revive_failed_job(self):
        _interview, _item, answer, job = self.make_transcription_job()
        now = timezone.now()
        outbox.enqueue(job)
        Job.objects.filter(pk=job.pk).update(
            queue_deadline=now - timedelta(seconds=1)
        )
        worker.recover_expired_jobs(now=now)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)

        calls = []
        outbox.dispatch_once(
            now=now, publish=lambda *args: calls.append(args)
        )
        self.assertEqual(calls, [])
        with self.subTest("late duplicate"):
            self.assertEqual(
                worker.run_job(job.pk, job.generation), "not_claimed"
            )
        job.refresh_from_db()
        answer.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.physical_attempts, 0)
        self.assertEqual(answer.state, AnswerState.FAILED)
        self.assertIsNone(answer.transcript)


class LongQueueTests(FixFixture, TestCase):
    def test_late_message_after_long_wait_runs_once(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        now = timezone.now()
        # The job has been waiting a long time but is still inside its queue
        # deadline; a late message must be accepted.
        Job.objects.filter(pk=job.pk).update(
            queue_deadline=now + timedelta(seconds=60),
            republish_count=MAX_REPUBLICATIONS,
        )

        with patch.object(worker.stt_client, "transcribe", return_value="text"):
            result = worker.run_job(job.pk, job.generation)
            duplicate = worker.run_job(job.pk, job.generation)
        job.refresh_from_db()
        self.assertEqual(result, "completed")
        self.assertEqual(duplicate, "not_claimed")
        self.assertEqual(job.physical_attempts, 1)

    def test_retry_after_and_processing_deadline_survive_recovery(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        now = timezone.now()
        claim = worker.claim_job(job.pk, job.generation, now=now)
        self.assertIsNotNone(claim)
        worker.reserve_physical_attempt(
            job.pk, claim.token, claim.generation, now=now
        )
        self.assertEqual(
            worker._schedule_retry(claim, 1, 25, now=now), "retry"
        )
        job.refresh_from_db()
        deadline = job.deadline
        due = job.next_attempt_at
        self.assertGreaterEqual(due, now + timedelta(seconds=25))
        JobOutbox.objects.filter(job=job, published_at__isnull=True).update(
            published_at=now
        )
        Job.objects.filter(pk=job.pk).update(
            updated_at=now - timedelta(seconds=GRACE_SECONDS + 10)
        )

        before = worker.recover_expired_jobs(now=now + timedelta(seconds=5))
        self.assertEqual(before["republished"], 0)

        after = worker.recover_expired_jobs(
            now=due + timedelta(seconds=1)
        )
        self.assertEqual(after["republished"], 1)
        job.refresh_from_db()
        self.assertEqual(job.deadline, deadline)
        self.assertEqual(job.next_attempt_at, due)
        self.assertEqual(job.physical_attempts, 1)
        entry = self.unpublished(job).get()
        self.assertGreaterEqual(entry.available_at, due)


class StarvationTests(FixFixture, TestCase):
    def _bulk_exhausted_jobs(self, interview, count, *, now):
        for ordinal in range(1, count + 1):
            item = InterviewItem.objects.create(
                interview=interview,
                ordinal=ordinal,
                topic=self.catalog.topic,
                snapshot={"text": "Вопрос?"},
                state=ItemState.MAIN_PROCESSING,
            )
            answer = Answer.objects.create(
                item=item,
                kind=AnswerKind.MAIN,
                input_type="audio",
                state=AnswerState.TRANSCRIBING,
            )
            job = Job.objects.create(
                answer=answer,
                stage=JobStage.TRANSCRIPTION,
                attempt=1,
                state=JobState.PENDING,
                generation=interview.generation,
            )
            self.mark_published(job)
            Job.objects.filter(pk=job.pk).update(
                republish_count=MAX_REPUBLICATIONS,
                queue_deadline=now + timedelta(seconds=3600),
                updated_at=now - timedelta(seconds=GRACE_SECONDS + 10),
            )
            yield job

    def test_new_candidate_is_republished_despite_many_exhausted_jobs(self):
        now = timezone.now()
        bulk = Interview.objects.create(
            owner=self.user,
            specialization=self.catalog.specialization,
            level="junior",
            mode="training",
            question_count=101,
            state=InterviewState.COMPLETED,
        )
        jobs = list(self._bulk_exhausted_jobs(bulk, 100, now=now))
        # One of the old jobs is also past its queue deadline; the deadline
        # pass must still process it although the republish batch is full.
        Job.objects.filter(pk=jobs[0].pk).update(
            queue_deadline=now - timedelta(seconds=1)
        )

        _interview, _item, _answer, candidate = self.make_transcription_job()
        self.mark_published(candidate)
        Job.objects.filter(pk=candidate.pk).update(
            updated_at=now - timedelta(seconds=GRACE_SECONDS + 10)
        )

        result = worker.recover_expired_jobs(now=now, limit=100)

        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["republished"], 1)
        candidate.refresh_from_db()
        self.assertEqual(candidate.republish_count, 1)
        self.assertEqual(self.unpublished(candidate).count(), 1)
        jobs[0].refresh_from_db()
        self.assertEqual(jobs[0].state, JobState.FAILED)
        for job in jobs[1:]:
            job.refresh_from_db()
            self.assertEqual(job.state, JobState.PENDING)
            self.assertEqual(job.republish_count, MAX_REPUBLICATIONS)


class ConcurrentRecoveryTests(FixFixture, TransactionTestCase):
    reset_sequences = True

    def test_two_overlapping_recoveries_create_one_publication(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        budgets = (
            job.physical_attempts,
            job.oauth_attempts,
            job.schema_retries,
        )
        self.mark_published(job)
        now = timezone.now()
        self.age(job, now=now)

        barrier = threading.Barrier(2, timeout=15)
        original_lock = claims._lock_chain

        def wrapped_lock(job_id):
            # Both recoveries must finish candidate selection and reach the
            # lock step before either one can acquire the Job row.
            if job_id == job.pk:
                barrier.wait()
            return original_lock(job_id)

        def run_recovery():
            try:
                return worker.recover_expired_jobs(now=now)
            finally:
                connections.close_all()

        pool = ThreadPoolExecutor(max_workers=2)
        try:
            with patch.object(claims, "_lock_chain", side_effect=wrapped_lock):
                futures = [pool.submit(run_recovery) for _ in range(2)]
                results = [future.result(timeout=30) for future in futures]
        finally:
            barrier.abort()
            pool.shutdown(wait=True)
            connections.close_all()

        self.assertEqual(sum(item["republished"] for item in results), 1)
        self.assertEqual(self.unpublished(job).count(), 1)
        job.refresh_from_db()
        self.assertEqual(job.republish_count, 1)
        self.assertEqual(
            (
                job.physical_attempts,
                job.oauth_attempts,
                job.schema_retries,
            ),
            budgets,
        )

    def test_dispatcher_recovery_and_worker_do_not_double_execute(self):
        interview, _item, _answer, job = self.make_transcription_job()
        self.mark_published(job)
        self.age(job, now=timezone.now())
        selected = threading.Event()
        release_recovery = threading.Event()
        publish_entered = threading.Event()
        allow_publish = threading.Event()
        stt_entered = threading.Event()
        allow_stt = threading.Event()
        delivered = []
        calls = []
        calls_lock = threading.Lock()
        role = threading.local()
        original_lock = claims._lock_chain

        def lock_chain(job_id):
            if job_id == job.pk and getattr(role, "recovery_a", False):
                selected.set()
                if not release_recovery.wait(20):
                    raise TimeoutError("recovery A not released")
            return original_lock(job_id)

        def recover_a():
            role.recovery_a = True
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '15s'")
                return worker._recover_stuck_pending(None, 100)
            finally:
                connections.close_all()

        def publish(*payload):
            delivered.append(payload)
            publish_entered.set()
            if not allow_publish.wait(20):
                raise TimeoutError("publisher not released")

        def transcribe(*args, **kwargs):
            with calls_lock:
                calls.append(args[2])
            stt_entered.set()
            if not allow_stt.wait(20):
                raise TimeoutError("STT not released")
            return "text"

        def run(fn, *args, **kwargs):
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '15s'")
                return fn(*args, **kwargs)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=4) as pool:
            with patch.object(claims, "_lock_chain", side_effect=lock_chain), patch.object(worker.stt_client, "transcribe", side_effect=transcribe):
                recovery = pool.submit(recover_a)
                try:
                    self.assertTrue(selected.wait(10))
                    self.assertEqual(worker._recover_stuck_pending(None, 100)["republished"], 1)
                    entry = self.unpublished(job).get()
                    dispatcher = pool.submit(run, outbox.dispatch_once, publish=publish)
                    self.assertTrue(publish_entered.wait(10))
                    entry.refresh_from_db()
                    self.assertIsNone(entry.published_at)
                    first = pool.submit(run, worker.run_job, *delivered[0][:2])
                    self.assertTrue(stt_entered.wait(10))
                    job.refresh_from_db()
                    token = job.claim_token
                    self.assertEqual(job.state, JobState.PROCESSING)
                    self.assertGreater(job.claim_expires_at, timezone.now())
                    self.assertEqual(job.physical_attempts, 1)
                    release_recovery.set()
                    result = recovery.result(timeout=15)
                    self.assertEqual((result["republished"], result["failed"]), (0, 0))
                    duplicate = pool.submit(run, worker.run_job, *delivered[0][:2])
                    self.assertEqual(duplicate.result(timeout=15), "not_claimed")
                    job.refresh_from_db()
                    self.assertEqual(job.claim_token, token)
                    self.assertEqual(job.physical_attempts, 1)
                    allow_publish.set()
                    self.assertEqual(dispatcher.result(timeout=15)["published"], 1)
                    allow_stt.set()
                    self.assertEqual(first.result(timeout=15), "completed")
                finally:
                    release_recovery.set()
                    allow_publish.set()
                    allow_stt.set()
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.COMPLETED)
        self.assertIsNone(job.claim_token)
        self.assertIsNone(job.claim_expires_at)
        self.assertEqual(job.physical_attempts, 1)
        self.assertEqual((job.oauth_attempts, job.schema_retries, job.republish_count), (0, 0, 1))
        _answer.refresh_from_db()
        self.assertEqual(_answer.transcript, "text")
        self.assertEqual(calls, [job.pk])
        self.assertEqual(JobOutbox.objects.filter(job=job).count(), 2)
        self.assertFalse(self.unpublished(job).exists())
        self.assertEqual(worker.run_job(job.pk, job.generation), "not_claimed")


class CancellationTests(FixFixture, TestCase):
    def test_cancelled_job_is_never_failed_or_revived_by_deadline(self):
        _interview, _item, answer, job = self.make_transcription_job()
        now = timezone.now()
        Job.objects.filter(pk=job.pk).update(
            queue_deadline=now - timedelta(seconds=1)
        )
        with transaction.atomic():
            user = lock_user(self.user.pk)
            cancel_pending_work_for_user(user, now)

        result = worker.recover_expired_jobs(now=now)

        self.assertEqual(result["failed"], 0)
        self.assertEqual(result["republished"], 0)
        job.refresh_from_db()
        answer.refresh_from_db()
        self.assertEqual(job.state, JobState.CANCELLED)
        self.assertEqual(answer.state, AnswerState.CANCELLED)
        self.assertEqual(worker.run_job(job.pk, job.generation), "not_claimed")

    def test_account_deletion_cancels_pending_job_before_deadline(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        now = timezone.now()
        Job.objects.filter(pk=job.pk).update(
            queue_deadline=now - timedelta(seconds=1)
        )
        with transaction.atomic():
            user = lock_user(self.user.pk)
            deactivate_account(user, now)

        result = worker.recover_expired_jobs(now=now)

        self.assertEqual(result["failed"], 0)
        self.assertEqual(result["republished"], 0)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.CANCELLED)
        self.assertEqual(worker.run_job(job.pk, job.generation), "not_claimed")
