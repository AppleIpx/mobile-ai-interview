"""Сценарии уточнения и оценки фонового задания."""

from __future__ import annotations

from django.conf import settings

from apps.evaluation.llm import prompts
from apps.evaluation.llm.errors import (
    LLMError,
)
from apps.evaluation.llm.schemas import (
    decision_response_schema,
    evaluation_response_schema,
    validate_decision_payload,
    validate_evaluation_payload,
    validate_snapshot_rubric,
)
from apps.interviews import worker
from apps.interviews.models import (
    Job,
    JobStage,
    Mode,
)

from .generation import (
    _map_failure,
    _provider_or_fail,
    _run_generation_loop,
    _split_outcome,
)
from .inputs import _decision_inputs, _evaluation_inputs, _load_context
from .outcomes import (
    CONSENT_REQUIRED,
    SERVICE_UNAVAILABLE,
    _commit_decision,
    _commit_decision_fallback,
    _commit_evaluation,
    _fail,
    _has_consent,
)


def _execute_decision(claim: worker.Claim) -> str:
    ctx = _load_context(claim, JobStage.DECISION)
    if ctx is None:
        return "not_claimed"
    if ctx.interview.mode != Mode.INTERVIEW:
        return _fail(
            claim, "LLM_INVALID_STAGE", SERVICE_UNAVAILABLE, "Оценивание недоступно"
        )
    if not _has_consent(ctx.interview):
        return _fail(
            claim, CONSENT_REQUIRED, CONSENT_REQUIRED, "Требуется актуальное согласие"
        )
    try:
        validate_snapshot_rubric(ctx.item.snapshot.get("rubric"))
        main_text, clarification_text = _decision_inputs(ctx.item)
        build_messages = lambda errors: prompts.build_decision_messages(
            ctx.item.snapshot,
            main_text,
            clarification_text,
            max_chars=settings.LLM_MAX_PROMPT_CHARS,
            schema_errors=errors,
        )
    except LLMError as exc:
        code, public_code, message = _map_failure(exc)
        return _fail(claim, code, public_code, message)

    provider = _provider_or_fail(claim)
    if isinstance(provider, str):
        return provider
    try:
        outcome = _run_generation_loop(
            claim,
            provider=provider,
            build_messages=build_messages,
            schema=decision_response_schema(),
            validator=validate_decision_payload,
            decision_stage=True,
        )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()
    if outcome is None:
        return "not_claimed"
    status, normalized, result = _split_outcome(outcome)
    if status == "schema_fallback":
        _s, schema_errors, _r = outcome
        return _commit_decision_fallback(
            claim,
            model=getattr(provider, "model", "") or "",
            prompt_version=prompts.DECISION_PROMPT_VERSION,
            schema_errors=list(schema_errors or []),
        )
    if status in ("schema_failed", "schema_fallback"):
        return _fail(
            claim,
            "LLM_SCHEMA_INVALID",
            SERVICE_UNAVAILABLE,
            "Модель вернула некорректный ответ",
        )
    if status != "ok":
        return status
    committed = _commit_decision(
        claim,
        normalized,
        model=result.model,
        prompt_version=prompts.DECISION_PROMPT_VERSION,
    )
    if committed == "consent":
        return _fail(
            claim, CONSENT_REQUIRED, CONSENT_REQUIRED, "Требуется актуальное согласие"
        )
    return committed


def _execute_evaluation(claim: worker.Claim) -> str:
    ctx = _load_context(claim, JobStage.EVALUATION)
    if ctx is None:
        return "not_claimed"
    if ctx.interview.mode not in (Mode.INTERVIEW, Mode.TRAINING):
        return _fail(
            claim, "LLM_INVALID_STAGE", SERVICE_UNAVAILABLE, "Оценивание недоступно"
        )
    if not _has_consent(ctx.interview):
        return _fail(
            claim, CONSENT_REQUIRED, CONSENT_REQUIRED, "Требуется актуальное согласие"
        )
    try:
        validate_snapshot_rubric(ctx.item.snapshot.get("rubric"))
        main_text, clarification_text = _evaluation_inputs(ctx.item)
        build_messages = lambda errors: prompts.build_evaluation_messages(
            ctx.item.snapshot,
            main_text,
            clarification_text,
            max_chars=settings.LLM_MAX_PROMPT_CHARS,
            schema_errors=errors,
        )
    except LLMError as exc:
        code, public_code, message = _map_failure(exc)
        return _fail(claim, code, public_code, message)

    provider = _provider_or_fail(claim)
    if isinstance(provider, str):
        return provider
    try:
        outcome = _run_generation_loop(
            claim,
            provider=provider,
            build_messages=build_messages,
            schema=evaluation_response_schema(),
            validator=validate_evaluation_payload,
            decision_stage=False,
        )
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()
    status, normalized, result = _split_outcome(outcome)
    if status in ("schema_failed", "schema_fallback"):
        return _fail(
            claim,
            "LLM_SCHEMA_INVALID",
            SERVICE_UNAVAILABLE,
            "Модель вернула некорректный ответ",
        )
    if status != "ok":
        return status
    committed = _commit_evaluation(
        claim,
        normalized,
        model=result.model,
        prompt_version=prompts.EVALUATION_PROMPT_VERSION,
    )
    if committed == "consent":
        return _fail(
            claim, CONSENT_REQUIRED, CONSENT_REQUIRED, "Требуется актуальное согласие"
        )
    return committed


def run_llm_job(job_id, generation, *, now=None) -> str:
    """Claim и выполнить decision/evaluation job; duplicate-safe."""
    claim = worker.claim_job(job_id, generation, now=now)
    if claim is None:
        return "not_claimed"
    stage = Job.objects.filter(pk=job_id).values_list("stage", flat=True).first()
    if stage == JobStage.DECISION:
        return _execute_decision(claim)
    if stage == JobStage.EVALUATION:
        return _execute_evaluation(claim)
    return "not_claimed"
