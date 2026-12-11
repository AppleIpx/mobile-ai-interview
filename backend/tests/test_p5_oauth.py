"""P5: OAuth-кеш, refresh, бюджеты, Retry-After и обязательный TLS."""

from __future__ import annotations

import os
import ssl
import time
import logging
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from unittest.mock import patch

import httpx
from django.test import SimpleTestCase

from apps.evaluation.llm import token as token_module
from apps.evaluation.llm.config import GigaChatConfig
from apps.evaluation.llm.errors import (
    LLMAuthError,
    LLMBudgetExhausted,
    LLMConfigError,
    LLMRetryAfterTooLong,
    LLMTransientError,
)
from apps.evaluation.llm.token import GigaChatTokenManager

CA = Path(__file__).resolve().parents[1] / "certs" / "russian_trusted_root_ca.pem"
SECRET = "secret-credentials-value"


def config(**overrides) -> GigaChatConfig:
    values = dict(
        credentials=SECRET,
        scope="GIGACHAT_API_PERS",
        model="GigaChat-3-Ultra",
        base_url="https://api.giga.chat/v1",
        auth_url="https://ngw.devices.sberbank.ru:9443/api/v2/oauth",
        ca_bundle=str(CA),
        timeout_seconds=1,
        token_expiry_buffer_seconds=30,
        max_oauth_attempts=2,
        max_retry_after_seconds=30,
    )
    values.update(overrides)
    return GigaChatConfig(**values)


def token_response(expires_in_ms: int = 3_600_000) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "access_token": "access-token-value",
            "expires_at": int(time.time() * 1000) + expires_in_ms,
        },
    )


class TokenManagerTests(SimpleTestCase):
    def setUp(self):
        token_module.CACHE.clear()
        self.calls: list[httpx.Request] = []

    def manager(self, handler, **overrides):
        transport = httpx.MockTransport(handler)
        return GigaChatTokenManager(config(**overrides), transport=transport)

    def test_reuses_cached_token_until_expiry(self):
        def handler(request):
            self.calls.append(request)
            return token_response()

        manager = self.manager(handler)
        reservations = []

        def reserve():
            reservations.append(1)

        first = manager.get_token(reserve)
        second = manager.get_token(reserve)
        self.assertEqual(first.access_token, second.access_token)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(reservations), 1)
        request = self.calls[0]
        self.assertEqual(
            request.headers["authorization"], f"Basic {SECRET}"
        )
        self.assertEqual(request.headers["content-type"], "application/x-www-form-urlencoded")
        self.assertIn("rquid", {key.lower() for key in request.headers})
        self.assertEqual(request.content, b"scope=GIGACHAT_API_PERS")

    def test_refreshes_when_inside_expiry_buffer(self):
        responses = [token_response(5_000), token_response(3_600_000)]
        self.calls = []

        def handler(request):
            self.calls.append(request)
            return responses.pop(0)

        manager = self.manager(handler)
        manager.get_token(lambda: None)
        manager.get_token(lambda: None)
        self.assertEqual(len(self.calls), 2)

    def test_retries_5xx_once_with_reservation_before_each_call(self):
        self.calls = []
        slept = []

        def handler(request):
            self.calls.append(request)
            return httpx.Response(503)

        manager = self.manager(handler)
        manager._sleep = lambda seconds: slept.append(seconds)
        reservations = []
        with self.assertRaises(LLMTransientError):
            manager.get_token(lambda: reservations.append(1))
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len(reservations), 2)
        self.assertEqual(len(slept), 1)
        self.assertGreaterEqual(slept[0], 1)

    def test_auth_failure_is_not_retried(self):
        self.calls = []

        def handler(request):
            self.calls.append(request)
            return httpx.Response(401)

        manager = self.manager(handler)
        with self.assertRaises(LLMAuthError):
            manager.get_token(lambda: None)
        self.assertEqual(len(self.calls), 1)

    def test_malformed_oauth_response_is_config_error(self):
        def handler(request):
            return httpx.Response(200, json={"access_token": "x"})

        manager = self.manager(handler)
        with self.assertRaises(LLMConfigError):
            manager.get_token(lambda: None)

    def test_missing_ca_fails_without_network(self):
        self.calls = []

        def handler(request):
            self.calls.append(request)
            return token_response()

        manager = self.manager(handler, ca_bundle="/missing/ca.pem")
        with self.assertRaises(LLMConfigError):
            manager.get_token(lambda: None)
        self.assertEqual(self.calls, [])

    def test_budget_is_reserved_before_network(self):
        self.calls = []

        def handler(request):
            self.calls.append(request)
            return token_response()

        manager = self.manager(handler)

        def deny():
            raise LLMBudgetExhausted("нет бюджета")

        with self.assertRaises(LLMBudgetExhausted):
            manager.get_token(deny)
        self.assertEqual(self.calls, [])

    def test_retry_after_http_date_is_honored(self):
        self.calls = []
        slept = []
        when = format_datetime(
            datetime.now(timezone.utc) + timedelta(seconds=2), usegmt=True
        )
        responses = [
            httpx.Response(429, headers={"Retry-After": when}),
            token_response(),
        ]

        def handler(request):
            self.calls.append(request)
            return responses.pop(0)

        manager = self.manager(handler)
        manager._sleep = lambda seconds: slept.append(seconds)
        manager.get_token(lambda: None)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len(slept), 1)
        self.assertGreaterEqual(slept[0], 1.0)

    def test_retry_after_too_long_fails_without_second_request(self):
        self.calls = []

        def handler(request):
            self.calls.append(request)
            return httpx.Response(429, headers={"Retry-After": "120"})

        manager = self.manager(handler)
        manager._sleep = lambda seconds: self.fail("не должен ждать")
        with self.assertRaises(LLMRetryAfterTooLong):
            manager.get_token(lambda: None)
        self.assertEqual(len(self.calls), 1)

    def test_tls_context_is_strict(self):
        context = config().ssl_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    def test_secrets_are_not_logged(self):
        with self.assertLogs(level=logging.DEBUG) as captured:
            def handler(request):
                return token_response()

            manager = self.manager(handler)
            manager.get_token(lambda: None)
        text = "\n".join(captured.output)
        self.assertNotIn(SECRET, text)
        self.assertNotIn("access-token-value", text)

    def test_cache_key_separates_credentials(self):
        def handler(request):
            return token_response()

        first = self.manager(handler)
        second = GigaChatTokenManager(
            config(credentials="another-secret"), transport=httpx.MockTransport(handler)
        )
        self.assertNotEqual(first.key, second.key)


class SdkHiddenAuthTests(SimpleTestCase):
    def test_access_token_disables_env_credentials_and_retries(self):
        """SDK не должен выполнять скрытый OAuth/retry при наличии env credentials."""
        from gigachat import GigaChat

        with patch.dict(
            os.environ,
            {
                "GIGACHAT_CREDENTIALS": SECRET,
                "GIGACHAT_USER": "user",
                "GIGACHAT_PASSWORD": "password",
            },
        ):
            client = GigaChat(
                base_url="https://api.giga.chat/v1",
                auth_url="https://ngw.devices.sberbank.ru:9443/api/v2/oauth",
                credentials="",
                user="",
                password="",
                scope="GIGACHAT_API_PERS",
                access_token="fixed-access-token",
                model="GigaChat-3-Ultra",
                timeout=1,
                max_retries=0,
                retry_on_status_codes=(),
            )
        try:
            self.assertFalse(client._use_auth)
            self.assertEqual(client._settings.max_retries, 0)
            self.assertEqual(client.token, "fixed-access-token")
        finally:
            client.close()
