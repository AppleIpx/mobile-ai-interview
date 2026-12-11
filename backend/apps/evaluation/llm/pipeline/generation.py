"""Вызов модели, проверка ответа и бюджеты повторов."""

from __future__ import annotations

import random
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db import transaction

from apps.common.db_clock import database_now
from apps.evaluation.llm.errors import (
    LLMAuthError,
    LLMBudgetExhausted,
    LLMClaimLost,
    LLMConfigError,
    LLMError,
    LLMInputError,
    LLMInvalidRequestError,
    LLMOAuthBudgetExhausted,
    LLMRefusalError,
    LLMRetryAfterTooLong,
    LLMSchemaError,
    LLMTransientError,
)
from apps.evaluation.llm.factory import get_provider
from apps.evaluation.llm.schemas import (
    extract_json_object,
)
from apps.interviews import worker
from apps.interviews.audio.errors import safe_error
from apps.interviews.models import (
    JobState,
)

from .outcomes import (
    SERVICE_UNAVAILABLE,
    UNAUTHENTICATED,
    _fail,
    _stale_or_deadline_failure,
)


def _map_failure(error: LLMError) -> tuple[str, str, str]:
    if isinstance(error, LLMAuthError):
        return "LLM_UNAUTHORIZED", UNAUTHENTICATED, "GigaChat отклонил доступ"
    if isinstance(error, LLMRefusalError):
        return "LLM_REFUSAL", SERVICE_UNAVAILABLE, "Модель отказалась оценивать ответ"
    if isinstance(error, LLMSchemaError):
        return (
            "LLM_SCHEMA_INVALID",
            SERVICE_UNAVAILABLE,
            "Модель вернула некорректный ответ",
        )
    if isinstance(error, LLMRetryAfterTooLong):
        return (
            "LLM_RETRY_AFTER_TOO_LONG",
            SERVICE_UNAVAILABLE,
            "Оценивание временно недоступно",
        )
    if isinstance(error, LLMInvalidRequestError):
        return "LLM_REQUEST_REJECTED", SERVICE_UNAVAILABLE, "Оценивание недоступно"
    if isinstance(error, LLMConfigError):
        return "LLM_CONFIG", SERVICE_UNAVAILABLE, "Оценивание не настроено"
    if isinstance(error, LLMInputError):
        return "LLM_INPUT_INVALID", SERVICE_UNAVAILABLE, "Ответ не может быть оценён"
    if isinstance(error, LLMOAuthBudgetExhausted):
        return (
            "LLM_OAUTH_EXHAUSTED",
            SERVICE_UNAVAILABLE,
            "Оценивание временно недоступно",
        )
    if isinstance(error, LLMBudgetExhausted):
        return "LLM_BUDGET_EXHAUSTED", SERVICE_UNAVAILABLE, "Исчерпан лимит оценивания"
    return "LLM_ERROR", SERVICE_UNAVAILABLE, "Оценивание временно недоступно"


def _reserve_generation(claim: worker.Claim) -> int:
    count = worker.reserve_llm_generation_attempt(
        claim.job_id, claim.token, claim.generation
    )
    if count is not None:
        return count
    if not worker.heartbeat(claim.job_id, claim.token, claim.generation):
        raise LLMClaimLost("Claim потерян")
    raise LLMBudgetExhausted("Исчерпан бюджет generation")


def _reserve_oauth(claim: worker.Claim) -> None:
    count = worker.reserve_oauth_attempt(claim.job_id, claim.token, claim.generation)
    if count is not None:
        return
    if not worker.heartbeat(claim.job_id, claim.token, claim.generation):
        raise LLMClaimLost("Claim потерян")
    raise LLMOAuthBudgetExhausted("Исчерпан бюджет OAuth")


def _retry_delay(attempts: int, retry_after: float | None) -> float:
    return max(float(2 ** (attempts - 1)) + random.random() * 0.5, retry_after or 0.0)


def _schedule_retry(
    claim: worker.Claim, attempts: int, error: LLMTransientError
) -> str:
    with transaction.atomic():
        interview, item, answers, job = worker.lock_chain_with_answers(claim.job_id)
        now = database_now()
        if (
            job is None
            or not worker._claim_matches(job, claim.token, claim.generation, now)
            or interview is None
            or interview.generation != job.generation
        ):
            return _stale_or_deadline_failure(claim, interview, item, answers, job, now)
        retry_after = error.retry_after
        delay = _retry_delay(attempts, retry_after)
        deadline = job.deadline or claim.deadline
        too_long = (
            retry_after is not None
            and retry_after > settings.LLM_MAX_RETRY_AFTER_SECONDS
        ) or delay > settings.LLM_MAX_RETRY_AFTER_SECONDS
        when = now + timedelta(seconds=delay)
        if too_long or when >= deadline:
            worker.apply_llm_failure(
                interview,
                item,
                answers.get(job.answer.kind),
                job,
                "LLM_RETRY_AFTER_TOO_LONG" if too_long else "LLM_DEADLINE_EXCEEDED",
                safe_error(SERVICE_UNAVAILABLE, "Оценивание временно недоступно"),
            )
            return "failed"
        job.state = JobState.PENDING
        job.claim_token = None
        job.claim_expires_at = None
        job.next_attempt_at = when
        job.error_code = "LLM_RETRY_SCHEDULED"
        job.save(
            update_fields=[
                "state",
                "claim_token",
                "claim_expires_at",
                "next_attempt_at",
                "error_code",
                "updated_at",
            ],
            clock_at=now,
        )
        from apps.interviews.outbox import enqueue

        enqueue(job, available_at=when)
        return "retry"


