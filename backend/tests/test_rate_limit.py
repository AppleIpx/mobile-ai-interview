"""Атомарные лимиты login: Redis, 429, Retry-After и отсутствие email в ключах."""

from __future__ import annotations

from unittest.mock import patch

from django.conf import settings
from django.test import TestCase, override_settings
from redis import Redis
from rest_framework.test import APIClient

from tests.openapi_support import OpenAPIValidator
from tests.support import PASSWORD, register_user

IP_ONE = "203.0.113.10"
IP_TWO = "203.0.113.11"


def _redis_available() -> bool:
    client = Redis(
        host=settings.REDIS_HOST,
        port=settings.REDIS_PORT,
        password=settings.REDIS_PASSWORD,
        db=settings.REDIS_DB,
        socket_connect_timeout=1,
        socket_timeout=1,
    )
    try:
        return bool(client.ping())
    except Exception:
        return False
    finally:
        client.close()


def clear_rate_limit_keys() -> None:
    client = Redis(
        host=settings.REDIS_HOST,
        port=settings.REDIS_PORT,
        password=settings.REDIS_PASSWORD,
        db=settings.REDIS_DB,
    )
    try:
        keys = list(client.scan_iter(f"{settings.RATE_LIMIT_KEY_PREFIX}:*"))
        if keys:
            client.delete(*keys)
    finally:
        client.close()


@override_settings(
    RATE_LIMIT_ENABLED=True,
    LOGIN_FAILURE_LIMIT=5,
    LOGIN_REQUEST_LIMIT=30,
    LOGIN_RATE_WINDOW_SECONDS=900,
)
class LoginRateLimitTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.validator = OpenAPIValidator()

    def setUp(self):
        if not _redis_available():
            self.skipTest("Redis недоступен для теста rate limiting")
        clear_rate_limit_keys()
        self.email, _ = register_user(APIClient(), email="ratelimit@example.com")
        self.client = APIClient()

    def login(self, password: str = PASSWORD, ip: str = IP_ONE, email: str | None = None):
        return self.client.post(
            "/api/v1/auth/login",
            {"email": email or self.email, "password": password},
            format="json",
            REMOTE_ADDR=ip,
        )

    def assert_rate_limited(self, response):
        self.assertEqual(response.status_code, 429, response.content)
        body = response.json()
        self.assertEqual(body["error"]["code"], "RATE_LIMITED")
        self.assertIn("request_id", body["error"])
        self.assertIn("Retry-After", response.headers)
        self.assertGreaterEqual(int(response.headers["Retry-After"]), 1)
        self.validator.validate_operation_response(
            response, "/auth/login", "post"
        )

    def test_sixth_failed_login_is_429(self):
        for _ in range(5):
            failed = self.login("WrongPass12345")
            self.assertEqual(failed.status_code, 401)
        blocked = self.login("WrongPass12345")
        self.assert_rate_limited(blocked)

        # Даже верный пароль не проходит, пока окно не истекло.
        still_blocked = self.login(PASSWORD)
        self.assert_rate_limited(still_blocked)

    def test_request_limit_per_ip_is_30(self):
        for _ in range(30):
            allowed = self.login(PASSWORD)
            self.assertEqual(allowed.status_code, 200, allowed.content)
        blocked = self.login(PASSWORD)
        self.assert_rate_limited(blocked)

    def test_request_limit_is_checked_before_payload_validation(self):
        for _ in range(30):
            self.assertEqual(self.login(PASSWORD).status_code, 200)
        invalid = self.client.post(
            "/api/v1/auth/login",
            {"email": "not-an-email"},
            format="json",
            REMOTE_ADDR=IP_ONE,
        )
        self.assert_rate_limited(invalid)

    def test_successful_login_refunds_failure_slot(self):
        for _ in range(4):
            self.assertEqual(self.login("WrongPass12345").status_code, 401)
        self.assertEqual(self.login(PASSWORD).status_code, 200)
        # После возврата слота пятая неудача ещё допустима, шестая — 429.
        self.assertEqual(self.login("WrongPass12345").status_code, 401)
        self.assert_rate_limited(self.login("WrongPass12345"))

    def test_failure_key_is_pair_email_and_ip(self):
        for _ in range(5):
            self.assertEqual(self.login("WrongPass12345").status_code, 401)
        # Другой IP — отдельная пара, лимит не исчерпан.
        other_ip = self.login(PASSWORD, ip=IP_TWO)
        self.assertEqual(other_ip.status_code, 200)
        # Тот же IP, другой email — тоже отдельная пара.
        other_email = "other-ratelimit@example.com"
        register_user(APIClient(), email=other_email)
        self.assertEqual(
            self.login(PASSWORD, email=other_email).status_code, 200
        )

    def test_redis_keys_do_not_contain_email(self):
        self.login("WrongPass12345")
        client = Redis(
            host=settings.REDIS_HOST,
            port=settings.REDIS_PORT,
            password=settings.REDIS_PASSWORD,
            db=settings.REDIS_DB,
        )
        try:
            keys = [key.decode() for key in client.scan_iter(
                f"{settings.RATE_LIMIT_KEY_PREFIX}:*"
            )]
        finally:
            client.close()
        self.assertTrue(keys)
        joined = "\n".join(keys).lower()
        self.assertNotIn(self.email.lower(), joined)

    def test_redis_unavailable_closes_login_with_503(self):
        with patch(
            "apps.common.rate_limit._client", side_effect=RuntimeError("down")
        ):
            response = self.login(PASSWORD)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "SERVICE_UNAVAILABLE")
