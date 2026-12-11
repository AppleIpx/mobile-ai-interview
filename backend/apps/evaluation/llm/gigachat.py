"""Синхронный адаптер GigaChat SDK 0.2.4 с внешним OAuth и без скрытых retry.

Клиент SDK создаётся с готовым ``access_token`` и пустыми credentials, поэтому
SDK не выполняет собственный OAuth и не повторяет generation на 401. Все
физические вызовы учитывает pipeline, а SDK получает ``max_retries=0``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

import httpx
import pydantic
from gigachat import GigaChat
from gigachat import exceptions as sdk
from gigachat.models import Chat, Messages, MessagesRole

from apps.evaluation.llm.config import GigaChatConfig
from apps.evaluation.llm.errors import (
    LLMAuthError,
    LLMError,
    LLMInvalidRequestError,
    LLMRefusalError,
    LLMSchemaError,
    LLMTransientError,
)
from apps.evaluation.llm.token import GigaChatTokenManager, parse_retry_after

JsonObject = dict[str, Any]


@dataclass(frozen=True)
class GenerationResult:
    content: str
    finish_reason: str
    model: str
    usage: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ChatMessage:
    role: str
    content: str


_ROLE_MAP = {
    "system": MessagesRole.SYSTEM,
    "user": MessagesRole.USER,
    "assistant": MessagesRole.ASSISTANT,
}


class GigaChatProvider:
    """Один generation HTTP на вызов ``generate``; OAuth выполняет менеджер."""

    def __init__(
        self,
        config: GigaChatConfig,
        *,
        token_manager: GigaChatTokenManager | None = None,
        http_observer: Callable[..., None] | None = None,
    ) -> None:
        self._config = config
        self._token_manager = token_manager or GigaChatTokenManager(config)
        self._http_observer = http_observer

    @property
    def model(self) -> str:
        return self._config.model

    def close(self) -> None:
        """Клиент SDK создаётся на запрос и закрывается в ``generate``."""

    def generate(
        self,
        messages: list[ChatMessage],
        *,
        schema: JsonObject,
        on_oauth_attempt,
        on_generation_attempt=None,
        max_tokens: int | None = None,
        temperature: float = 0.0001,
    ) -> GenerationResult:
        token = self._token_manager.get_token(on_oauth_attempt)
        client = GigaChat(
            base_url=self._config.base_url,
            auth_url=self._config.auth_url,
            credentials="",
            user="",
            password="",
            scope=self._config.scope,
            access_token=token.access_token,
            model=self._config.model,
            ssl_context=self._config.ssl_context(),
            # Пустые значения не дают env-настройкам SDK вернуть скрытый CA/OAuth.
            ca_bundle_file="",
            cert_file="",
            key_file="",
            verify_ssl_certs=True,
            timeout=self._config.timeout_seconds,
            max_retries=0,
            retry_on_status_codes=(),
        )
        try:
            if self._http_observer is not None:
                client._client.event_hooks["request"].append(self._http_observer)
            chat = Chat(
                model=self._config.model,
                messages=[
                    Messages(
                        role=_ROLE_MAP.get(message.role, MessagesRole.USER),
                        content=message.content,
                    )
                    for message in messages
                ],
                temperature=temperature,
                max_tokens=max_tokens or self._config.max_output_tokens,
                response_format={
                    "type": "json_schema",
                    "schema": schema,
                    "strict": True,
                },
            )
            # Резервирование generation-бюджета выполняется только после
            # успешного OAuth/config и непосредственно перед HTTP-запросом.
            if on_generation_attempt is not None:
                on_generation_attempt()
            response = client.chat(chat)
        except sdk.AuthenticationError as exc:
            self._token_manager.invalidate()
            raise LLMAuthError("GigaChat отклонил access token") from exc
        except sdk.ForbiddenError as exc:
            self._token_manager.invalidate()
            raise LLMAuthError("GigaChat запретил доступ") from exc
        except sdk.RateLimitError as exc:
            raise LLMTransientError(
                "GigaChat ограничил частоту",
                retry_after=parse_retry_after(exc.headers),
            ) from exc
        except sdk.ServerError as exc:
            raise LLMTransientError(
                "GigaChat временно недоступен",
                retry_after=parse_retry_after(exc.headers),
            ) from exc
        except httpx.TimeoutException as exc:
            raise LLMTransientError("GigaChat: таймаут") from exc
        except httpx.TransportError as exc:
            raise LLMTransientError("GigaChat: сеть недоступна") from exc
        except sdk.ResponseError as exc:
            if exc.status_code in (400, 404, 422):
                raise LLMInvalidRequestError("GigaChat отверг запрос") from exc
            raise LLMError("GigaChat вернул ошибку") from exc
        except pydantic.ValidationError as exc:
            raise LLMSchemaError("GigaChat вернул невалидную структуру") from exc
        except LLMError:
            raise
        except Exception as exc:  # noqa: BLE001 - без тела и заголовков
            raise LLMError("GigaChat: непредвиденная ошибка") from exc
        finally:
            client.close()

        choices = getattr(response, "choices", None) or []
        if not choices:
            raise LLMSchemaError("GigaChat не вернул choices")
        choice = choices[0]
        finish_reason = choice.finish_reason or "stop"
        if finish_reason == "blacklist":
            raise LLMRefusalError("GigaChat отказался отвечать")
        if finish_reason in ("length", "error"):
            raise LLMSchemaError(
                "GigaChat не завершил структурированный ответ",
                schema_errors=[f"finish_reason={finish_reason}"],
            )
        content = choice.message.content if choice.message is not None else None
        if not isinstance(content, str) or not content.strip():
            raise LLMSchemaError("GigaChat вернул пустой ответ")
        usage = {}
        if getattr(response, "usage", None) is not None:
            try:
                usage = response.usage.model_dump(mode="json")
            except Exception:  # noqa: BLE001 - usage не обязателен
                usage = {}
        return GenerationResult(
            content=content,
            finish_reason=finish_reason,
            model=getattr(response, "model", None) or self._config.model,
            usage=usage,
        )
