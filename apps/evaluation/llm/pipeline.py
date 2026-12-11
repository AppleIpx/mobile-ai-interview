"""Доменные обработчики decision/evaluation на общем P4 worker-механизме.

Внешний HTTP выполняется только после claim и резервирования физической
попытки; commit проверяет generation, claim token, lease, consent и состояние
item/answer. Модель не может задать score/points/эталон.
"""

from __future__ import annotations

import random
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db import transaction

from apps.accounts.models import Consent
from apps.common.db_clock import database_now
from apps.evaluation.llm import prompts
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
    decision_response_schema,
    evaluation_response_schema,
    extract_json_object,
    validate_decision_payload,
    validate_evaluation_payload,
    validate_snapshot_rubric,
)
from apps.evaluation.models import Evaluation
from apps.interviews import worker
from apps.interviews.audio.errors import safe_error
from apps.interviews.models import (
    AnswerKind,
    AnswerState,
    Interview,
    InterviewItem,
    ItemState,
    Job,
    JobStage,
    JobState,
    Mode,
)
from apps.interviews.services import create_job, maybe_finalize

SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
UNAUTHENTICATED = "UNAUTHENTICATED"
CONSENT_REQUIRED = "CONSENT_REQUIRED"


class _StageContext:
    def __init__(self, job: Job, answer, item: InterviewItem, interview: Interview):
        self.job = job
        self.answer = answer
        self.item = item
        self.interview = interview


def _has_consent(interview: Interview) -> bool:
    return Consent.objects.filter(
        user_id=interview.owner_id, version=settings.CONSENT_VERSION
    ).exists()


def _load_context(claim: worker.Claim, stage: str) -> _StageContext | None:
    job = (
        Job.objects.select_related("answer__item__interview__owner")
        .filter(pk=claim.job_id)
        .first()
    )
    if job is None or job.stage != stage:
        return None
    return _StageContext(job, job.answer, job.answer.item, job.answer.item.interview)


def _rubric_version(snapshot: dict[str, Any]) -> str:
    revision = snapshot.get("revision")
    return f"revision-{revision}" if revision is not None else "revision-unknown"


def _complete_job(job: Job, *, error_code: str = "") -> None:
    job.state = JobState.COMPLETED
    job.claim_token = None
    job.claim_expires_at = None
    job.next_attempt_at = None
    job.error_code = error_code[:40]
    job.save(
        update_fields=[
            "state",
            "claim_token",
            "claim_expires_at",
            "next_attempt_at",
            "error_code",
            "updated_at",
        ]
    )


def _stale_or_deadline_failure(claim, interview, item, answers, job, now) -> str:
    """Fail an owned claim whose processing deadline passed, else report stale.

    This worker may still own the row (token/generation/state) even though the
    lease or processing deadline already expired. Such a job must fail
    terminally with the stage contract instead of staying ``PROCESSING`` for
    recovery. A genuinely stale claim (another worker/token) is left untouched.
    """
    if (
        worker._owns_claim(job, claim.token, claim.generation)
        and interview is not None
        and interview.generation == job.generation
        and worker.deadline_expired(job, now)
    ):
        worker.apply_llm_failure(
            interview,
            item,
            answers.get(job.answer.kind),
            job,
            "LLM_DEADLINE_EXCEEDED",
            safe_error(SERVICE_UNAVAILABLE, "Истекло время оценивания"),
        )
        return "failed"
    return "stale"


def _fail(claim: worker.Claim, job_code: str, public_code: str, message: str) -> str:
    with transaction.atomic():
        interview, item, answers, job = worker.lock_chain_with_answers(claim.job_id)
        # Read the clock after the lock: waiting for it must not extend a claim.
        now = database_now()
        if (
            job is None
            or not worker._claim_matches(job, claim.token, claim.generation, now)
            or interview is None
            or interview.generation != job.generation
        ):
            return _stale_or_deadline_failure(
                claim, interview, item, answers, job, now
            )
        worker.apply_llm_failure(
            interview, item, answers.get(job.answer.kind), job, job_code, safe_error(public_code, message)
        )
        return "failed"


