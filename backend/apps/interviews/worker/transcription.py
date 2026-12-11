"""Распознавание голоса и переходы по его результату."""

from __future__ import annotations

import random
from pathlib import Path

from django.conf import settings
from django.db import transaction

from apps.interviews.audio import client as stt_client
from apps.interviews.audio import storage
from apps.interviews.audio.errors import AUDIO_UNAVAILABLE, safe_error
from apps.interviews.audio.retry import next_retry
from apps.interviews.models import (
    Answer,
    AnswerKind,
    AnswerState,
    AudioCleanup,
    ItemState,
    JobStage,
    JobState,
)
from apps.interviews.outbox import enqueue

from . import claims
from .claims import (
    Claim,
    HeartbeatThread,
    _claim_matches,
    _clock,
    _owns_claim,
    claim_job,
    deadline_expired,
    reserve_physical_attempt,
)
from .failures import (
    _INVALID_INPUT,
    _SERVICE_UNAVAILABLE,
    _UNAUTHENTICATED,
    _apply_failure,
    _fail_on_deadline,
)


def _fail_if_owned_expired(interview, item, answer, job, claim, current) -> bool:
    """Terminally fail an owned claim whose processing deadline passed.

    Returns ``True`` when this call failed the job, ``False`` when the claim is
    genuinely stale (another token/generation/state) or not yet expired. The
    interview generation guard keeps a cancelled/finished interview untouched,
    matching ``_fail_job_on_deadline``.
    """
    if (
        _owns_claim(job, claim.token, claim.generation)
        and interview is not None
        and interview.generation == job.generation
        and deadline_expired(job, current)
    ):
        _fail_on_deadline(interview, item, answer, job)
        return True
    return False


def _commit_success(claim: Claim, transcript: str, *, now=None) -> str:
    with transaction.atomic():
        interview, item, answer, job = claims._lock_chain(claim.job_id)
        current = _clock(now)
        if not _claim_matches(job, claim.token, claim.generation, current):
            if _fail_if_owned_expired(interview, item, answer, job, claim, current):
                return "failed"
            return "stale"
        if interview is None or interview.generation != job.generation:
            return "stale"
        if answer is None or answer.state != AnswerState.TRANSCRIBING:
            return "stale"
        answer.transcript = transcript
        answer.state = AnswerState.TRANSCRIPT_READY
        answer.error = None
        answer.error_job = None
        answer.save(
            update_fields=[
                "transcript",
                "state",
                "error",
                "error_job",
                "updated_at",
            ]
        )
        expected = (
            ItemState.MAIN_PROCESSING
            if answer.kind == AnswerKind.MAIN
            else ItemState.CLARIFICATION_PROCESSING
        )
        ready = (
            ItemState.AWAITING_MAIN
            if answer.kind == AnswerKind.MAIN
            else ItemState.AWAITING_CLARIFICATION
        )
        if item is not None and item.state == expected:
            item.state = ready
            item.save(update_fields=["state", "updated_at"])
        job.state = JobState.COMPLETED
        job.claim_token = None
        job.claim_expires_at = None
        job.next_attempt_at = None
        job.error_code = ""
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
        if answer.audio_path:
            # Text and evaluation are durable; the audio file is now disposable.
            AudioCleanup.objects.get_or_create(audio_name=answer.audio_path)
        return "completed"


def _commit_failure(claim: Claim, code: str, error: dict, *, now=None) -> str:
    with transaction.atomic():
        interview, item, answer, job = claims._lock_chain(claim.job_id)
        current = _clock(now)
        if not _claim_matches(job, claim.token, claim.generation, current):
            if _fail_if_owned_expired(interview, item, answer, job, claim, current):
                return "failed"
            return "stale"
        if interview is None or interview.generation != job.generation:
            return "stale"
        _apply_failure(interview, item, answer, job, code, error)
        return "failed"


