"""Удаление аккаунта: блокировки, долговечная запись и физическая очистка."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

from django.db import connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountDeletion, Consent, DeviceSession, User
from apps.common.cleanup import (
    cleanup_expired_idempotency,
    process_account_deletions,
)
from apps.common.models import IdempotencyRecord
from apps.interviews.models import Interview, Job
from tests.support import (
    accept_consent,
    create_interview,
    login_user,
    make_catalog,
    new_key,
    register_user,
)


class AccountDeletionTests(TestCase):
    def setUp(self):
        self.catalog = make_catalog()
        self.client = APIClient()
        self.email, _ = register_user(self.client)
        self.tokens = login_user(self.client, self.email)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {self.tokens['access']}"
        )
        accept_consent(self.client)
        interview = create_interview(self.client, self.catalog).json()
        self.interview_id = interview["id"]
        self.item_id = interview["items"][0]["id"]
        self.client.post(
            f"/api/v1/items/{self.item_id}/answers",
            {"kind": "main", "text": "Ответ."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.user = User.objects.get(email=self.email)

    def test_delete_deactivates_revokes_and_cancels(self):
        response = self.client.delete(
            "/api/v1/me", HTTP_IDEMPOTENCY_KEY=new_key()
        )
        self.assertEqual(response.status_code, 202)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertFalse(
            DeviceSession.objects.filter(
                user=self.user, revoked_at__isnull=True
            ).exists()
        )
        interview = Interview.objects.get(pk=self.interview_id)
        self.assertEqual(interview.generation, 1)
        self.assertFalse(
            Job.objects.filter(
                answer__item__interview=interview,
                state__in=["pending", "processing"],
            ).exists()
        )
        deletion = AccountDeletion.objects.get(user=self.user)
        self.assertEqual(deletion.state, "pending")

    def test_cleanup_removes_all_p2_data_and_keeps_deletion_record(self):
        self.client.delete("/api/v1/me", HTTP_IDEMPOTENCY_KEY=new_key())
        deletion_id = AccountDeletion.objects.get().pk
        succeeded, failed = process_account_deletions()
        self.assertEqual((succeeded, failed), (1, 0))
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
        self.assertFalse(Interview.objects.filter(pk=self.interview_id).exists())
        self.assertFalse(
            Consent.objects.filter(user_id=self.user.pk).exists()
        )
        self.assertFalse(
            IdempotencyRecord.objects.filter(owner_id=self.user.pk).exists()
        )
        deletion = AccountDeletion.objects.get(pk=deletion_id)
        self.assertEqual(deletion.state, "completed")
        self.assertIsNone(deletion.user_id)
        self.assertIsNotNone(deletion.completed_at)
        self.assertEqual(deletion.attempts, 1)

    def test_cleanup_failure_is_retried(self):
        self.client.delete("/api/v1/me", HTTP_IDEMPOTENCY_KEY=new_key())
        with patch(
            "apps.common.cleanup._cancel_pending_work", side_effect=RuntimeError("boom")
        ):
            succeeded, failed = process_account_deletions()
        self.assertEqual((succeeded, failed), (0, 1))
        deletion = AccountDeletion.objects.get()
        self.assertEqual(deletion.state, "pending")
        self.assertIn("boom", deletion.last_error)
        self.assertEqual(deletion.attempts, 1)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

        succeeded, failed = process_account_deletions()
        self.assertEqual((succeeded, failed), (1, 0))
        deletion.refresh_from_db()
        self.assertEqual(deletion.state, "completed")
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())

    def test_expired_idempotency_records_are_deleted(self):
        model = IdempotencyRecord.objects.create(
            owner=self.user,
            method="POST",
            path="/api/v1/me",
            key=new_key(),
            request_hash="a" * 64,
            expires_at=timezone.now() - timedelta(seconds=1),
        )
        fresh = IdempotencyRecord.objects.create(
            owner=self.user,
            method="POST",
            path="/api/v1/me",
            key=new_key(),
            request_hash="b" * 64,
            expires_at=timezone.now() + timedelta(hours=1),
        )
        deleted = cleanup_expired_idempotency()
        self.assertGreaterEqual(deleted, 1)
        self.assertFalse(IdempotencyRecord.objects.filter(pk=model.pk).exists())
        self.assertTrue(IdempotencyRecord.objects.filter(pk=fresh.pk).exists())


class CompetingCleanupTests(TransactionTestCase):
    """Два sweeper конкурируют; первый падает, второй завершает очистку."""

    reset_sequences = True

    def setUp(self):
        self.user = User.objects.create_user(
            email="sweeper-race@example.com", password="TestPass12345"
        )
        self.deletion = AccountDeletion.objects.create(user=self.user)

    def _run_two_sweepers(self):
        import threading
        from unittest.mock import patch

        from apps.common import cleanup

        barrier = threading.Barrier(2)
        lock = threading.Lock()
        calls = {"count": 0}
        original = cleanup._cancel_pending_work

        def flaky(user, now):
            with lock:
                calls["count"] += 1
                call_number = calls["count"]
            if call_number == 1:
                raise RuntimeError("first attempt failed")
            return original(user, now)

        def worker():
            try:
                barrier.wait(timeout=5)
                return cleanup.process_account_deletions()
            finally:
                connections.close_all()

        with patch("apps.common.cleanup._cancel_pending_work", side_effect=flaky):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(worker) for _ in range(2)]
                results = [future.result(timeout=20) for future in futures]
        return calls["count"], results

    def test_first_sweeper_failure_then_second_completes(self):
        calls, results = self._run_two_sweepers()
        self.assertEqual(calls, 2)
        self.assertGreaterEqual(sum(success for success, _ in results), 1)
        deletion = AccountDeletion.objects.get(pk=self.deletion.pk)
        self.assertEqual(deletion.state, "completed")
        self.assertIsNone(deletion.user_id)
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
        self.assertGreaterEqual(deletion.attempts, 1)

    def test_failure_does_not_downgrade_completed_record(self):
        from apps.common.cleanup import _record_failure

        AccountDeletion.objects.filter(pk=self.deletion.pk).update(
            state="completed", completed_at=timezone.now(), last_error=""
        )
        completed = AccountDeletion.objects.get(pk=self.deletion.pk)
        _record_failure(
            self.deletion.pk, completed.last_attempt_at, RuntimeError("late")
        )
        completed.refresh_from_db()
        self.assertEqual(completed.state, "completed")
        self.assertEqual(completed.last_error, "")

    def test_older_failure_does_not_overwrite_newer_attempt(self):
        from apps.common.cleanup import _record_failure

        newer = timezone.now()
        AccountDeletion.objects.filter(pk=self.deletion.pk).update(
            state="processing",
            last_attempt_at=newer,
            last_error="",
        )
        _record_failure(
            self.deletion.pk, newer - timedelta(minutes=1), RuntimeError("old")
        )
        deletion = AccountDeletion.objects.get(pk=self.deletion.pk)
        self.assertEqual(deletion.state, "processing")
        self.assertEqual(deletion.last_error, "")
