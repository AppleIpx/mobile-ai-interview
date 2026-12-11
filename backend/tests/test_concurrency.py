"""Реальные конкурентные переходы на PostgreSQL (отдельные соединения)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import threading
import time
from unittest.mock import patch

from django.db import connections, transaction
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import DeviceSession, User
from apps.interviews.models import Answer, Interview, InterviewItem, Job
from tests.support import (
    PASSWORD,
    accept_consent,
    create_interview,
    login_user,
    make_catalog,
    new_key,
    register_user,
)


def post_as(token, path, data, key):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    try:
        response = client.post(
            path, data, format="json", HTTP_IDEMPOTENCY_KEY=key
        )
        try:
            body = response.json()
        except Exception:  # pragma: no cover - защита от не-JSON ответа
            body = None
        return response.status_code, body
    finally:
        connections.close_all()


def patch_as(token, path, data, key):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    try:
        response = client.patch(
            path, data, format="json", HTTP_IDEMPOTENCY_KEY=key
        )
        return response.status_code, response.content
    finally:
        connections.close_all()


def delete_as(token, path, key):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    try:
        response = client.delete(path, HTTP_IDEMPOTENCY_KEY=key)
        return response.status_code, response.content
    finally:
        connections.close_all()


def login_as(email, password):
    client = APIClient()
    try:
        response = client.post(
            "/api/v1/auth/login",
            {"email": email, "password": password},
            format="json",
        )
        return response.status_code
    finally:
        connections.close_all()


def refresh_as(raw_refresh):
    client = APIClient()
    try:
        response = client.post(
            "/api/v1/auth/refresh",
            {"refresh": raw_refresh},
            format="json",
        )
        return response.status_code
    finally:
        connections.close_all()


def logout_as(access, raw_refresh):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    try:
        return client.post(
            "/api/v1/auth/logout",
            {"refresh": raw_refresh},
            format="json",
        ).status_code
    finally:
        connections.close_all()


class ConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.catalog = make_catalog(questions=5)
        client = APIClient()
        email, _ = register_user(client)
        tokens = login_user(client, email)
        self.email = email
        self.refresh = tokens["refresh"]
        self.token = tokens["access"]
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token}")
        accept_consent(client)
        self.body = {
            "mode": "interview",
            "specialization_id": str(self.catalog.specialization.pk),
            "level": "junior",
            "topic_ids": [str(self.catalog.topic.pk)],
            "question_count": 1,
        }

    def _run_pair(self, calls):
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(*call) for call in calls]
            return [future.result() for future in futures]

    def test_two_concurrent_starts_one_wins(self):
        results = self._run_pair(
            [
                (post_as, self.token, "/api/v1/interviews", self.body, new_key()),
                (post_as, self.token, "/api/v1/interviews", self.body, new_key()),
            ]
        )
        codes = sorted(result[0] for result in results)
        self.assertEqual(codes, [201, 409])
        self.assertEqual(
            Interview.objects.filter(
                owner__email__startswith="user-", state="active"
            ).count(),
            1,
        )

    def test_concurrent_same_key_is_replayed_once(self):
        key = new_key()
        results = self._run_pair(
            [
                (post_as, self.token, "/api/v1/interviews", self.body, key),
                (post_as, self.token, "/api/v1/interviews", self.body, key),
            ]
        )
        self.assertEqual([result[0] for result in results], [201, 201])
        self.assertEqual(results[0][1]["id"], results[1][1]["id"])
        self.assertEqual(Interview.objects.count(), 1)

    def test_submit_and_finish_race_is_serialized(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token}")
        interview = create_interview(
            client, self.catalog, mode="interview", question_count=1
        ).json()
        item_id = interview["items"][0]["id"]
        answer = client.post(
            f"/api/v1/items/{item_id}/answers",
            {"kind": "main", "text": "Ответ для гонки."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        ).json()

        results = self._run_pair(
            [
                (
                    post_as,
                    self.token,
                    f"/api/v1/answers/{answer['id']}/submit",
                    {},
                    new_key(),
                ),
                (
                    post_as,
                    self.token,
                    f"/api/v1/interviews/{interview['id']}/finish",
                    {},
                    new_key(),
                ),
            ]
        )
        codes = sorted(result[0] for result in results)
        self.assertIn(codes, ([200, 409], [202, 409]))
        self.assertEqual(codes.count(409), 1)

        stored_interview = Interview.objects.get(pk=interview["id"])
        stored_answer = Answer.objects.get(pk=answer["id"])
        stored_item = InterviewItem.objects.get(pk=item_id)
        if 200 in codes:
            self.assertEqual(stored_interview.state, "cancelled")
            self.assertEqual(stored_answer.state, "cancelled")
        else:
            self.assertEqual(stored_interview.state, "active")
            self.assertEqual(stored_item.state, "decision_pending")
            self.assertEqual(stored_answer.state, "submitted")

    def test_patch_and_submit_are_serialized(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token}")
        interview = create_interview(
            client, self.catalog, mode="training", question_count=1
        ).json()
        item_id = interview["items"][0]["id"]
        answer = client.post(
            f"/api/v1/items/{item_id}/answers",
            {"kind": "main", "text": "Исходный текст."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        ).json()

        results = self._run_pair(
            [
                (
                    patch_as,
                    self.token,
                    f"/api/v1/answers/{answer['id']}",
                    {"text": "Правка во время submit."},
                    new_key(),
                ),
                (
                    post_as,
                    self.token,
                    f"/api/v1/answers/{answer['id']}/submit",
                    {},
                    new_key(),
                ),
            ]
        )
        codes = sorted(result[0] for result in results)
        self.assertIn(codes, ([200, 202], [202, 409]))
        stored = Answer.objects.get(pk=answer["id"])
        self.assertEqual(stored.state, "submitted")
        if codes == [200, 202]:
            self.assertEqual(stored.transcript, "Правка во время submit.")
        else:
            self.assertEqual(stored.transcript, "Исходный текст.")

    def test_login_and_account_deletion_are_serialized(self):
        client = APIClient()
        email = "race-delete@example.com"
        register_user(client, email=email)
        tokens = login_user(client, email)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        accept_consent(client)

        results = self._run_pair(
            [
                (login_as, email, PASSWORD),
                (delete_as, tokens["access"], "/api/v1/me", new_key()),
            ]
        )
        self.assertEqual(results[1][0], 202)
        self.assertIn(results[0], (200, 401))
        self.assertFalse(
            User.objects.filter(email=email, is_active=True).exists()
        )
        self.assertFalse(
            DeviceSession.objects.filter(
                user__email=email, revoked_at__isnull=True
            ).exists()
        )

    def _clarification_fixture(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token}")
        interview = create_interview(
            client, self.catalog, mode="interview", question_count=1
        ).json()
        item_id = interview["items"][0]["id"]
        main = client.post(
            f"/api/v1/items/{item_id}/answers",
            {"kind": "main", "text": "Основной ответ."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        ).json()
        self.assertEqual(
            client.post(
                f"/api/v1/answers/{main['id']}/submit",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY=new_key(),
            ).status_code,
            202,
        )
        InterviewItem.objects.filter(pk=item_id).update(
            state="awaiting_clarification", clarification="Уточните?"
        )
        Interview.objects.filter(pk=interview["id"]).update(clarifications_used=1)
        clarification = client.post(
            f"/api/v1/items/{item_id}/answers",
            {"kind": "clarification", "text": "Черновик уточнения."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        ).json()
        return interview, item_id, main, clarification

    def test_clarification_refusal_and_submit_race(self):
        interview, item_id, main, clarification = self._clarification_fixture()
        results = self._run_pair(
            [
                (
                    post_as,
                    self.token,
                    f"/api/v1/items/{item_id}/skip",
                    {},
                    new_key(),
                ),
                (
                    post_as,
                    self.token,
                    f"/api/v1/answers/{clarification['id']}/submit",
                    {},
                    new_key(),
                ),
            ]
        )
        codes = sorted(result[0] for result in results)
        self.assertIn(codes, ([200, 409], [202, 409]))
        self.assertEqual(codes.count(409), 1)

        interview_db = Interview.objects.get(pk=interview["id"])
        item = InterviewItem.objects.get(pk=item_id)
        self.assertEqual(interview_db.state, "active")
        self.assertEqual(item.state, "evaluation_pending")
        self.assertEqual(interview_db.clarifications_used, 1)
        evaluation_jobs = Job.objects.filter(
            answer__item_id=item_id, stage="evaluation"
        )
        self.assertEqual(evaluation_jobs.count(), 1)
        if codes == [200, 202]:
            # skip не мог выиграть вместе с submit; такого исхода нет.
            self.fail(f"неожиданный исход гонки: {codes}")
        if codes == [200, 409]:
            self.assertEqual(item.clarification_declined_at is not None, True)
            self.assertEqual(
                Answer.objects.get(pk=clarification["id"]).state, "cancelled"
            )
            self.assertEqual(str(evaluation_jobs.first().answer_id), main["id"])
        else:  # [202, 409] — submit уточнения выиграл
            self.assertEqual(item.clarification_declined_at, None)
            self.assertEqual(
                Answer.objects.get(pk=clarification["id"]).state, "submitted"
            )
            self.assertEqual(
                str(evaluation_jobs.first().answer_id), clarification["id"]
            )

    def test_clarification_refusal_and_finish_race(self):
        interview, item_id, main, clarification = self._clarification_fixture()
        results = self._run_pair(
            [
                (
                    post_as,
                    self.token,
                    f"/api/v1/items/{item_id}/skip",
                    {},
                    new_key(),
                ),
                (
                    post_as,
                    self.token,
                    f"/api/v1/interviews/{interview['id']}/finish",
                    {},
                    new_key(),
                ),
            ]
        )
        skip_code, finish_code = results[0][0], results[1][0]
        self.assertEqual(sorted((skip_code, finish_code)), [200, 409])
        interview_db = Interview.objects.get(pk=interview["id"])
        item = InterviewItem.objects.get(pk=item_id)
        evaluation_jobs = Job.objects.filter(
            answer__item_id=item_id, stage="evaluation"
        )
        self.assertEqual(interview_db.clarifications_used, 1)
        if skip_code == 200:  # skip выиграл, finish получил 409
            self.assertEqual(finish_code, 409)
            self.assertEqual(interview_db.state, "active")
            self.assertEqual(item.state, "evaluation_pending")
            self.assertEqual(evaluation_jobs.count(), 1)
            self.assertIsNotNone(item.clarification_declined_at)
        else:  # finish выиграл, skip получил 409
            self.assertEqual(skip_code, 409)
            self.assertEqual(finish_code, 200)
            self.assertEqual(interview_db.state, "cancelled")
            self.assertEqual(evaluation_jobs.count(), 0)
            self.assertEqual(
                Answer.objects.get(pk=clarification["id"]).state, "cancelled"
            )

    def test_concurrent_refresh_of_same_token_rotates_once(self):
        results = self._run_pair(
            [
                (refresh_as, self.refresh),
                (refresh_as, self.refresh),
            ]
        )
        self.assertEqual(sorted(results), [200, 401])
        # Старый refresh больше не действует после единственной ротации.
        self.assertEqual(refresh_as(self.refresh), 401)

    def test_concurrent_refresh_and_logout_have_one_winner(self):
        results = self._run_pair(
            [
                (refresh_as, self.refresh),
                (logout_as, self.token, self.refresh),
            ]
        )
        self.assertEqual(sum(code in (200, 204) for code in results), 1)
        self.assertIn(401, results)

    def test_refresh_expiry_during_lock_wait_is_401(self):
        client = APIClient()
        email = "refresh-lock@example.com"
        register_user(client, email=email)
        tokens = login_user(client, email)
        user = User.objects.get(email=email)
        session = DeviceSession.objects.get(user=user)
        started = threading.Event()

        import apps.accounts.services as account_services

        original = account_services.lock_user

        def mark_started(user_id):
            started.set()
            return original(user_id)

        pool = ThreadPoolExecutor(max_workers=1)
        try:
            with patch(
                "apps.accounts.services.lock_user", side_effect=mark_started
            ):
                with transaction.atomic():
                    User.objects.select_for_update().get(pk=user.pk)
                    future = pool.submit(refresh_as, tokens["refresh"])
                    self.assertTrue(started.wait(5), "refresh не дошёл до блокировки")
                    time.sleep(0.1)
                    DeviceSession.objects.filter(pk=session.pk).update(
                        expires_at=timezone.now() - timedelta(seconds=1)
                    )
            result = future.result(timeout=10)
        finally:
            pool.shutdown(wait=True)
        self.assertEqual(result, 401)
