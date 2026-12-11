"""Переходы задания и ответа при ошибке обработки."""

from __future__ import annotations

from apps.interviews.audio.errors import safe_error
from apps.interviews.models import (
    AnswerState,
    ItemState,
    JobStage,
    JobState,
)

_SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"


_INVALID_INPUT = "INVALID_INPUT"


_UNAUTHENTICATED = "UNAUTHENTICATED"


LLM_STAGES = frozenset({JobStage.DECISION, JobStage.EVALUATION})


def _fail_processing(job, answer, item, code, error, *, answer_state, item_states):
    job.state = JobState.FAILED
    job.error_code = code[:40]
    job.claim_token = None
    job.claim_expires_at = None
    job.next_attempt_at = None
    job.save(
        update_fields=[
            "state",
            "error_code",
            "claim_token",
            "claim_expires_at",
            "next_attempt_at",
            "updated_at",
        ]
    )
    if answer is not None and answer.state == answer_state:
        answer.state = AnswerState.FAILED
        answer.error = error
        answer.error_job = job
        answer.save(update_fields=["state", "error", "error_job", "updated_at"])
    if item is not None and item.state in item_states:
        item.state = ItemState.FAILED
        item.save(update_fields=["state", "updated_at"])


def _apply_failure(interview, item, answer, job, code: str, error: dict) -> None:
    _fail_processing(
        job,
        answer,
        item,
        code,
        error,
        answer_state=AnswerState.TRANSCRIBING,
        item_states=(ItemState.MAIN_PROCESSING, ItemState.CLARIFICATION_PROCESSING),
    )


def apply_llm_failure(interview, item, answer, job, code: str, error: dict) -> None:
    _fail_processing(
        job,
        answer,
        item,
        code,
        error,
        answer_state=AnswerState.SUBMITTED,
        item_states=(ItemState.DECISION_PENDING, ItemState.EVALUATION_PENDING),
    )


def _fail_on_deadline(interview, item, answer, job) -> None:
    """Terminal failure for an expired job deadline, using the stage contract."""
    if job.stage in LLM_STAGES:
        apply_llm_failure(
            interview,
            item,
            answer,
            job,
            "LLM_DEADLINE_EXCEEDED",
            safe_error(_SERVICE_UNAVAILABLE, "Истекло время оценивания"),
        )
    else:
        _apply_failure(
            interview,
            item,
            answer,
            job,
            "STT_DEADLINE_EXCEEDED",
            safe_error(_SERVICE_UNAVAILABLE, "Истекло время распознавания"),
        )
