"""Фиксация решения об уточнении, оценки или ошибки."""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.db import transaction

from apps.accounts.models import Consent
from apps.common.db_clock import database_now
from apps.evaluation.models import Evaluation
from apps.interviews import worker
from apps.interviews.audio.errors import safe_error
from apps.interviews.models import (
    AnswerKind,
    AnswerState,
    Interview,
    ItemState,
    Job,
    JobStage,
    JobState,
)
from apps.interviews.services import create_job, maybe_finalize

SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"


UNAUTHENTICATED = "UNAUTHENTICATED"


CONSENT_REQUIRED = "CONSENT_REQUIRED"


def _has_consent(interview: Interview) -> bool:
    return Consent.objects.filter(
        user_id=interview.owner_id, version=settings.CONSENT_VERSION
    ).exists()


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
            return _stale_or_deadline_failure(claim, interview, item, answers, job, now)
        worker.apply_llm_failure(
            interview,
            item,
            answers.get(job.answer.kind),
            job,
            job_code,
            safe_error(public_code, message),
        )
        return "failed"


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
            return _stale_or_deadline_failure(claim, interview, item, answers, job, now)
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
            item.save(
                update_fields=["clarification", "decision", "state", "updated_at"]
            )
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
            return _stale_or_deadline_failure(claim, interview, item, answers, job, now)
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
            return _stale_or_deadline_failure(claim, interview, item, answers, job, now)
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