def _handle_transient(
    claim: worker.Claim, attempts: int, error: LLMTransientError
) -> str:
    if error.retry_after is not None and (
        error.retry_after > settings.LLM_MAX_RETRY_AFTER_SECONDS
    ):
        return _fail(
            claim,
            "LLM_RETRY_AFTER_TOO_LONG",
            SERVICE_UNAVAILABLE,
            "Оценивание временно недоступно",
        )
    if attempts >= settings.LLM_MAX_GENERATION_ATTEMPTS:
        return _fail(
            claim,
            "LLM_RETRY_EXHAUSTED",
            SERVICE_UNAVAILABLE,
            "Исчерпан лимит оценивания",
        )
    return _schedule_retry(claim, attempts, error)


def _schema_outcome(decision_stage: bool, schema_errors: list[str]):
    return (
        ("schema_fallback" if decision_stage else "schema_failed"),
        list(schema_errors),
        None,
    )


def _run_generation_loop(
    claim: worker.Claim,
    *,
    provider,
    build_messages,
    schema: dict[str, Any],
    validator,
    decision_stage: bool,
) -> tuple[str, Any, Any] | str:
    """Общий цикл generation/schema-retry. Возвращает итоговый статус."""
    heartbeat_thread = worker.HeartbeatThread(claim)
    heartbeat_thread.start()
    schema_errors: list[str] | None = None
    try:
        while True:
            try:
                messages = build_messages(schema_errors)
            except LLMError as exc:
                code, public_code, message = _map_failure(exc)
                return _fail(claim, code, public_code, message)

            # Резервируем generation-бюджет только в момент, когда OAuth и
            # конфигурация уже успешны и провайдер готов отправить HTTP.
            reservation: dict[str, int | None] = {"attempts": None}

            def reserve_generation() -> None:
                reservation["attempts"] = _reserve_generation(claim)

            result = None
            try:
                result = provider.generate(
                    messages,
                    schema=schema,
                    on_oauth_attempt=lambda: _reserve_oauth(claim),
                    on_generation_attempt=reserve_generation,
                )
            except LLMClaimLost:
                return "lease_lost"
            except LLMOAuthBudgetExhausted:
                return _fail(
                    claim,
                    "LLM_OAUTH_EXHAUSTED",
                    SERVICE_UNAVAILABLE,
                    "Оценивание временно недоступно",
                )
            except LLMBudgetExhausted:
                if schema_errors is not None:
                    return _schema_outcome(decision_stage, schema_errors)
                return _fail(
                    claim,
                    "LLM_RETRY_EXHAUSTED",
                    SERVICE_UNAVAILABLE,
                    "Исчерпан лимит оценивания",
                )
            except LLMSchemaError as exc:
                # finish_reason=length/error или пустой ответ: schema-путь.
                schema_errors = exc.schema_errors or ["invalid_schema"]
            except LLMTransientError as exc:
                if heartbeat_thread.lost.is_set():
                    return "lease_lost"
                if reservation["attempts"] is None:
                    # OAuth исчерпал свои попытки до generation HTTP.
                    return _fail(
                        claim,
                        "LLM_OAUTH_EXHAUSTED",
                        SERVICE_UNAVAILABLE,
                        "Оценивание временно недоступно",
                    )
                return _handle_transient(claim, reservation["attempts"], exc)
            except LLMRetryAfterTooLong:
                return _fail(
                    claim,
                    "LLM_RETRY_AFTER_TOO_LONG",
                    SERVICE_UNAVAILABLE,
                    "Оценивание временно недоступно",
                )
            except LLMError as exc:
                if heartbeat_thread.lost.is_set():
                    return "lease_lost"
                code, public_code, message = _map_failure(exc)
                return _fail(claim, code, public_code, message)
            except Exception:  # noqa: BLE001 - провайдер не должен ломать worker
                return _fail(
                    claim,
                    "LLM_ERROR",
                    SERVICE_UNAVAILABLE,
                    "Оценивание временно недоступно",
                )

            if result is not None:
                if heartbeat_thread.lost.is_set():
                    return "lease_lost"
                try:
                    payload = extract_json_object(result.content)
                    normalized = validator(payload)
                except LLMSchemaError as exc:
                    schema_errors = exc.schema_errors or ["invalid_schema"]
                else:
                    return "ok", normalized, result

            if (
                worker.reserve_schema_retry(claim.job_id, claim.token, claim.generation)
                is None
            ):
                if heartbeat_thread.lost.is_set():
                    return "lease_lost"
                return _schema_outcome(decision_stage, schema_errors or [])
    finally:
        heartbeat_thread.stop()


def _provider_or_fail(claim: worker.Claim):
    try:
        return get_provider()
    except LLMError as exc:
        code, public_code, message = _map_failure(exc)
        return _fail(claim, code, public_code, message)
    except Exception:  # noqa: BLE001 - битая фабрика не должна ронять worker
        return _fail(
            claim, "LLM_CONFIG", SERVICE_UNAVAILABLE, "Оценивание не настроено"
        )


def _split_outcome(outcome):
    """Разделить результат цикла на статус и успешный payload."""
    if isinstance(outcome, str):
        return outcome, None, None
    status, normalized, result = outcome
    return status, normalized, result
