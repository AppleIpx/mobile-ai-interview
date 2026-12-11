"""Сверка runtime-ответов P2 с docs/openapi.json (эквивалент JSON Schema)."""

from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.request
import uuid

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from redis import Redis
from rest_framework.test import APIClient

from apps.evaluation.models import Evaluation
from apps.evaluation.scoring import validate_payload
from apps.interviews.models import Answer, InterviewItem, ItemState, Job
from tests.openapi_support import OpenAPIValidator
from tests.support import (
    CONSENT_VERSION,
    accept_consent,
    create_interview,
    login_user,
    make_catalog,
    new_key,
    register_user,
)


class ContractSchemaTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.validator = OpenAPIValidator()

    def setUp(self):
        self.catalog = make_catalog(questions=5)
        self.client = APIClient()
        self.email, _ = register_user(self.client)
        self.tokens = login_user(self.client, self.email)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {self.tokens['access']}"
        )
        accept_consent(self.client)

    def assert_schema(self, response, schema_name):
        self.assertEqual(
            response.headers.get("Content-Type"),
            "application/json",
            f"unexpected content type for {response.status_code}",
        )
        try:
            self.validator.validate_named(response.json(), schema_name)
        except AssertionError as exc:
            self.fail(f"{schema_name}: {exc}")

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.content)
        self.assert_schema(response, "Error")
        self.assertEqual(response.json()["error"]["code"], code)

    def add_evaluation(self, item_id):
        payload = {
            "criteria": [
                {"id": "correctness", "level": 2, "evidence": "e"},
                {"id": "completeness", "level": 1, "evidence": "e"},
                {"id": "principles", "level": 0, "evidence": "e"},
                {"id": "terminology", "level": 1, "evidence": "e"},
            ]
        }
        normalized = validate_payload(payload)
        Evaluation.objects.create(
            item_id=item_id,
            score=normalized["score"],
            status="completed",
            raw=normalized,
        )
        InterviewItem.objects.filter(pk=item_id).update(state=ItemState.EVALUATED)

    def test_full_flow_matches_openapi(self):
        register_client = APIClient()
        email, registered = register_user(register_client)
        self.assert_schema(registered, "UserEnvelope")

        logged_in = register_client.post(
            "/api/v1/auth/login",
            {"email": email, "password": "TestPass12345"},
            format="json",
        )
        self.assert_schema(logged_in, "TokenPair")
        token = logged_in.json()["access"]
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

        self.assert_schema(client.get("/api/v1/me"), "Me")
        consent = client.post(
            "/api/v1/consents",
            {"version": CONSENT_VERSION},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assert_schema(consent, "ConsentReceipt")
        self.assert_schema(
            client.get("/api/v1/catalog?level=junior"), "Catalog"
        )

        created = create_interview(client, self.catalog, mode="training")
        self.assert_schema(created, "Interview")
        interview = created.json()
        self.assert_schema(
            client.get("/api/v1/interviews"), "InterviewPage"
        )
        self.assert_schema(
            client.get("/api/v1/interviews/active"), "Interview"
        )
        self.assert_schema(
            client.get(f"/api/v1/interviews/{interview['id']}"), "Interview"
        )

        item_id = interview["items"][0]["id"]
        answer = client.post(
            f"/api/v1/items/{item_id}/answers",
            {"kind": "main", "text": "Текстовый ответ."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assert_schema(answer, "Answer")
        answer_id = answer.json()["id"]
        patched = client.patch(
            f"/api/v1/answers/{answer_id}",
            {"text": "Исправленный ответ."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assert_schema(patched, "Answer")

        submitted = client.post(
            f"/api/v1/answers/{answer_id}/submit",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assert_schema(submitted, "ActionResult")
        self.assertEqual(submitted.json()["item_state"], "evaluation_pending")

        finish_blocked = client.post(
            f"/api/v1/interviews/{interview['id']}/finish",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assert_error(finish_blocked, 409, "STATE_CONFLICT")

        Answer.objects.filter(pk=answer_id).update(state="failed")
        InterviewItem.objects.filter(pk=item_id).update(state=ItemState.FAILED)
        failed_job = Job.objects.filter(answer_id=answer_id).first()
        Job.objects.filter(pk=failed_job.pk).update(state="failed")
        Answer.objects.filter(pk=answer_id).update(error_job=failed_job)
        retried = client.post(
            f"/api/v1/answers/{answer_id}/retry",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assert_schema(retried, "ActionResult")

        self.add_evaluation(item_id)
        finished = client.post(
            f"/api/v1/interviews/{interview['id']}/finish",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assert_schema(finished, "Interview")
        self.assertEqual(finished.json()["state"], "completed")

        self.assert_schema(client.get("/api/v1/statistics"), "Statistics")

        second = create_interview(client, self.catalog, mode="training").json()
        conflict = create_interview(client, self.catalog, mode="training")
        self.assert_error(conflict, 409, "ACTIVE_INTERVIEW")

        audio = client.post(
            f"/api/v1/items/{second['items'][0]['id']}/answers",
            {
                "kind": "main",
                "file": SimpleUploadedFile(
                    "a.wav", b"RIFF\x00\x00\x00\x00WAVE", content_type="audio/wav"
                ),
            },
            format="multipart",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assert_error(audio, 400, "INVALID_INPUT")

        skipped = client.post(
            f"/api/v1/items/{second['items'][0]['id']}/skip",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assert_schema(skipped, "Interview")

        # Ошибки контракта
        self.assert_error(
            APIClient().get("/api/v1/me"), 401, "UNAUTHENTICATED"
        )
        self.assert_error(
            client.get(f"/api/v1/interviews/{uuid.uuid4()}"),
            404,
            "NOT_FOUND",
        )
        self.assert_error(
            client.post(
                "/api/v1/interviews",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY=new_key(),
            ),
            400,
            "INVALID_INPUT",
        )


class OperationContractTests(TestCase):
    """Проверяет именно операцию OpenAPI, статус, заголовки и тело."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.validator = OpenAPIValidator()

    def setUp(self):
        self.catalog = make_catalog(questions=5)
        self.client = APIClient()
        self.email, _ = register_user(self.client)
        self.tokens = login_user(self.client, self.email)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {self.tokens['access']}"
        )
        accept_consent(self.client)

    def assert_operation(self, response, path, method):
        try:
            self.validator.validate_operation_response(response, path, method)
        except AssertionError as exc:
            self.fail(str(exc))
        header = response.headers.get("X-Request-ID")
        self.assertIsNotNone(header)
        uuid.UUID(header)

    def test_operations_status_headers_and_bodies(self):
        register_client = APIClient()
        email, registered = register_user(register_client)
        self.assert_operation(registered, "/auth/register", "post")

        logged_in = register_client.post(
            "/api/v1/auth/login",
            {"email": email, "password": "TestPass12345"},
            format="json",
        )
        self.assert_operation(logged_in, "/auth/login", "post")

        wrong = register_client.post(
            "/api/v1/auth/login",
            {"email": email, "password": "WrongPass12345"},
            format="json",
        )
        self.assert_operation(wrong, "/auth/login", "post")

        self.assert_operation(self.client.get("/api/v1/me"), "/me", "get")
        consent = self.client.post(
            "/api/v1/consents",
            {"version": CONSENT_VERSION},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assert_operation(consent, "/consents", "post")
        self.assert_operation(
            self.client.get("/api/v1/catalog?level=junior"), "/catalog", "get"
        )

        created = create_interview(self.client, self.catalog, mode="training")
        self.assert_operation(created, "/interviews", "post")
        interview = created.json()
        self.assert_operation(
            self.client.get("/api/v1/interviews"), "/interviews", "get"
        )
        self.assert_operation(
            self.client.get("/api/v1/interviews/active"),
            "/interviews/active",
            "get",
        )
        self.assert_operation(
            self.client.get(f"/api/v1/interviews/{interview['id']}"),
            "/interviews/{id}",
            "get",
        )

        item_id = interview["items"][0]["id"]
        answer = self.client.post(
            f"/api/v1/items/{item_id}/answers",
            {"kind": "main", "text": "Текстовый ответ."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assert_operation(answer, "/items/{id}/answers", "post")
        answer_id = answer.json()["id"]
        patched = self.client.patch(
            f"/api/v1/answers/{answer_id}",
            {"text": "Исправленный ответ."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assert_operation(patched, "/answers/{id}", "patch")
        self.assert_operation(
            self.client.get(f"/api/v1/answers/{answer_id}"), "/answers/{id}", "get"
        )
        submitted = self.client.post(
            f"/api/v1/answers/{answer_id}/submit",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assert_operation(submitted, "/answers/{id}/submit", "post")

        blocked = self.client.post(
            f"/api/v1/interviews/{interview['id']}/finish",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assert_operation(blocked, "/interviews/{id}/finish", "post")
        self.assertEqual(blocked.status_code, 409)

        Answer.objects.filter(pk=answer_id).update(state="failed")
        InterviewItem.objects.filter(pk=item_id).update(state=ItemState.FAILED)
        failed_job = Job.objects.filter(answer_id=answer_id).first()
        Job.objects.filter(pk=failed_job.pk).update(state="failed")
        Answer.objects.filter(pk=answer_id).update(error_job=failed_job)
        retried = self.client.post(
            f"/api/v1/answers/{answer_id}/retry",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assert_operation(retried, "/answers/{id}/retry", "post")

        self.add_evaluation(item_id)
        finished = self.client.post(
            f"/api/v1/interviews/{interview['id']}/finish",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assert_operation(finished, "/interviews/{id}/finish", "post")
        self.assert_operation(
            self.client.get("/api/v1/statistics"), "/statistics", "get"
        )

        missing = APIClient().get("/api/v1/me")
        self.assert_operation(missing, "/me", "get")
        not_found = self.client.get(f"/api/v1/interviews/{uuid.uuid4()}")
        self.assert_operation(not_found, "/interviews/{id}", "get")
        invalid = self.client.post(
            "/api/v1/interviews",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assert_operation(invalid, "/interviews", "post")

    def add_evaluation(self, item_id):
        payload = {
            "criteria": [
                {"id": "correctness", "level": 2, "evidence": "e"},
                {"id": "completeness", "level": 1, "evidence": "e"},
                {"id": "principles", "level": 0, "evidence": "e"},
                {"id": "terminology", "level": 1, "evidence": "e"},
            ]
        }
        normalized = validate_payload(payload)
        Evaluation.objects.create(
            item_id=item_id,
            score=normalized["score"],
            status="completed",
            raw=normalized,
        )
        InterviewItem.objects.filter(pk=item_id).update(state=ItemState.EVALUATED)


class ProxySurfaceTests(TestCase):
    """HTTP-порт публикует только health; nginx отдаёт JSON 413; HTTPS 429."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.validator = OpenAPIValidator()

    def setUp(self):
        self.base = os.environ.get("TEST_PROXY_URL")
        self.tls_base = os.environ.get("TEST_PROXY_TLS_URL")
        self.tls_ca = os.environ.get("TEST_TLS_CA")
        if not self.base:
            self.skipTest("TEST_PROXY_URL не задан (тест вне test Compose)")
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({})
        )
        if self.tls_base and self.tls_ca:
            context = ssl.create_default_context(cafile=self.tls_ca)
            self.tls_opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({}),
                urllib.request.HTTPSHandler(context=context),
            )
        else:
            self.tls_opener = None

    def _get(self, path):
        return self.opener.open(self.base + path, timeout=10)

    def _post_tls_login(self, email, password):
        request = urllib.request.Request(
            self.tls_base + "/api/v1/auth/login",
            data=json.dumps({"email": email, "password": password}).encode(),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        return self.tls_opener.open(request, timeout=10)

    def _clear_rate_limit_keys(self):
        client = Redis(
            host=settings.REDIS_HOST,
            port=settings.REDIS_PORT,
            password=settings.REDIS_PASSWORD,
            db=settings.REDIS_DB,
        )
        try:
            keys = list(
                client.scan_iter(f"{settings.RATE_LIMIT_KEY_PREFIX}:*")
            )
            if keys:
                client.delete(*keys)
        finally:
            client.close()

    def test_http_exposes_only_health(self):
        health = self._get("/health/live")
        self.assertEqual(health.status, 200)
        with self.assertRaises(urllib.error.HTTPError) as blocked:
            self._get("/api/v1/me")
        self.assertEqual(blocked.exception.code, 404)

    def test_nginx_413_is_contract_json(self):
        body = b"x" * (22 * 1024 * 1024)
        request = urllib.request.Request(
            self.base + "/api/v1/auth/login",
            data=body,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.opener.open(request, timeout=30)
        self.assertEqual(caught.exception.code, 413)
        payload = json.loads(caught.exception.read())
        self.assertEqual(payload["error"]["code"], "FILE_TOO_LARGE")
        uuid.UUID(payload["error"]["request_id"])
        self.assertEqual(
            caught.exception.headers.get_content_type(), "application/json"
        )

    def test_https_proxy_returns_contract_429_with_retry_after(self):
        if self.tls_opener is None:
            self.skipTest("TEST_PROXY_TLS_URL/TEST_TLS_CA не заданы")
        self._clear_rate_limit_keys()
        email = "proxy-rate-limit@example.com"
        for _ in range(5):
            with self.assertRaises(urllib.error.HTTPError) as failed:
                self._post_tls_login(email, "WrongPass12345")
            self.assertEqual(failed.exception.code, 401)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self._post_tls_login(email, "WrongPass12345")
        self.assertEqual(caught.exception.code, 429)
        retry_after = caught.exception.headers.get("Retry-After")
        self.assertIsNotNone(retry_after)
        self.assertGreaterEqual(int(retry_after), 1)
        payload = json.loads(caught.exception.read())
        self.assertEqual(payload["error"]["code"], "RATE_LIMITED")
        uuid.UUID(payload["error"]["request_id"])

        class _Response:
            status_code = 429
            headers = caught.exception.headers

            @staticmethod
            def json():
                return payload

        self.validator.validate_operation_response(
            _Response(), "/auth/login", "post"
        )
