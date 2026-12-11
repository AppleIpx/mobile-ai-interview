"""Изоляция владельцев: чужие интервью, вопросы, ответы и списки."""

from __future__ import annotations

import uuid

from django.test import TestCase
from rest_framework.test import APIClient

from tests.support import (
    accept_consent,
    create_interview,
    login_user,
    make_catalog,
    new_key,
    register_user,
)


class OwnerIsolationTests(TestCase):
    def setUp(self):
        self.catalog = make_catalog()

        self.client1 = APIClient()
        email1, _ = register_user(self.client1, name="Owner One")
        tokens1 = login_user(self.client1, email1)
        self.client1.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens1['access']}")
        accept_consent(self.client1)
        interview = create_interview(self.client1, self.catalog).json()
        self.interview_id = interview["id"]
        self.item_id = interview["items"][0]["id"]
        answer = self.client1.post(
            f"/api/v1/items/{self.item_id}/answers",
            {"kind": "main", "text": "Ответ первого пользователя."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        ).json()
        self.answer_id = answer["id"]

        self.client2 = APIClient()
        email2, _ = register_user(self.client2, name="Owner Two")
        tokens2 = login_user(self.client2, email2)
        self.client2.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens2['access']}")
        accept_consent(self.client2)

    def assert_not_found(self, response):
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "NOT_FOUND")

    def test_foreign_interview_detail_and_active_are_404(self):
        self.assert_not_found(
            self.client2.get(f"/api/v1/interviews/{self.interview_id}")
        )
        self.assert_not_found(self.client2.get("/api/v1/interviews/active"))
        self.assert_not_found(
            self.client2.get(f"/api/v1/interviews/{uuid.uuid4()}")
        )

    def test_foreign_item_answers_and_skip_are_404(self):
        self.assert_not_found(
            self.client2.post(
                f"/api/v1/items/{self.item_id}/answers",
                {"kind": "main", "text": "Чужой ответ."},
                format="json",
                HTTP_IDEMPOTENCY_KEY=new_key(),
            )
        )
        self.assert_not_found(
            self.client2.post(
                f"/api/v1/items/{self.item_id}/skip",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY=new_key(),
            )
        )

    def test_foreign_answer_read_patch_submit_retry_are_404(self):
        self.assert_not_found(
            self.client2.get(f"/api/v1/answers/{self.answer_id}")
        )
        self.assert_not_found(
            self.client2.patch(
                f"/api/v1/answers/{self.answer_id}",
                {"text": "Чужая правка."},
                format="json",
                HTTP_IDEMPOTENCY_KEY=new_key(),
            )
        )
        self.assert_not_found(
            self.client2.post(
                f"/api/v1/answers/{self.answer_id}/submit",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY=new_key(),
            )
        )
        self.assert_not_found(
            self.client2.post(
                f"/api/v1/answers/{self.answer_id}/retry",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY=new_key(),
            )
        )

    def test_lists_do_not_leak_between_users(self):
        own = self.client1.get("/api/v1/interviews").json()
        foreign = self.client2.get("/api/v1/interviews").json()
        self.assertEqual([item["id"] for item in own["items"]], [self.interview_id])
        self.assertEqual(foreign["items"], [])
        self.assertIsNone(foreign["next_cursor"])

    def test_statistics_are_owner_scoped(self):
        own = self.client1.get("/api/v1/statistics")
        foreign = self.client2.get("/api/v1/statistics")
        self.assertEqual(own.status_code, 200)
        self.assertEqual(foreign.status_code, 200)
        self.assertEqual(foreign.json()["completed_interviews"], 0)
        self.assertEqual(foreign.json()["series"], [])
        self.assertEqual(foreign.json()["topics"], [])
        self.assertEqual(foreign.json()["technologies"], [])

    def test_audio_delete_is_owner_specific(self):
        first = self.client1.delete(
            "/api/v1/me/audio", HTTP_IDEMPOTENCY_KEY=new_key()
        )
        second = self.client2.delete(
            "/api/v1/me/audio", HTTP_IDEMPOTENCY_KEY=new_key()
        )
        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 202)
