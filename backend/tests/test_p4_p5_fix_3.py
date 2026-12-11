"""P4-P5 FIX 3: время перепроверяется после фактического захвата блокировки.

Регрессии держат PostgreSQL row-lock строки Job в отдельном соединении и
пересекают queue/processing deadline или lease, пока операция ждёт блокировку.
Это доказывает, что решение принимается по времени после lock, а не по времени
вызова.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import threading
import uuid

from django.db import connections, transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from apps.interviews import worker
from apps.interviews.models import (
    AnswerState,
    Interview,
    InterviewState,
    Job,
    JobOutbox,
    JobStage,
    JobState,
)
from tests.test_p4_p5_fix import FixFixture

HOLD_SECONDS = 0.9
SHORT_DEADLINE_SECONDS = 0.35
BOUNDED_TIMEOUT = 30


class JobLockHarness:
    """Hold the row until the waiting connection crosses its DB-clock boundary."""

    def __init__(self, job_id, *, hold_seconds=HOLD_SECONDS):
        self.job_id = job_id
        self.locked = threading.Event()
        self.release = threading.Event()
        self.executor = ThreadPoolExecutor(max_workers=1)

    def __enter__(self):
        def holder():
            try:
                with transaction.atomic():
                    with connections["default"].cursor() as cursor:
                        cursor.execute("SET LOCAL lock_timeout = '15s'")
                        cursor.execute("SELECT pg_backend_pid()")
                        self.holder_pid = cursor.fetchone()[0]
                    job = Job.objects.select_for_update().get(pk=self.job_id)
                    with connections["default"].cursor() as cursor:
                        cursor.execute("SELECT clock_timestamp()")
                        current = cursor.fetchone()[0]
                    self.boundary = min(value for value in (job.queue_deadline if job.deadline is None else job.deadline, job.claim_expires_at) if value is not None and value > current)
                    self.locked.set()
                    if not self.release.wait(15):
                        raise TimeoutError("holder was not released")
            finally:
                connections.close_all()
        self.holder_future = self.executor.submit(holder)
        if not self.locked.wait(15):
            self.holder_future.result(timeout=1)
            raise AssertionError("holder did not acquire the Job lock")
        return self

    def run_blocked(self, operation):
        pid_ready = threading.Event()
        pids = []
        def call():
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout = '15s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    pids.append(cursor.fetchone()[0])
                pid_ready.set()
                return operation()
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(call)
            try:
                if not pid_ready.wait(10):
                    raise AssertionError("operation connection did not start")
                for _ in range(100):
                    with connections["default"].cursor() as cursor:
                        cursor.execute("SELECT %s = ANY(pg_blocking_pids(%s)), clock_timestamp()", [self.holder_pid, pids[0]])
                        blocked, current = cursor.fetchone()
                    if blocked:
                        if current >= self.boundary:
                            raise AssertionError("operation began waiting after boundary")
                        break
                    threading.Event().wait(0.01)
                else:
                    raise AssertionError("operation did not wait for holder")
                for _ in range(200):
                    with connections["default"].cursor() as cursor:
                        cursor.execute("SELECT clock_timestamp()")
                        if cursor.fetchone()[0] >= self.boundary:
                            break
                    threading.Event().wait(0.01)
                else:
                    raise AssertionError("boundary was not reached")
            finally:
                self.release.set()
            return future.result(timeout=BOUNDED_TIMEOUT)

    def __exit__(self, *exc_info):
        self.release.set()
        try:
            self.holder_future.result(timeout=15)
        finally:
            self.executor.shutdown(wait=True)
        return False


class ActualTimeAfterLockTests(FixFixture, TransactionTestCase):
    reset_sequences = True

    def _claim(self, job):
        claim = worker.claim_job(job.pk, job.generation)
        self.assertIsNotNone(claim)
        return claim

    def _assert_reserve_after_lease(
        self, job, reserve, counter_field: str
    ) -> None:
        claim = self._claim(job)
        lease = timezone.now() + timedelta(seconds=SHORT_DEADLINE_SECONDS)
        Job.objects.filter(pk=job.pk).update(claim_expires_at=lease)

        with JobLockHarness(job.pk) as harness:
            result = harness.run_blocked(
                lambda: reserve(job.pk, claim.token, claim.generation)
            )

        self.assertIsNone(result)
        job.refresh_from_db()
        self.assertEqual(getattr(job, counter_field), 0)

    # --- claim / heartbeat ------------------------------------------------

    def test_claim_after_lock_wait_past_queue_deadline_fails_terminally(self):
        _interview, _item, answer, job = self.make_transcription_job()
        now = timezone.now()
        Job.objects.filter(pk=job.pk).update(
            queue_deadline=now + timedelta(seconds=SHORT_DEADLINE_SECONDS)
        )

        with JobLockHarness(job.pk) as harness:
            result = harness.run_blocked(
                lambda: worker.claim_job(job.pk, job.generation)
            )

        self.assertIsNone(result)
        job.refresh_from_db()
        answer.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error_code, "STT_DEADLINE_EXCEEDED")
        self.assertIsNone(job.claim_token)
        self.assertIsNone(job.claim_expires_at)
        self.assertEqual(job.physical_attempts, 0)
        self.assertEqual(answer.state, AnswerState.FAILED)

    def test_heartbeat_does_not_extend_lease_expired_while_waiting(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        claim = self._claim(job)
        lease = timezone.now() + timedelta(seconds=SHORT_DEADLINE_SECONDS)
        Job.objects.filter(pk=job.pk).update(claim_expires_at=lease)

        with JobLockHarness(job.pk) as harness:
            result = harness.run_blocked(
                lambda: worker.heartbeat(
                    job.pk, claim.token, claim.generation
                )
            )

        self.assertFalse(result)
        job.refresh_from_db()
        self.assertEqual(job.claim_expires_at, lease)

    # --- budget reservations ---------------------------------------------

    def test_reserve_physical_does_not_spend_budget_after_lease_crossing(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        self._assert_reserve_after_lease(
            job, worker.reserve_physical_attempt, "physical_attempts"
        )

    def test_reserve_generation_does_not_spend_budget_after_lease_crossing(self):
        _interview, _item, _answer, job = self.make_llm_job(JobStage.DECISION)
        self._assert_reserve_after_lease(
            job, worker.reserve_llm_generation_attempt, "physical_attempts"
        )

    def test_reserve_oauth_does_not_spend_budget_after_lease_crossing(self):
        _interview, _item, _answer, job = self.make_llm_job(JobStage.EVALUATION)
        self._assert_reserve_after_lease(
            job, worker.reserve_oauth_attempt, "oauth_attempts"
        )

    def test_reserve_schema_does_not_spend_budget_after_lease_crossing(self):
        _interview, _item, _answer, job = self.make_llm_job(JobStage.EVALUATION)
        self._assert_reserve_after_lease(
            job, worker.reserve_schema_retry, "schema_retries"
        )

    # --- commit / retry --------------------------------------------------

    def test_commit_success_is_stale_after_lease_crossing(self):
        _interview, _item, answer, job = self.make_transcription_job()
        claim = self._claim(job)
        Job.objects.filter(pk=job.pk).update(
            claim_expires_at=timezone.now()
            + timedelta(seconds=SHORT_DEADLINE_SECONDS)
        )

        with JobLockHarness(job.pk) as harness:
            result = harness.run_blocked(
                lambda: worker._commit_success(claim, "распознано")
            )

        self.assertEqual(result, "stale")
        answer.refresh_from_db()
        self.assertIsNone(answer.transcript)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.PROCESSING)

    def test_schedule_retry_fails_terminally_after_processing_deadline(self):
        _interview, _item, answer, job = self.make_transcription_job()
        claim = self._claim(job)
        now = timezone.now()
        Job.objects.filter(pk=job.pk).update(
            deadline=now + timedelta(seconds=SHORT_DEADLINE_SECONDS),
            claim_expires_at=now + timedelta(seconds=300),
        )

        with JobLockHarness(job.pk) as harness:
            result = harness.run_blocked(
                lambda: worker._schedule_retry(claim, 1, 0)
            )

        self.assertEqual(result, "failed")
        job.refresh_from_db()
        answer.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error_code, "STT_DEADLINE_EXCEEDED")
        self.assertIsNone(job.next_attempt_at)
        self.assertEqual(answer.state, AnswerState.FAILED)
        self.assertEqual(JobOutbox.objects.filter(job=job).count(), 0)

    def test_claim_lease_is_capped_by_processing_deadline_and_retry_fails(self):
        with override_settings(JOB_LEASE_SECONDS=600, JOB_DEADLINE_SECONDS=300):
            _interview, _item, answer, job = self.make_transcription_job()
            start = timezone.now()
            claim = worker.claim_job(job.pk, job.generation, now=start)
            self.assertIsNotNone(claim)

            job.refresh_from_db()
            self.assertEqual(job.deadline, start + timedelta(seconds=300))
            # The lease is clamped at the first claim, never left past deadline.
            self.assertEqual(job.claim_expires_at, job.deadline)
            self.assertEqual(claim.deadline, job.deadline)
            self.assertEqual(worker.reserve_physical_attempt(job.pk, claim.token, claim.generation, now=start), 1)

            result = worker._schedule_retry(
                claim, 1, 0, now=claim.deadline
            )

        self.assertEqual(result, "failed")
        job.refresh_from_db()
        answer.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error_code, "STT_DEADLINE_EXCEEDED")
        self.assertIsNone(job.next_attempt_at)
        self.assertIsNone(job.claim_token)
        self.assertIsNone(job.claim_expires_at)
        self.assertEqual(answer.state, AnswerState.FAILED)
        self.assertEqual(JobOutbox.objects.filter(job=job).count(), 0)
        self.assertEqual(job.physical_attempts, 1)

    def test_repeat_claim_preserves_deadline_and_caps_lease(self):
        with override_settings(JOB_LEASE_SECONDS=60, JOB_DEADLINE_SECONDS=90):
            _interview, _item, _answer, job = self.make_transcription_job()
            start = timezone.now()
            first = worker.claim_job(job.pk, job.generation, now=start)
            Job.objects.filter(pk=job.pk).update(state=JobState.PENDING, claim_token=None, claim_expires_at=None)
            second = worker.claim_job(job.pk, job.generation, now=start + timedelta(seconds=50))
            job.refresh_from_db()
            self.assertEqual(second.deadline, first.deadline)
            self.assertEqual(job.deadline, first.deadline)
            self.assertEqual(job.claim_expires_at, first.deadline)

    def test_expired_lease_before_deadline_cannot_schedule_retry(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        start = timezone.now()
        claim = worker.claim_job(job.pk, job.generation, now=start)
        job.refresh_from_db()
        self.assertLess(job.claim_expires_at, job.deadline)
        self.assertEqual(worker._schedule_retry(claim, 1, None, now=job.claim_expires_at), "stale")
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.PROCESSING)
        self.assertEqual(JobOutbox.objects.filter(job=job).count(), 0)

    def test_heartbeat_fails_terminally_when_owned_deadline_expired(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        claim = self._claim(job)
        now = timezone.now()
        Job.objects.filter(pk=job.pk).update(
            deadline=now - timedelta(seconds=1)
        )

        result = worker.heartbeat(
            job.pk, claim.token, claim.generation, now=now
        )

        self.assertFalse(result)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error_code, "STT_DEADLINE_EXCEEDED")
        self.assertIsNone(job.claim_token)
        self.assertIsNone(job.claim_expires_at)

    def test_commit_success_fails_terminally_after_processing_deadline(self):
        _interview, _item, answer, job = self.make_transcription_job()
        claim = self._claim(job)
        now = timezone.now()
        Job.objects.filter(pk=job.pk).update(deadline=now)

        result = worker._commit_success(claim, "распознано", now=now)

        self.assertEqual(result, "failed")
        answer.refresh_from_db()
        job.refresh_from_db()
        self.assertIsNone(answer.transcript)
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error_code, "STT_DEADLINE_EXCEEDED")

    def test_stale_claim_with_expired_deadline_does_not_touch_foreign_job(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        now = timezone.now()
        claim = worker.claim_job(job.pk, job.generation, now=now)
        Job.objects.filter(pk=job.pk).update(
            state=JobState.PENDING, claim_token=None, claim_expires_at=None
        )
        foreign_claim = worker.claim_job(job.pk, job.generation, now=now)

        result = worker._schedule_retry(claim, 1, 0, now=foreign_claim.deadline)

        self.assertEqual(result, "stale")
        job.refresh_from_db()
        self.assertEqual(job.claim_token, foreign_claim.token)
        self.assertEqual(job.state, JobState.PROCESSING)
        self.assertEqual(job.error_code, "")

    # --- physical budget -------------------------------------------------

    def test_schedule_retry_uses_single_configured_physical_budget(self):
        for max_attempts, retry_attempts, exhausted_attempts in (
            (2, 1, 2),
            (3, 2, 3),
            (4, 3, 4),
        ):
            with self.subTest(max_attempts=max_attempts):
                with override_settings(JOB_MAX_PHYSICAL_ATTEMPTS=max_attempts):
                    interview, _item, _answer, job = self.make_transcription_job()
                    claim = self._claim(job)
                    for _ in range(retry_attempts):
                        worker.reserve_physical_attempt(job.pk, claim.token, claim.generation)
                    self.assertEqual(
                        worker._schedule_retry(claim, retry_attempts, None),
                        "retry",
                    )
                    job.refresh_from_db()
                    self.assertEqual(job.state, JobState.PENDING)
                    self.assertEqual(job.error_code, "STT_RETRY_SCHEDULED")
                    self.assertIsNotNone(job.next_attempt_at)
                    self.assertEqual(self.unpublished(job).count(), 1)
                    Interview.objects.filter(pk=interview.pk).update(
                        state=InterviewState.COMPLETED
                    )

                    exhausted_interview, _item, _answer, exhausted = (
                        self.make_transcription_job()
                    )
                    exhausted_claim = self._claim(exhausted)
                    for _ in range(exhausted_attempts):
                        worker.reserve_physical_attempt(
                            exhausted.pk, exhausted_claim.token, exhausted_claim.generation
                        )
                    self.assertEqual(
                        worker._schedule_retry(
                            exhausted_claim, exhausted_attempts, None
                        ),
                        "failed",
                    )
                    exhausted.refresh_from_db()
                    self.assertEqual(exhausted.state, JobState.FAILED)
                    self.assertEqual(
                        exhausted.error_code, "STT_RETRY_EXHAUSTED"
                    )
                    self.assertIsNone(exhausted.next_attempt_at)
                    self.assertEqual(
                        JobOutbox.objects.filter(job=exhausted).count(), 0
                    )
                    self.assertIsNone(worker.reserve_physical_attempt(
                        exhausted.pk, exhausted_claim.token, exhausted_claim.generation
                    ))
                    exhausted.refresh_from_db()
                    self.assertEqual(exhausted.physical_attempts, max_attempts)
                    Interview.objects.filter(pk=exhausted_interview.pk).update(
                        state=InterviewState.COMPLETED
                    )

    def test_reserve_physical_attempt_uses_single_configured_limit(self):
        for max_attempts in (2, 3, 4):
            with self.subTest(max_attempts=max_attempts):
                with override_settings(JOB_MAX_PHYSICAL_ATTEMPTS=max_attempts):
                    interview, _item, _answer, job = self.make_transcription_job()
                    claim = self._claim(job)
                    for expected in range(1, max_attempts + 1):
                        self.assertEqual(
                            worker.reserve_physical_attempt(
                                job.pk, claim.token, claim.generation
                            ),
                            expected,
                        )
                    self.assertIsNone(
                        worker.reserve_physical_attempt(
                            job.pk, claim.token, claim.generation
                        )
                    )
                    job.refresh_from_db()
                    self.assertEqual(job.physical_attempts, max_attempts)
                    Interview.objects.filter(pk=interview.pk).update(
                        state=InterviewState.COMPLETED
                    )

    # --- recovery --------------------------------------------------------

    def test_recovery_lease_expired_at_selection_fails_on_late_deadline(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        claim = self._claim(job)
        now = timezone.now()
        Job.objects.filter(pk=job.pk).update(
            claim_expires_at=now - timedelta(seconds=1),
            deadline=now + timedelta(seconds=SHORT_DEADLINE_SECONDS),
            physical_attempts=1,
        )

        with JobLockHarness(job.pk) as harness:
            result = harness.run_blocked(worker.recover_expired_jobs)

        self.assertEqual(result["recovered"], 0)
        self.assertEqual(result["failed"], 1)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error_code, "STT_DEADLINE_EXCEEDED")
        self.assertEqual(job.physical_attempts, 1)
        self.assertEqual(self.unpublished(job).count(), 0)

    def test_recovery_pending_candidate_fails_when_queue_deadline_expires(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        self.mark_published(job)
        now = timezone.now()
        self.age(job, now=now)
        Job.objects.filter(pk=job.pk).update(
            queue_deadline=now + timedelta(seconds=SHORT_DEADLINE_SECONDS)
        )

        with JobLockHarness(job.pk) as harness:
            result = harness.run_blocked(worker.recover_expired_jobs)

        self.assertEqual(result["republished"], 0)
        self.assertEqual(result["failed"], 1)
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error_code, "STT_DEADLINE_EXCEEDED")
        self.assertEqual(job.republish_count, 0)
        self.assertEqual(self.unpublished(job).count(), 0)
