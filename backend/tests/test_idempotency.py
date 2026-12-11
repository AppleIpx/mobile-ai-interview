"""Идемпотентность: replay, конфликт тела, обязательность ключа."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connections, transaction
from django.http import QueryDict
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient

from apps.accounts.models import Consent, DeviceSession, User
from apps.accounts.tokens import hash_refresh_token, refresh_expiry
from apps.common.cleanup import cleanup_expired_idempotency
from apps.common.idempotency import _lock_request_principal, run_idempotent
from apps.common.models import IdempotencyRecord
from apps.interviews.models import Answer, Interview, InterviewItem
from tests.support import (
    CONSENT_VERSION,
    accept_consent,
    create_interview,
    login_user,
    make_catalog,
    new_key,
    register_user,
)


class FakeRequest:
    def __init__(self, user, key, auth, method="POST", path="/api/v1/me"):
        self.user = user
        self.method = method
        self.path = path
        self.content_type = "application/json"
        self.data = {}
        self.query_params = QueryDict()
        self.headers = {"Idempotency-Key": key}
        self.resolver_match = None
        self.auth = auth


class IdempotencyTests(TestCase):
    def setUp(self):
        self.catalog = make_catalog()
        self.client = APIClient()
        email, _ = register_user(self.client)
        tokens = login_user(self.client, email)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        accept_consent(self.client)
        self.body = {
            "mode": "training",
            "specialization_id": str(self.catalog.specialization.pk),
            "level": "junior",
            "topic_ids": [str(self.catalog.topic.pk)],
            "question_count": 1,
        }

    def _create(self, key, body=None):
        return self.client.post(
            "/api/v1/interviews",
            body or self.body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def test_same_key_same_body_returns_replay(self):
        key = new_key()
        first = self._create(key)
        second = self._create(key)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(first.json()["id"], second.json()["id"])
        self.assertEqual(Interview.objects.count(), 1)

    def test_same_key_different_body_conflicts(self):
        key = new_key()
        self.assertEqual(self._create(key).status_code, 201)
        changed = {**self.body, "question_count": 2}
        response = self._create(key, changed)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["error"]["code"], "IDEMPOTENCY_CONFLICT"
        )
        self.assertEqual(Interview.objects.count(), 1)

    def test_missing_or_invalid_key_rejected(self):
        missing = self.client.post(
            "/api/v1/interviews", self.body, format="json"
        )
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(missing.json()["error"]["code"], "INVALID_INPUT")

        invalid = self.client.post(
            "/api/v1/interviews",
            self.body,
            format="json",
            HTTP_IDEMPOTENCY_KEY="not-a-uuid",
        )
        self.assertEqual(invalid.status_code, 400)

    def test_patch_answer_replay_and_conflict(self):
        interview = self._create(new_key()).json()
        item_id = interview["items"][0]["id"]
        answer = self.client.post(
            f"/api/v1/items/{item_id}/answers",
            {"kind": "main", "text": "Первый текст."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        ).json()

        key = new_key()
        first = self.client.patch(
            f"/api/v1/answers/{answer['id']}",
            {"text": "Изменённый текст."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        replay = self.client.patch(
            f"/api/v1/answers/{answer['id']}",
            {"text": "Изменённый текст."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        conflict = self.client.patch(
            f"/api/v1/answers/{answer['id']}",
            {"text": "Другое тело."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json()["transcript"], "Изменённый текст.")
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(
            Answer.objects.get(pk=answer["id"]).transcript, "Изменённый текст."
        )

    def test_key_is_scoped_by_method_and_path(self):
        key = new_key()
        profile = self.client.patch(
            "/api/v1/me",
            {"name": "Scoped Key"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        consent = self.client.post(
            "/api/v1/consents",
            {"version": CONSENT_VERSION},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(consent.status_code, 201)

    def test_replay_requires_resource_access(self):
        interview = self._create(new_key()).json()
        item_id = interview["items"][0]["id"]
        answer = self.client.post(
            f"/api/v1/items/{item_id}/answers",
            {"kind": "main", "text": "Первый текст."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        ).json()
        key = new_key()
        first = self.client.patch(
            f"/api/v1/answers/{answer['id']}",
            {"text": "Правка."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(first.status_code, 200)

        InterviewItem.objects.filter(pk=item_id).delete()
        replay = self.client.patch(
            f"/api/v1/answers/{answer['id']}",
            {"text": "Правка."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(replay.status_code, 404)
        self.assertEqual(replay.json()["error"]["code"], "NOT_FOUND")

    def test_audio_invalid_input_is_cached_idempotently(self):
        interview = self._create(new_key()).json()
        item_id = interview["items"][0]["id"]
        key = new_key()
        data = {
            "kind": "main",
            "file": SimpleUploadedFile(
                "a.wav", b"RIFF\x00\x00\x00\x00WAVE", content_type="audio/wav"
            ),
        }
        first = self.client.post(
            f"/api/v1/items/{item_id}/answers",
            data,
            format="multipart",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        second = self.client.post(
            f"/api/v1/items/{item_id}/answers",
            data,
            format="multipart",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(first.status_code, 400)
        self.assertEqual(first.json()["error"]["code"], "INVALID_INPUT")
        self.assertEqual(second.status_code, 400)
        self.assertEqual(second.json()["error"]["code"], "INVALID_INPUT")
        # Ошибки, поднятые исключением, откатывают placeholder (как в JSON API);
        # повтор не создаёт доменный эффект и заново валидирует файл.
        self.assertFalse(
            IdempotencyRecord.objects.filter(
                key=key, path=f"/api/v1/items/{item_id}/answers"
            ).exists()
        )

    def test_temporary_429_and_5xx_roll_back_partial_effect(self):
        user = User.objects.create_user(email="idem@example.com", password="TestPass12345")
        session = DeviceSession.objects.create(
            user=user,
            refresh_hash=hash_refresh_token("f" * 48),
            expires_at=refresh_expiry(),
        )
        for status_code in (429, 503):
            key = new_key()
            request = FakeRequest(user, key, session)
            version = f"rollback-{status_code}"

            def action():
                Consent.objects.create(user=user, version=version)
                return Response({"state": "pending"}, status=status_code)

            response = run_idempotent(request, action)
            self.assertEqual(response.status_code, status_code)
            self.assertFalse(
                Consent.objects.filter(user=user, version=version).exists()
            )
            self.assertFalse(
                IdempotencyRecord.objects.filter(
                    owner=user, key=key, method="POST", path="/api/v1/me"
                ).exists()
            )


class IdempotencyConcurrencyTests(TransactionTestCase):
    """Replay не побеждает удаление аккаунта и не живёт после sweeper."""

    reset_sequences = True

    def setUp(self):
        self.catalog = make_catalog()
        self.client = APIClient()
        self.email, _ = register_user(self.client)
        self.tokens = login_user(self.client, self.email)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {self.tokens['access']}"
        )
        accept_consent(self.client)
        self.user = User.objects.get(email=self.email)
        self.key = new_key()
        response = self.client.patch(
            "/api/v1/me",
            {"name": "Cached Name"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=self.key,
        )
        self.assertEqual(response.status_code, 200)
        self.record = IdempotencyRecord.objects.get(key=self.key)

    def _patch_as(self, data):
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {self.tokens['access']}"
        )
        try:
            response = client.patch(
                "/api/v1/me",
                data,
                format="json",
                HTTP_IDEMPOTENCY_KEY=self.key,
            )
            return response.status_code, response.json()
        finally:
            connections.close_all()

    def test_replay_after_account_deactivation_under_lock_is_401(self):
        import threading
        from unittest.mock import patch

        from apps.accounts.services import deactivate_account

        started = threading.Event()
        def mark_started(request):
            started.set()
            return _lock_request_principal(request)

        pool = ThreadPoolExecutor(max_workers=1)
        try:
            with patch(
                "apps.common.idempotency._lock_request_principal",
                side_effect=mark_started,
            ):
                with transaction.atomic():
                    locked = User.objects.select_for_update().get(pk=self.user.pk)
                    future = pool.submit(self._patch_as, {"name": "Replay"})
                    self.assertTrue(started.wait(5), "replay не дошёл до блокировки")
                    deactivate_account(locked, timezone.now())
            status, body = future.result(timeout=10)
        finally:
            pool.shutdown(wait=True)
        self.assertEqual(status, 401)
        self.assertEqual(body["error"]["code"], "UNAUTHENTICATED")
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertEqual(
            User.objects.get(pk=self.user.pk).name, "Cached Name"
        )

    def test_expired_key_is_deleted_by_sweeper_and_replay_reexecutes(self):
        import threading
        from unittest.mock import patch

        IdempotencyRecord.objects.filter(pk=self.record.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        started = threading.Event()
        def mark_started(request):
            started.set()
            return _lock_request_principal(request)

        pool = ThreadPoolExecutor(max_workers=1)
        try:
            with patch(
                "apps.common.idempotency._lock_request_principal",
                side_effect=mark_started,
            ):
                with transaction.atomic():
                    User.objects.select_for_update().get(pk=self.user.pk)
                    future = pool.submit(
                        self._patch_as, {"name": "After Sweep"}
                    )
                    self.assertTrue(started.wait(5), "replay не дошёл до блокировки")
                    deleted = cleanup_expired_idempotency()
                    self.assertGreaterEqual(deleted, 1)
            status, body = future.result(timeout=10)
        finally:
            pool.shutdown(wait=True)
        self.assertEqual(status, 200)
        self.assertEqual(body["user"]["name"], "After Sweep")
        self.assertFalse(
            IdempotencyRecord.objects.filter(pk=self.record.pk).exists()
        )
        fresh = IdempotencyRecord.objects.get(
            owner=self.user,
            method="PATCH",
            path="/api/v1/me",
            key=self.key,
        )
        self.assertEqual(fresh.status_code, 200)
