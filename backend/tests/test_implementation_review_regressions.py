from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import threading
from unittest.mock import patch

from django.db import connections
from django.test import TransactionTestCase
from django.utils import timezone

from apps.common.db_clock import database_now
from apps.interviews import outbox, worker
from apps.interviews.models import Job, JobOutbox, JobState
from apps.interviews.worker import claims
from tests.test_p4_p5_fix import FixFixture, GRACE_SECONDS


class ReviewConcurrencyTests(FixFixture, TransactionTestCase):
    def test_dispatcher_window_overlaps_worker_and_recovery(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        outbox.enqueue(job)
        publishing = threading.Event()
        release_publisher = threading.Event()
        started = threading.Event()
        release_stt = threading.Event()
        calls = []
        published = []
        lock = threading.Lock()

        def publish(*message):
            published.append(message)
            publishing.set()
            if not release_publisher.wait(20):
                raise TimeoutError('dispatcher not released')

        def transcribe(*args, **kwargs):
            with lock:
                calls.append(args[2])
            started.set()
            if not release_stt.wait(20):
                raise TimeoutError('transcribe not released')
            return 'text'

        def invoke(fn, *args, **kwargs):
            try:
                return fn(*args, **kwargs)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=3) as pool:
            with patch.object(worker.stt_client, 'transcribe', side_effect=transcribe):
                dispatch = pool.submit(invoke, outbox.dispatch_once, publish=publish)
                try:
                    self.assertTrue(publishing.wait(10))
                    self.assertFalse(dispatch.done())
                    self.assertEqual(len(published), 1)
                    first = pool.submit(invoke, worker.run_job, *published[0][:2])
                    self.assertTrue(started.wait(10))
                    job.refresh_from_db()
                    token = job.claim_token
                    self.assertEqual(job.state, JobState.PROCESSING)
                    recovery = pool.submit(invoke, worker.recover_expired_jobs)
                    result = recovery.result(timeout=15)
                    job.refresh_from_db()
                    self.assertEqual(job.claim_token, token)
                    self.assertEqual(result['republished'], 0)
                    self.assertFalse(dispatch.done())
                finally:
                    release_publisher.set()
                    release_stt.set()
                self.assertEqual(dispatch.result(timeout=15)['published'], 1)
                self.assertEqual(first.result(timeout=15), 'completed')
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.COMPLETED)
        self.assertEqual(job.physical_attempts, 1)
        self.assertEqual(job.republish_count, 0)
        self.assertEqual(calls, [job.pk])
        self.assertEqual(JobOutbox.objects.filter(job=job).count(), 1)
        self.assertFalse(JobOutbox.objects.filter(job=job, published_at__isnull=True).exists())

    def test_app_clock_skew_does_not_change_lease_decisions(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        claim = worker.claim_job(job.pk, job.generation)
        actual = database_now()
        with patch('django.utils.timezone.now', return_value=actual + timedelta(days=1)):
            self.assertTrue(worker.heartbeat(job.pk, claim.token, claim.generation))
        Job.objects.filter(pk=job.pk).update(claim_expires_at=database_now() - timedelta(seconds=1))
        with patch('django.utils.timezone.now', return_value=actual - timedelta(days=1)):
            self.assertFalse(worker.heartbeat(job.pk, claim.token, claim.generation))

    def test_deadline_is_checked_after_observed_database_lock_wait(self):
        from django.db import transaction
        _interview, _item, _answer, job = self.make_transcription_job()
        claim = worker.claim_job(job.pk, job.generation)
        Job.objects.filter(pk=job.pk).update(deadline=database_now() + timedelta(seconds=2))
        pid_ready = threading.Event()
        pids = []

        def operation():
            try:
                with connections['default'].cursor() as cursor:
                    cursor.execute('SELECT pg_backend_pid()')
                    pids.append(cursor.fetchone()[0])
                pid_ready.set()
                return worker._schedule_retry(claim, 1, None)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                Job.objects.select_for_update().get(pk=job.pk)
                future = pool.submit(operation)
                self.assertTrue(pid_ready.wait(10))
                blocked = False
                for _ in range(100):
                    with connections['default'].cursor() as cursor:
                        cursor.execute('SELECT cardinality(pg_blocking_pids(%s))', [pids[0]])
                        blocked = cursor.fetchone()[0] > 0
                    if blocked:
                        break
                    threading.Event().wait(0.05)
                self.assertTrue(blocked, 'operation did not reach a PostgreSQL lock wait')
                with connections['default'].cursor() as cursor:
                    cursor.execute('SELECT pg_sleep(2.1)')
            self.assertEqual(future.result(timeout=15), 'failed')
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)

    def test_llm_commit_expired_deadline_and_lease_fails_only_owned_claim(self):
        from apps.evaluation.llm.pipeline import outcomes as pipeline
        from apps.interviews.models import JobStage
        _interview, _item, _answer, job = self.make_llm_job(JobStage.DECISION)
        claim = worker.claim_job(job.pk, job.generation)
        expired = database_now() - timedelta(seconds=1)
        Job.objects.filter(pk=job.pk).update(deadline=expired, claim_expires_at=expired)
        self.assertEqual(pipeline._commit_decision(claim, {}, model='test', prompt_version='test'), 'failed')
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error_code, 'LLM_DEADLINE_EXCEEDED')

        from apps.interviews.models import Interview, InterviewState
        Interview.objects.filter(pk=_interview.pk).update(state=InterviewState.COMPLETED)
        _interview, _item, _answer, other = self.make_llm_job(JobStage.DECISION)
        old = worker.claim_job(other.pk, other.generation)
        Job.objects.filter(pk=other.pk).update(state=JobState.PENDING, claim_token=None, claim_expires_at=None)
        current = worker.claim_job(other.pk, other.generation)
        Job.objects.filter(pk=other.pk).update(deadline=expired, claim_expires_at=expired)
        self.assertEqual(pipeline._commit_decision(old, {}, model='test', prompt_version='test'), 'stale')
        other.refresh_from_db()
        self.assertEqual(other.claim_token, current.token)
        self.assertEqual(other.state, JobState.PROCESSING)

    def test_database_clock_drives_queue_and_schema_gate_under_app_skew(self):
        from types import SimpleNamespace
        from apps.interviews.tasks import process_job
        before = database_now()
        with patch('django.utils.timezone.now', return_value=before + timedelta(days=2)):
            _interview, _item, _answer, job = self.make_transcription_job()
            self.assertLess(abs((job.updated_at - before).total_seconds()), 10)
            with patch('apps.interviews.tasks.clear_schema_cache'), patch('apps.interviews.tasks.schema_status', return_value=SimpleNamespace(current=False)):
                self.assertEqual(process_job.run(str(job.pk), job.generation), 'schema_not_ready')
        entry = JobOutbox.objects.filter(job=job).get()
        self.assertLess(abs((entry.available_at - before).total_seconds() - 5), 10)

    def test_expired_lease_recovery_honors_stt_budget_four(self):
        from django.test import override_settings
        from apps.interviews.models import Interview, InterviewState
        with override_settings(JOB_MAX_PHYSICAL_ATTEMPTS=4):
            for attempts, state, new_outbox in ((3, JobState.PENDING, 1), (4, JobState.FAILED, 0)):
                interview, _item, _answer, job = self.make_transcription_job()
                claim = worker.claim_job(job.pk, job.generation)
                now = database_now()
                Job.objects.filter(pk=job.pk).update(physical_attempts=attempts, claim_expires_at=now - timedelta(seconds=1))
                worker._recover_expired_leases(None, 100)
                job.refresh_from_db()
                self.assertEqual(job.state, state)
                self.assertEqual(JobOutbox.objects.filter(job=job).count(), new_outbox)
                if attempts == 4:
                    self.assertEqual(job.error_code, 'STT_RETRY_EXHAUSTED')
                Interview.objects.filter(pk=interview.pk).update(state=InterviewState.COMPLETED)

    def test_all_llm_terminal_paths_enforce_simultaneous_deadline(self):
        from apps.evaluation.llm.pipeline import generation, outcomes
        from apps.evaluation.llm.errors import LLMTransientError
        from apps.evaluation.models import Evaluation
        from apps.interviews.models import Answer, Interview, InterviewItem, InterviewState, ItemState, JobStage
        paths = (
            (JobStage.DECISION, lambda claim: outcomes._commit_decision(claim, {}, model='test', prompt_version='test')),
            (JobStage.DECISION, lambda claim: outcomes._commit_decision_fallback(claim, model='test', prompt_version='test', schema_errors=[])),
            (JobStage.EVALUATION, lambda claim: outcomes._commit_evaluation(claim, {}, model='test', prompt_version='test')),
            (JobStage.EVALUATION, lambda claim: outcomes._fail(claim, 'x', 'x', 'x')),
            (JobStage.EVALUATION, lambda claim: generation._schedule_retry(claim, 1, LLMTransientError())),
        )
        for stage, execute in paths:
            interview, item, answer, job = self.make_llm_job(stage)
            claim = worker.claim_job(job.pk, job.generation)
            expired = database_now() - timedelta(seconds=1)
            Job.objects.filter(pk=job.pk).update(deadline=expired, claim_expires_at=expired)
            self.assertEqual(execute(claim), 'failed')
            job.refresh_from_db(); item.refresh_from_db(); answer.refresh_from_db()
            self.assertEqual(job.error_code, 'LLM_DEADLINE_EXCEEDED')
            self.assertEqual(answer.error_job_id, job.pk)
            self.assertEqual(item.state, ItemState.FAILED)
            self.assertFalse(item.decision)
            self.assertFalse(Evaluation.objects.filter(item=item).exists())
            self.assertEqual(Job.objects.filter(answer=answer).count(), 1)
            self.assertFalse(JobOutbox.objects.filter(job=job).exists())
            Interview.objects.filter(pk=interview.pk).update(state=InterviewState.COMPLETED)

    def test_selected_dispatch_delivery_after_deadline_is_harmless(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        entry = outbox.enqueue(job)
        entered, release = threading.Event(), threading.Event()
        delivered, calls = [], []
        deadline = database_now() + timedelta(seconds=1)
        Job.objects.filter(pk=job.pk).update(queue_deadline=deadline)

        def publish(*payload):
            delivered.append(payload)
            entered.set()
            if not release.wait(15):
                raise TimeoutError('publisher not released')

        def dispatch():
            try:
                return outbox.dispatch_once(publish=publish)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with patch.object(worker.stt_client, 'transcribe', side_effect=lambda *a, **k: calls.append(a)):
                future = pool.submit(dispatch)
                try:
                    self.assertTrue(entered.wait(10))
                    self.assertEqual(worker._recover_expired_deadlines(deadline, 100)["failed"], 1)
                finally:
                    release.set()
                self.assertEqual(future.result(timeout=15)['published'], 1)
                self.assertEqual(worker.run_job(*delivered[0][:2]), 'not_claimed')
        job.refresh_from_db(); entry.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.physical_attempts, 0)
        self.assertIsNotNone(entry.published_at)
        self.assertEqual(calls, [])

    def test_job_updated_at_migration_preserves_timestamp(self):
        from django.db import connection
        from django.db.migrations.executor import MigrationExecutor
        _interview, _item, _answer, job = self.make_transcription_job()
        original = database_now() - timedelta(days=7)
        Job.objects.filter(pk=job.pk).update(updated_at=original)
        executor = MigrationExecutor(connection)
        try:
            executor.migrate([('interviews', '0008_job_queue_deadline')])
            executor = MigrationExecutor(connection)
            executor.migrate([('interviews', '0009_job_updated_at_clock')])
            with connection.cursor() as cursor:
                cursor.execute('SELECT updated_at FROM interviews_job WHERE id=%s', [job.pk])
                self.assertEqual(cursor.fetchone()[0], original)
        finally:
            MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def test_selected_pending_candidate_is_fenced_after_another_republish(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        self.mark_published(job)
        self.age(job, now=database_now())
        selected, release = threading.Event(), threading.Event()
        role = threading.local()
        original = claims._lock_chain
        def lock_chain(job_id):
            if job_id == job.pk and getattr(role, 'first', False):
                selected.set()
                if not release.wait(15):
                    raise TimeoutError('first recovery not released')
            return original(job_id)
        def first():
            role.first = True
            try:
                return worker._recover_stuck_pending(None, 100)
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=1) as pool, patch.object(claims, '_lock_chain', side_effect=lock_chain):
            future = pool.submit(first)
            try:
                self.assertTrue(selected.wait(10))
                self.assertEqual(worker._recover_stuck_pending(None, 100)['republished'], 1)
                JobOutbox.objects.filter(job=job, published_at__isnull=True).update(published_at=database_now())
                self.age(job, now=database_now())
            finally:
                release.set()
            self.assertEqual(future.result(timeout=15)['republished'], 0)
        job.refresh_from_db()
        self.assertEqual(job.republish_count, 1)
        self.assertEqual(JobOutbox.objects.filter(job=job).count(), 2)

    def test_expired_pending_claim_fails_even_with_future_retry(self):
        _interview, item, answer, job = self.make_transcription_job()
        now = database_now()
        Job.objects.filter(pk=job.pk).update(queue_deadline=now, next_attempt_at=now + timedelta(seconds=60))
        self.assertIsNone(worker.claim_job(job.pk, job.generation, now=now))
        job.refresh_from_db(); answer.refresh_from_db(); item.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(answer.error_job_id, job.pk)

    def test_terminal_helper_rejects_replaced_claim(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        old = worker.claim_job(job.pk, job.generation)
        import uuid
        token = uuid.uuid4()
        expired = database_now() - timedelta(seconds=1)
        Job.objects.filter(pk=job.pk).update(claim_token=token, deadline=expired)
        self.assertFalse(worker._fail_job_on_deadline(job.pk, expected=(JobState.PROCESSING, old.generation, old.token)))
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.PROCESSING)
        self.assertEqual(job.claim_token, token)

    def test_pending_grace_uses_database_timestamps_when_app_clock_skewed(self):
        from django.test import override_settings
        _interview, _item, _answer, job = self.make_transcription_job()
        self.mark_published(job)
        now = database_now()
        with override_settings(JOB_PENDING_RECOVERY_GRACE_SECONDS=30):
            with patch('django.utils.timezone.now', return_value=now + timedelta(days=1)):
                job.error_code = 'TEST'
                job.save(update_fields=['error_code', 'updated_at'])
                self.assertLess(abs((job.updated_at - now).total_seconds()), 10)
                self.assertEqual(worker._recover_stuck_pending(None, 100)['republished'], 0)
                Job.objects.filter(pk=job.pk).update(updated_at=database_now() - timedelta(seconds=31))
                self.assertEqual(worker._recover_stuck_pending(None, 100)['republished'], 1)
                job.refresh_from_db()
                entry = JobOutbox.objects.filter(job=job, published_at__isnull=True).get()
                actual = database_now()
                self.assertLess(abs((job.updated_at - actual).total_seconds()), 10)
                self.assertLess(abs((entry.available_at - actual).total_seconds()), 10)

    def test_expired_deadline_wins_when_selected_lease_was_extended(self):
        _interview, item, answer, job = self.make_transcription_job()
        worker.claim_job(job.pk, job.generation)
        selection = database_now()
        Job.objects.filter(pk=job.pk).update(claim_expires_at=selection - timedelta(seconds=1), deadline=selection + timedelta(minutes=1))
        original = claims._lock_chain
        def lock_chain(job_id):
            if job_id == job.pk:
                Job.objects.filter(pk=job_id).update(claim_expires_at=selection + timedelta(minutes=1), deadline=selection)
            return original(job_id)
        with patch.object(claims, '_lock_chain', side_effect=lock_chain):
            result = worker._recover_expired_leases(selection, 100)
        job.refresh_from_db(); answer.refresh_from_db()
        self.assertEqual(result['failed'], 1)
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(answer.error_job_id, job.pk)
        self.assertFalse(JobOutbox.objects.filter(job=job).exists())

    def test_terminal_helper_rejects_replaced_pending_state(self):
        _interview, _item, _answer, job = self.make_transcription_job()
        original = (JobState.PENDING, job.generation, None)
        claim = worker.claim_job(job.pk, job.generation)
        Job.objects.filter(pk=job.pk).update(deadline=database_now() - timedelta(seconds=1))
        self.assertFalse(worker._fail_job_on_deadline(job.pk, expected=original))
        job.refresh_from_db()
        self.assertEqual(job.state, JobState.PROCESSING)
        self.assertEqual(job.claim_token, claim.token)

    def test_selected_pending_at_exact_deadline_fails_after_another_republish(self):
        from apps.interviews.models import ItemState
        _interview, item, answer, job = self.make_transcription_job()
        self.mark_published(job)
        selection = database_now()
        deadline = selection + timedelta(minutes=2)
        Job.objects.filter(pk=job.pk).update(queue_deadline=deadline, updated_at=selection - timedelta(seconds=GRACE_SECONDS + 10))
        selected, release = threading.Event(), threading.Event()
        role = threading.local()
        original_lock, original_clock = claims._lock_chain, claims._recovery_clock
        def lock_chain(job_id):
            if job_id == job.pk and getattr(role, 'first', False):
                selected.set()
                if not release.wait(15):
                    raise TimeoutError('first recovery not released')
            return original_lock(job_id)
        def clock(now):
            return deadline if getattr(role, 'first', False) else original_clock(now)
        def first():
            role.first = True
            try:
                return worker._recover_stuck_pending(None, 100)
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=1) as pool, patch.object(claims, '_lock_chain', side_effect=lock_chain), patch.object(claims, '_recovery_clock', side_effect=clock):
            future = pool.submit(first)
            try:
                self.assertTrue(selected.wait(10))
                self.assertEqual(worker._recover_stuck_pending(None, 100)['republished'], 1)
                self.assertEqual(JobOutbox.objects.filter(job=job, published_at__isnull=True).count(), 1)
            finally:
                release.set()
            result = future.result(timeout=15)
        self.assertEqual((result['failed'], result['republished']), (1, 0))
        job.refresh_from_db(); answer.refresh_from_db(); item.refresh_from_db()
        self.assertEqual(job.state, JobState.FAILED)
        self.assertEqual(job.error_code, 'STT_DEADLINE_EXCEEDED')
        self.assertEqual(job.republish_count, 1)
        self.assertIsNone(job.claim_token)
        self.assertIsNone(job.claim_expires_at)
        self.assertIsNone(job.next_attempt_at)
        self.assertEqual((job.physical_attempts, job.oauth_attempts, job.schema_retries), (0, 0, 0))
        self.assertEqual(answer.error_job_id, job.pk)
        self.assertEqual(item.state, ItemState.FAILED)
        self.assertEqual(JobOutbox.objects.filter(job=job).count(), 2)
        self.assertIsNone(worker.claim_job(job.pk, job.generation))

    def _assert_terminal_rechecks_database_clock(self, *, heartbeat, terminal):
        from apps.interviews.models import AnswerState, Interview, InterviewState, ItemState
        interview, item, answer, job = self.make_transcription_job()
        claim = worker.claim_job(job.pk, job.generation) if heartbeat else None
        deadline = database_now() + timedelta(minutes=5)
        if heartbeat:
            Job.objects.filter(pk=job.pk).update(deadline=deadline, claim_expires_at=deadline)
        else:
            Job.objects.filter(pk=job.pk).update(queue_deadline=deadline)
        job.refresh_from_db(); answer.refresh_from_db(); item.refresh_from_db()
        before_job = (job.state, job.claim_token, job.claim_expires_at, job.next_attempt_at, job.error_code, job.updated_at)
        before_answer = (answer.state, answer.error, answer.error_job_id)
        before_item = (item.state, item.decision)
        second = deadline if terminal else deadline - timedelta(seconds=1)
        with patch.object(claims, 'database_now', side_effect=[deadline + timedelta(seconds=1), second]) as clock:
            if heartbeat:
                self.assertFalse(worker.heartbeat(job.pk, claim.token, claim.generation, now=None))
            else:
                self.assertIsNone(worker.claim_job(job.pk, job.generation, now=None))
        self.assertEqual(clock.call_count, 2)
        job.refresh_from_db(); answer.refresh_from_db(); item.refresh_from_db()
        if terminal:
            self.assertEqual(job.state, JobState.FAILED)
            self.assertEqual(job.error_code, 'STT_DEADLINE_EXCEEDED')
            self.assertEqual(answer.state, AnswerState.FAILED)
            self.assertEqual(answer.error_job_id, job.pk)
            self.assertEqual(item.state, ItemState.FAILED)
        else:
            self.assertEqual((job.state, job.claim_token, job.claim_expires_at, job.next_attempt_at, job.error_code, job.updated_at), before_job)
            self.assertEqual((answer.state, answer.error, answer.error_job_id), before_answer)
            self.assertEqual((item.state, item.decision), before_item)
        Interview.objects.filter(pk=interview.pk).update(state=InterviewState.COMPLETED)

    def test_claim_terminal_transition_rechecks_database_clock(self):
        for terminal in (False, True):
            with self.subTest(terminal=terminal):
                self._assert_terminal_rechecks_database_clock(heartbeat=False, terminal=terminal)

    def test_heartbeat_terminal_transition_rechecks_database_clock(self):
        for terminal in (False, True):
            with self.subTest(terminal=terminal):
                self._assert_terminal_rechecks_database_clock(heartbeat=True, terminal=terminal)
