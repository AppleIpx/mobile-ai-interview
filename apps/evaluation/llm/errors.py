"""Типизированные ошибки LLM-слоя без тел ответов, заголовков и секретов."""

from __future__ import annotations


class LLMError(Exception):
    """Базовая ошибка стадии LLM.

    ``retryable`` описывает транспортную природу сбоя, а не решение о повторе:
    бюджет и схему решает pipeline. ``retry_after`` — секунды из Retry-After.
    """

    code = "LLM_ERROR"
    retryable = False

    def __init__(
        self,
        message: str = "LLM недоступен",
        *,
        retry_after: float | None = None,
        schema_errors: list[str] | None = None,
    ) -> None:
        super().__init__(message)
        self.safe_message = message
        self.retry_after = retry_after
        self.schema_errors = list(schema_errors or [])


class LLMTransientError(LLMError):
    """429/5xx/network/timeout: безопасно повторить в пределах бюджета."""

    code = "LLM_UNAVAILABLE"
    retryable = True


class LLMAuthError(LLMError):
    """401/403 провайдера: OAuth-кеш инвалидируется, цикл не повторяется."""

    code = "LLM_UNAUTHENTICATED"


class LLMBudgetExhausted(LLMError):
    """Физический бюджет стадии исчерпан до сетевого запроса."""

    code = "LLM_BUDGET_EXHAUSTED"


class LLMOAuthBudgetExhausted(LLMBudgetExhausted):
    code = "LLM_OAUTH_EXHAUSTED"


class LLMSchemaError(LLMError):
    """Ответ модели не соответствует контракту; допустим один schema-retry."""

    code = "LLM_SCHEMA_INVALID"


class LLMRefusalError(LLMError):
    """Модель отказалась отвечать (blacklist); балл не подставляется."""

    code = "LLM_REFUSAL"


class LLMConfigError(LLMError):
    """Некорректная конфигурация провайдера; сеть не вызывается."""

    code = "LLM_CONFIG"


class LLMInputError(LLMError):
    """Входные данные стадии непригодны; сеть не вызывается."""

    code = "LLM_INPUT_INVALID"


class LLMInvalidRequestError(LLMError):
    """Провайдер отверг сам запрос (400/404/422); повтор не помогает."""

    code = "LLM_REQUEST_REJECTED"


class LLMRetryAfterTooLong(LLMError):
    """Retry-After/backoff выходит за 30 с или deadline: ждать нельзя."""

    code = "LLM_RETRY_AFTER_TOO_LONG"


class LLMClaimLost(LLMError):
    """Claim/lease/generation потеряны во время блокирующего вызова."""

    code = "LLM_CLAIM_LOST"