def _schedule_retry(claim: Claim, attempts: int, retry_after, *, now=None) -> str:
    with transaction.atomic():
        interview, item, answer, job = claims._lock_chain(claim.job_id)
        current = _clock(now)
        if not _claim_matches(job, claim.token, claim.generation, current):
            # Simultaneously expired lease and processing deadline must still be
            # terminal when this worker owns the claim: never leave the job
            # PROCESSING for a later recovery sweep.
            if _fail_if_owned_expired(interview, item, answer, job, claim, current):
                return "failed"
            return "stale"
        if interview is None or interview.generation != job.generation:
            return "stale"
        attempts = job.physical_attempts
        when = next_retry(
            now=current,
            deadline=job.deadline or claim.deadline,
            attempts=attempts,
            retry_after=retry_after,
            jitter=random.random(),
            max_attempts=settings.JOB_MAX_PHYSICAL_ATTEMPTS,
        )
        if when is None:
            if attempts >= settings.JOB_MAX_PHYSICAL_ATTEMPTS:
                code = "STT_RETRY_EXHAUSTED"
            else:
                code = "STT_DEADLINE_EXCEEDED"
            _apply_failure(
                interview,
                item,
                answer,
                job,
                code,
                safe_error(_SERVICE_UNAVAILABLE, "Сервис распознавания недоступен"),
            )
            return "failed"
        job.state = JobState.PENDING
        job.claim_token = None
        job.claim_expires_at = None
        job.next_attempt_at = when
        job.error_code = "STT_RETRY_SCHEDULED"
        job.save(
            update_fields=[
                "state",
                "claim_token",
                "claim_expires_at",
                "next_attempt_at",
                "error_code",
                "updated_at",
            ],
            clock_at=current,
        )
        enqueue(job, available_at=when)
        return "retry"


def run_transcription(job_id, generation, *, now=None) -> str:
    """Claim and process one transcription job. Safe on duplicate delivery."""
    # Keep ``None`` here: the claim must read the clock after the Job lock.
    claim = claim_job(job_id, generation, now=now, stages={JobStage.TRANSCRIPTION})
    if claim is None:
        return "not_claimed"

    audio_name = (
        Answer.objects.filter(pk=claim.answer_id)
        .values_list("audio_path", flat=True)
        .first()
    )
    root = Path(settings.PRIVATE_MEDIA_ROOT)
    if not audio_name or not storage.audio_exists(root, audio_name):
        return _commit_failure(
            claim,
            AUDIO_UNAVAILABLE,
            safe_error(AUDIO_UNAVAILABLE, "Аудио удалено до завершения распознавания"),
        )

    attempts = reserve_physical_attempt(claim.job_id, claim.token, claim.generation)
    if attempts is None:
        return _commit_failure(
            claim,
            "STT_RETRY_EXHAUSTED",
            safe_error(_SERVICE_UNAVAILABLE, "Исчерпан лимит распознавания"),
        )

    path = storage.audio_path(root, audio_name)
    heartbeat_thread = HeartbeatThread(claim)
    heartbeat_thread.start()
    try:
        try:
            transcript = stt_client.transcribe(
                settings.STT_URL,
                settings.STT_TOKEN,
                claim.job_id,
                path,
                connect_timeout=settings.STT_CONNECT_TIMEOUT_SECONDS,
                read_timeout=settings.STT_READ_TIMEOUT_SECONDS,
            )
        except stt_client.STTError as exc:
            if exc.retryable:
                return _schedule_retry(claim, attempts, exc.retry_after)
            if exc.code == "STT_UNAUTHORIZED":
                return _commit_failure(
                    claim,
                    "STT_UNAUTHORIZED",
                    safe_error(
                        _UNAUTHENTICATED,
                        "Внутренний сервис распознавания отклонил запрос",
                    ),
                )
            return _commit_failure(
                claim,
                "INVALID_AUDIO",
                safe_error(_INVALID_INPUT, "Аудио не распознано"),
            )
        except ValueError:
            # Invalid internal URL/token configuration; never echo the token.
            return _commit_failure(
                claim,
                "STT_CONFIG",
                safe_error(_SERVICE_UNAVAILABLE, "Распознавание недоступно"),
            )
    finally:
        heartbeat_thread.stop()

    if heartbeat_thread.lost.is_set():
        # Recovery will requeue (or fail on deadline/budget); never commit.
        return "lease_lost"
    return _commit_success(claim, transcript)
