"""P5: классификация ошибок SDK GigaChat и отсутствие скрытых повторов."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import gigachat.exceptions as sdk
from django.test import SimpleTestCase

from apps.evaluation.llm.config import GigaChatConfig
from apps.evaluation.llm.errors import (
    LLMAuthError,
    LLMClaimLost,
    LLMConfigError,
    LLMInvalidRequestError,
    LLMRefusalError,
    LLMSchemaError,
    LLMTransientError,
)
from apps.evaluation.llm.gigachat import ChatMessage, GigaChatProvider
from apps.evaluation.llm.token import AccessToken

CA = Path(__file__).resolve().parents[1] / "certs" / "russian_trusted_root_ca.pem"


def config() -> GigaChatConfig:
    return GigaChatConfig(
        credentials="secret",
        ca_bundle=str(CA),
        timeout_seconds=1,
    )


class FakeTokenManager:
    def __init__(self, exc: BaseException | None = None) -> None:
        self.invalidated = False
        self.calls = 0
        self.exc = exc

    def get_token(self, reserve):
        self.calls += 1
        if self.exc is not None:
            raise self.exc
        return AccessToken(access_token="fixed-token", expires_at_ms=9_999_999_999_999)

    def invalidate(self) -> None:
        self.invalidated = True


class FakeClient:
    def __init__(self, *, exc=None, response=None) -> None:
        self.exc = exc
        self.response = response
        self.closed = False
        self.chat_calls = 0

    def chat(self, chat):
        self.chat_calls += 1
        if self.exc is not None:
            raise self.exc
        return self.response

    def close(self):
        self.closed = True


def response(*, content="{}", finish_reason="stop", choices=True):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason=finish_reason,
                message=SimpleNamespace(content=content),
            )
        ]
        if choices
        else [],
        model="GigaChat-3-Ultra:test",
        usage=None,
    )


class ProviderTests(SimpleTestCase):
    def make_provider(self, client, token_manager, *, observer=None):
        provider = GigaChatProvider(
            config(), token_manager=token_manager, http_observer=observer
        )
        patcher = patch("apps.evaluation.llm.gigachat.GigaChat", return_value=client)
        patcher.start()
        self.addCleanup(patcher.stop)
        return provider

    def generate(self, provider):
        return provider.generate(
            [ChatMessage(role="user", content="x")],
            schema={"type": "object"},
            on_oauth_attempt=lambda: None,
        )

    def test_constructor_disables_hidden_retries_and_internal_auth(self):
        client = FakeClient(response=response())
        manager = FakeTokenManager()
        provider = GigaChatProvider(config(), token_manager=manager)
        with patch("apps.evaluation.llm.gigachat.GigaChat", return_value=client) as sdk_class:
            self.generate(provider)
        kwargs = sdk_class.call_args.kwargs
        self.assertEqual(kwargs["access_token"], "fixed-token")
        self.assertEqual(kwargs["credentials"], "")
        self.assertEqual(kwargs["max_retries"], 0)
        self.assertEqual(kwargs["retry_on_status_codes"], ())
        self.assertEqual(client.chat_calls, 1)

    def test_429_maps_to_transient_with_retry_after(self):
        exc = sdk.RateLimitError(
            "https://api.giga.chat/v1/chat/completions",
            429,
            b"",
            httpx.Headers({"retry-after": "7"}),
        )
        client = FakeClient(exc=exc)
        provider = self.make_provider(client, FakeTokenManager())
        with self.assertRaises(LLMTransientError) as raised:
            self.generate(provider)
        self.assertEqual(raised.exception.retry_after, 7.0)
        self.assertTrue(raised.exception.retryable)

    def test_5xx_network_and_timeout_are_transient(self):
        cases = [
            sdk.ServerError(
                "https://api.giga.chat/v1/chat/completions",
                503,
                b"",
                httpx.Headers(),
            ),
            httpx.ConnectError("connection failed"),
            httpx.ReadTimeout("timeout"),
        ]
        for exc in cases:
            with self.subTest(exc=type(exc).__name__):
                client = FakeClient(exc=exc)
                provider = self.make_provider(client, FakeTokenManager())
                with self.assertRaises(LLMTransientError):
                    self.generate(provider)

    def test_401_invalidates_token_and_is_not_retried(self):
        exc = sdk.AuthenticationError(
            "https://api.giga.chat/v1/chat/completions", 401, b"", httpx.Headers()
        )
        client = FakeClient(exc=exc)
        manager = FakeTokenManager()
        provider = self.make_provider(client, manager)
        with self.assertRaises(LLMAuthError):
            self.generate(provider)
        self.assertTrue(manager.invalidated)
        self.assertEqual(client.chat_calls, 1)

    def test_403_is_auth_failure(self):
        exc = sdk.ForbiddenError(
            "https://api.giga.chat/v1/chat/completions", 403, b"", httpx.Headers()
        )
        provider = self.make_provider(FakeClient(exc=exc), FakeTokenManager())
        with self.assertRaises(LLMAuthError):
            self.generate(provider)

    def test_400_404_422_are_not_retried(self):
        for status in (400, 404, 422):
            with self.subTest(status=status):
                exc = sdk.ResponseError(
                    "https://api.giga.chat/v1/chat/completions",
                    status,
                    b"",
                    httpx.Headers(),
                )
                provider = self.make_provider(FakeClient(exc=exc), FakeTokenManager())
                with self.assertRaises(LLMInvalidRequestError):
                    self.generate(provider)

    def test_blacklist_is_refusal(self):
        provider = self.make_provider(
            FakeClient(response=response(finish_reason="blacklist")),
            FakeTokenManager(),
        )
        with self.assertRaises(LLMRefusalError):
            self.generate(provider)

    def test_length_and_error_finish_reasons_go_to_schema_path(self):
        for reason in ("length", "error"):
            with self.subTest(reason=reason):
                provider = self.make_provider(
                    FakeClient(response=response(finish_reason=reason)),
                    FakeTokenManager(),
                )
                with self.assertRaises(LLMSchemaError):
                    self.generate(provider)

    def test_empty_choices_or_content_is_schema_error(self):
        for payload in (response(choices=False), response(content="")):
            with self.subTest(payload=payload):
                provider = self.make_provider(
                    FakeClient(response=payload), FakeTokenManager()
                )
                with self.assertRaises(LLMSchemaError):
                    self.generate(provider)

    def test_success_returns_content_and_usage(self):
        provider = self.make_provider(
            FakeClient(response=response(content='{"ok": true}')),
            FakeTokenManager(),
        )
        result = self.generate(provider)
        self.assertEqual(result.content, '{"ok": true}')
        self.assertEqual(result.model, "GigaChat-3-Ultra:test")
        self.assertEqual(result.finish_reason, "stop")

    def test_generation_callback_runs_after_oauth_and_before_chat(self):
        client = FakeClient(response=response())
        manager = FakeTokenManager()
        provider = self.make_provider(client, manager)
        seen = []
        result = provider.generate(
            [ChatMessage(role="user", content="x")],
            schema={"type": "object"},
            on_oauth_attempt=lambda: None,
            on_generation_attempt=lambda: seen.append(client.chat_calls),
        )
        self.assertEqual(seen, [0])
        self.assertEqual(client.chat_calls, 1)
        self.assertEqual(manager.calls, 1)
        self.assertEqual(result.finish_reason, "stop")

    def test_generation_callback_failure_prevents_chat(self):
        client = FakeClient(response=response())
        provider = self.make_provider(client, FakeTokenManager())

        def deny():
            raise LLMClaimLost("claim lost")

        with self.assertRaises(LLMClaimLost):
            provider.generate(
                [ChatMessage(role="user", content="x")],
                schema={"type": "object"},
                on_oauth_attempt=lambda: None,
                on_generation_attempt=deny,
            )
        self.assertEqual(client.chat_calls, 0)

    def test_oauth_failure_prevents_generation_callback(self):
        client = FakeClient(response=response())
        manager = FakeTokenManager(exc=LLMTransientError("oauth down"))
        provider = self.make_provider(client, manager)
        seen = []
        with self.assertRaises(LLMTransientError):
            provider.generate(
                [ChatMessage(role="user", content="x")],
                schema={"type": "object"},
                on_oauth_attempt=lambda: None,
                on_generation_attempt=lambda: seen.append(1),
            )
        self.assertEqual(seen, [])
        self.assertEqual(client.chat_calls, 0)

    def test_missing_ca_prevents_generation_callback(self):
        client = FakeClient(response=response())
        broken = GigaChatConfig(
            credentials="secret",
            ca_bundle="/missing/ca.pem",
            timeout_seconds=1,
        )
        provider = GigaChatProvider(broken, token_manager=FakeTokenManager())
        seen = []
        with patch("apps.evaluation.llm.gigachat.GigaChat", return_value=client):
            with self.assertRaises(LLMConfigError):
                provider.generate(
                    [ChatMessage(role="user", content="x")],
                    schema={"type": "object"},
                    on_oauth_attempt=lambda: None,
                    on_generation_attempt=lambda: seen.append(1),
                )
        self.assertEqual(seen, [])
        self.assertEqual(client.chat_calls, 0)