def _map_failure(error: LLMError) -> tuple[str, str, str]:
    if isinstance(error, LLMAuthError):
        return "LLM_UNAUTHORIZED", UNAUTHENTICATED, "GigaChat отклонил доступ"
    if isinstance(error, LLMRefusalError):
        return "LLM_REFUSAL", SERVICE_UNAVAILABLE, "Модель отказалась оценивать ответ"
    if isinstance(error, LLMSchemaError):
        return "LLM_SCHEMA_INVALID", SERVICE_UNAVAILABLE, "Модель вернула некорректный ответ"
    if isinstance(error, LLMRetryAfterTooLong):
        return "LLM_RETRY_AFTER_TOO_LONG", SERVICE_UNAVAILABLE, "Оценивание временно недоступно"
    if isinstance(error, LLMInvalidRequestError):
        return "LLM_REQUEST_REJECTED", SERVICE_UNAVAILABLE, "Оценивание недоступно"
    if isinstance(error, LLMConfigError):
        return "LLM_CONFIG", SERVICE_UNAVAILABLE, "Оценивание не настроено"
    if isinstance(error, LLMInputError):
        return "LLM_INPUT_INVALID", SERVICE_UNAVAILABLE, "Ответ не может быть оценён"
    if isinstance(error, LLMOAuthBudgetExhausted):
        return "LLM_OAUTH_EXHAUSTED", SERVICE_UNAVAILABLE, "Оценивание временно недоступно"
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
            return _stale_or_deadline_failure(
                claim, interview, item, answers, job, now
            )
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
            ], clock_at=now
        )
        from apps.interviews.outbox import enqueue

        enqueue(job, available_at=when)
        return "retry"


def _answer_text(answer) -> str | None:
    if answer is None:
        return None
    text = answer.transcript or ""
    return text if text.strip() else None


def _collect_answers(item: InterviewItem) -> dict:
    from apps.interviews.models import Answer

    return {answer.kind: answer for answer in Answer.objects.filter(item=item)}


def _evaluation_inputs(item: InterviewItem) -> tuple[str, str | None]:
    answers = _collect_answers(item)
    main = answers.get(AnswerKind.MAIN)
    clarification = answers.get(AnswerKind.CLARIFICATION)
    main_text = _answer_text(main)
    if main_text is None:
        raise LLMInputError("Основной ответ отсутствует")
    clarification_text = None
    if (
        clarification is not None
        and clarification.state == AnswerState.SUBMITTED
        and clarification.transcript
    ):
        clarification_text = clarification.transcript
    return main_text, clarification_text


def _decision_inputs(item: InterviewItem) -> tuple[str, str | None]:
    answers = _collect_answers(item)
    main = answers.get(AnswerKind.MAIN)
    main_text = _answer_text(main)
    if main_text is None:
        raise LLMInputError("Основной ответ отсутствует")
    clarification = answers.get(AnswerKind.CLARIFICATION)
    clarification_text = None
    if clarification is not None and clarification.state == AnswerState.SUBMITTED:
        clarification_text = clarification.transcript or None
    return main_text, clarification_text


