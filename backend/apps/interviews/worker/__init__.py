"""Маршрутизация фоновых заданий интервью."""

from apps.interviews.models import Job, JobStage

from .claims import (
    Claim,
    HeartbeatThread,
    _claim_matches,
    _fail_job_on_deadline,
    _lock_chain,
    _owns_claim,
    _recovery_clock,
    claim_job,
    deadline_expired,
    effective_deadline,
    heartbeat,
    lock_chain_with_answers,
    reserve_llm_generation_attempt,
    reserve_oauth_attempt,
    reserve_physical_attempt,
    reserve_schema_retry,
)
from .failures import LLM_STAGES, apply_llm_failure
from .recovery import (
    _recover_expired_deadlines,
    _recover_expired_leases,
    _recover_stuck_pending,
    recover_expired_jobs,
)
from .transcription import (
    _commit_success,
    _schedule_retry,
    run_transcription,
    stt_client,
)

__all__ = [
    "Claim",
    "HeartbeatThread",
    "_claim_matches",
    "_commit_success",
    "_fail_job_on_deadline",
    "_lock_chain",
    "_owns_claim",
    "_recover_expired_deadlines",
    "_recover_expired_leases",
    "_recover_stuck_pending",
    "_recovery_clock",
    "_schedule_retry",
    "apply_llm_failure",
    "claim_job",
    "deadline_expired",
    "effective_deadline",
    "heartbeat",
    "lock_chain_with_answers",
    "recover_expired_jobs",
    "reserve_llm_generation_attempt",
    "reserve_oauth_attempt",
    "reserve_physical_attempt",
    "reserve_schema_retry",
    "run_job",
    "run_transcription",
    "stt_client",
]


def run_job(job_id, generation, *, now=None) -> str:
    """Dispatch one claimed-compatible job by stage; safe on redelivery."""
    stage = Job.objects.filter(pk=job_id).values_list("stage", flat=True).first()
    if stage == JobStage.TRANSCRIPTION:
        return run_transcription(job_id, generation, now=now)
    if stage in LLM_STAGES:
        from apps.evaluation.llm.pipeline import run_llm_job

        return run_llm_job(job_id, generation, now=now)
    return "not_claimed"