def _commit_decision(
    claim: worker.Claim,
    decision: dict[str, Any],
    *,
    model: str,
    prompt_version: str,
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
            return _stale_or_deadline_failure(
                claim, interview, item, answers, job, now
            )
        if (
            job.stage != JobStage.DECISION
            or item is None
            or item.state != ItemState.DECISION_PENDING
        ):
            return "stale"
        answer = answers.get(AnswerKind.MAIN)
        if answer is None or answer.state != AnswerState.SUBMITTED:
            return "stale"
        if not _has_consent(interview):
            return "consent"

        evidence = {
            "need_clarification": decision["need_clarification"],
            "criterion_id": decision["criterion_id"],
            "uncertainty": decision["uncertainty"],
            "question": decision["question"],
            "model": model,
            "prompt_version": prompt_version,
            "created_at": now.isoformat(),
            "clarification_created": False,
            "fallback": False,
        }
        if (
            decision["need_clarification"]
            and item.clarification is None
            and interview.clarifications_used < 3
        ):
            item.clarification = decision["question"]
            item.decision = {**evidence, "clarification_created": True}
            interview.clarifications_used += 1
            interview.save(update_fields=["clarifications_used"])
            item.state = ItemState.AWAITING_CLARIFICATION
            item.save(update_fields=["clarification", "decision", "state", "updated_at"])
            _complete_job(job)
            return "clarification"

        item.decision = evidence
        if decision["need_clarification"]:
            item.state = ItemState.EVALUATION_PENDING
            item.save(update_fields=["decision", "state", "updated_at"])
            create_job(answer, JobStage.EVALUATION, interview)
            _complete_job(job)
            return "evaluation"

        attached = decision.get("evaluation")
        if attached is not None:
            Evaluation.objects.create(
                item=item,
                rubric_version=_rubric_version(item.snapshot),
                raw=attached,
                score=attached["score"],
                status="completed",
                model=model,
                prompt_version=prompt_version,
            )
            item.state = ItemState.EVALUATED
            item.save(update_fields=["decision", "state", "updated_at"])
            _complete_job(job)
            maybe_finalize(interview)
            return "evaluated"

        item.state = ItemState.EVALUATION_PENDING
        item.save(update_fields=["decision", "state", "updated_at"])
        create_job(answer, JobStage.EVALUATION, interview)
        _complete_job(job)
        return "evaluation"


def _commit_decision_fallback(
    claim: worker.Claim,
    *,
    model: str,
    prompt_version: str,
    schema_errors: list[str],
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
            return _stale_or_deadline_failure(
                claim, interview, item, answers, job, now
            )
        if (
            job.stage != JobStage.DECISION
            or item is None
            or item.state != ItemState.DECISION_PENDING
        ):
            return "stale"
        answer = answers.get(AnswerKind.MAIN)
        if answer is None or answer.state != AnswerState.SUBMITTED:
            return "stale"
        if not _has_consent(interview):
            return "consent"
        item.decision = {
            "need_clarification": None,
            "criterion_id": None,
            "uncertainty": None,
            "question": None,
            "model": model,
            "prompt_version": prompt_version,
            "created_at": now.isoformat(),
            "clarification_created": False,
            "fallback": True,
            "schema_errors": schema_errors[:10],
        }
        item.state = ItemState.EVALUATION_PENDING
        item.save(update_fields=["decision", "state", "updated_at"])
        create_job(answer, JobStage.EVALUATION, interview)
        _complete_job(job, error_code="DECISION_SCHEMA_FALLBACK")
        return "evaluation"


def _commit_evaluation(
    claim: worker.Claim,
    evaluation: dict[str, Any],
    *,
    model: str,
    prompt_version: str,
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
            return _stale_or_deadline_failure(
                claim, interview, item, answers, job, now
            )
        if (
            job.stage != JobStage.EVALUATION
            or item is None
            or item.state != ItemState.EVALUATION_PENDING
        ):
            return "stale"
        answer = answers.get(job.answer.kind)
        if answer is None or answer.state != AnswerState.SUBMITTED:
            return "stale"
        if not _has_consent(interview):
            return "consent"

        existing = Evaluation.objects.filter(item=item).first()
        if existing is not None and existing.status == "completed":
            # Повторная доставка после успешного commit: не перезаписываем.
            if item.state != ItemState.EVALUATED:
                item.state = ItemState.EVALUATED
                item.save(update_fields=["state", "updated_at"])
            _complete_job(job)
            maybe_finalize(interview)
            return "duplicate"

        if existing is None:
            Evaluation.objects.create(
                item=item,
                rubric_version=_rubric_version(item.snapshot),
                raw=evaluation,
                score=evaluation["score"],
                status="completed",
                model=model,
                prompt_version=prompt_version,
            )
        else:
            existing.rubric_version = _rubric_version(item.snapshot)
            existing.raw = evaluation
            existing.score = evaluation["score"]
            existing.status = "completed"
            existing.model = model
            existing.prompt_version = prompt_version
            existing.save(
                update_fields=[
                    "rubric_version",
                    "raw",
                    "score",
                    "status",
                    "model",
                    "prompt_version",
                ]
            )
        item.state = ItemState.EVALUATED
        item.save(update_fields=["state", "updated_at"])
        _complete_job(job)
        maybe_finalize(interview)
        return "completed"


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

            if worker.reserve_schema_retry(
                claim.job_id, claim.token, claim.generation
            ) is None:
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


def run_decision(job_id, generation, *, now=None) -> str:
    """Обработать один decision job (для тестов и прямого вызова)."""
    claim = worker.claim_job(
        job_id, generation, now=now, stages={JobStage.DECISION}
    )
    if claim is None:
        return "not_claimed"
    return _execute_decision(claim)


def run_evaluation(job_id, generation, *, now=None) -> str:
    """Обработать один evaluation job (для тестов и прямого вызова)."""
    claim = worker.claim_job(
        job_id, generation, now=now, stages={JobStage.EVALUATION}
    )
    if claim is None:
        return "not_claimed"
    return _execute_evaluation(claim)
