"""Worker core: atomic claim, lease heartbeat, fencing and STT execution.

The module deliberately separates DB transitions from the blocking HTTP call.
Every write validates claim token, job state, interview generation and lease so
a stale worker cannot commit. Physical STT attempts are reserved atomically
before the request and are never refunded by a crash or redelivery.
"""

from __future__ import annotations

import random
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.db import connections, transaction
from django.db.models import Exists, F, OuterRef, Q

from apps.common.db_clock import database_now
from apps.interviews.audio import client as stt_client
from apps.interviews.audio import storage
from apps.interviews.audio.errors import AUDIO_UNAVAILABLE, safe_error
from apps.interviews.audio.retry import next_retry
from apps.interviews.models import (
    Answer,
    AnswerKind,
    AnswerState,
    AudioCleanup,
    Interview,
    InterviewItem,
    ItemState,
    Job,
    JobOutbox,
    JobStage,
    JobState,
)
from apps.interviews.outbox import enqueue

_SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
_INVALID_INPUT = "INVALID_INPUT"
_UNAUTHENTICATED = "UNAUTHENTICATED"

LLM_STAGES = frozenset({JobStage.DECISION, JobStage.EVALUATION})
CLAIMABLE_STAGES = frozenset(
    {JobStage.TRANSCRIPTION, JobStage.DECISION, JobStage.EVALUATION}
)


@dataclass(frozen=True)
class Claim:
    job_id: uuid.UUID
    answer_id: uuid.UUID
    token: uuid.UUID
    generation: int
    deadline: datetime


def _claim_matches(
    job, token, generation, now, *, check_lease=True, check_deadline=True
) -> bool:
    if job is None:
        return False
    if job.state != JobState.PROCESSING:
        return False
    if job.claim_token != token or job.generation != generation:
        return False
    if check_deadline and job.deadline is not None and now >= job.deadline:
        return False
    if check_lease and (job.claim_expires_at is None or job.claim_expires_at <= now):
        return False
    return True


def _owns_claim(job, token, generation) -> bool:
    """Whether ``job`` still belongs to this claim, ignoring lease and deadline.

    Distinguishes a genuinely stale worker (another token/generation/state)
    from a claim that still owns the row but whose lease or processing deadline
    passed: the latter must fail terminally instead of waiting for recovery.
    """
    return (
        job is not None
        and job.state == JobState.PROCESSING
        and job.claim_token == token
        and job.generation == generation
    )


def _clock(now):
    """Clock for a caller-supplied ``now`` or the actual wall clock.

    Tests inject ``now`` to keep time deterministic; production callers pass
    ``None`` so the value is read after the row lock is acquired.
    """
    return database_now() if now is None else now


def _recovery_clock(now):
    """Recovery pass time: never earlier than the caller-supplied clock.

    Recovery tests pass ``now`` in the future to model a sweep; the actual
    wall clock may have advanced past it while waiting on a lock, so the later
    value governs the re-check under the lock.
    """
    actual = database_now()
    return actual if now is None else max(now, actual)


def effective_deadline(job) -> datetime | None:
    """Deadline governing the current phase of a job.

    Before the first successful claim the durable queue deadline applies. After
    a claim the processing deadline (fixed once) applies to every physical
    attempt, including recovery re-publication. Legacy rows without either
    value fall back to their original scheduled start (``created_at``) plus the
    configured queue window, which is deterministic and never extends a real
    processing deadline.
    """
    if job.deadline is not None:
        return job.deadline
    if job.queue_deadline is not None:
        return job.queue_deadline
    if job.created_at is None:
        return None
    return job.created_at + timedelta(seconds=settings.JOB_QUEUE_DEADLINE_SECONDS)


def deadline_expired(job, now) -> bool:
    deadline = effective_deadline(job)
    return deadline is not None and now >= deadline


def _expired_deadline_filter(now):
    """Q filter matching jobs whose active (queue or processing) deadline hit."""
    legacy_cutoff = now - timedelta(seconds=settings.JOB_QUEUE_DEADLINE_SECONDS)
    return (
        Q(deadline__isnull=False, deadline__lte=now)
        | Q(
            deadline__isnull=True,
            queue_deadline__isnull=False,
            queue_deadline__lte=now,
        )
        | Q(
            deadline__isnull=True,
            queue_deadline__isnull=True,
            created_at__lte=legacy_cutoff,
        )
    )


def _lock_chain(job_id):
    """Lock Interview → Item → Answer → Job for one job (canonical order)."""
    base = (
        Job.objects.filter(pk=job_id)
        .values("answer_id", "answer__item_id", "answer__item__interview_id")
        .first()
    )
    if base is None:
        return None, None, None, None
    interview = (
        Interview.objects.select_for_update()
        .filter(pk=base["answer__item__interview_id"])
        .first()
    )
    item = (
        InterviewItem.objects.select_for_update()
        .filter(pk=base["answer__item_id"])
        .first()
    )
    answer = Answer.objects.select_for_update().filter(pk=base["answer_id"]).first()
    job = Job.objects.select_for_update().filter(pk=job_id).first()
    return interview, item, answer, job


def lock_chain_with_answers(job_id):
    """Lock Interview → Item → все Answer (по PK) → Job для LLM-стадии."""
    base = (
        Job.objects.filter(pk=job_id)
        .values("answer__item_id", "answer__item__interview_id")
        .first()
    )
    if base is None:
        return None, None, {}, None
    interview = (
        Interview.objects.select_for_update()
        .filter(pk=base["answer__item__interview_id"])
        .first()
    )
    item = (
        InterviewItem.objects.select_for_update()
        .filter(pk=base["answer__item_id"])
        .first()
    )
    answers = {
        answer.kind: answer
        for answer in Answer.objects.select_for_update()
        .filter(item_id=base["answer__item_id"])
        .order_by("pk")
    }
    job = Job.objects.select_for_update().filter(pk=job_id).first()
    return interview, item, answers, job


def claim_job(job_id, generation, *, now=None, stages=CLAIMABLE_STAGES) -> Claim | None:
    """Atomically claim a pending transcription/decision/evaluation job.

    The active deadline (queue before the first claim, processing afterwards)
    is checked under the job row lock before any PROCESSING transition. An
    expired job never receives a lease; it is terminally failed through the
    domain helpers instead of waiting for a later recovery sweep.
    """
    expired = False
    claim: Claim | None = None
    with transaction.atomic():
        job = Job.objects.select_for_update().filter(pk=job_id).first()
        # The queue/processing deadline must be judged by the time the lock was
        # actually acquired, not by the time the caller started waiting.
        if job is None or job.stage not in stages:
            return None
        if job.state != JobState.PENDING or job.generation != generation:
            return None
        current_generation, answer_state, item_state = (
            Answer.objects.filter(pk=job.answer_id)
            .values_list("item__interview__generation", "state", "item__state")
            .first()
        ) or (None, None, None)
        if current_generation != job.generation:
            # Interview generation advanced (cancel/finish/delete): do not claim.
            return None
        current = _clock(now)
        if deadline_expired(job, current):
            expired = True
            failure_expected = (job.state, job.generation, job.claim_token)
        elif job.next_attempt_at is not None and job.next_attempt_at > current:
            return None
        if not expired and job.stage in LLM_STAGES:
            # Only an answer that was actually submitted may be processed.
            if answer_state != AnswerState.SUBMITTED:
                return None
            expected_item_state = (
                ItemState.DECISION_PENDING
                if job.stage == JobStage.DECISION
                else ItemState.EVALUATION_PENDING
            )
            if item_state != expected_item_state:
                return None
        if not expired:
            token = uuid.uuid4()
            deadline = job.deadline or current + timedelta(
                seconds=settings.JOB_DEADLINE_SECONDS
            )
            lease = current + timedelta(seconds=settings.JOB_LEASE_SECONDS)
            job.state = JobState.PROCESSING
            job.claim_token = token
            # The lease never extends past the processing deadline, even at the
            # first claim: otherwise it would outlive the phase it guards.
            job.claim_expires_at = min(lease, deadline)
            job.deadline = deadline
            job.save(
                update_fields=[
                    "state",
                    "claim_token",
                    "claim_expires_at",
                    "deadline",
                    "updated_at",
                ], clock_at=current
            )
            claim = Claim(
                job_id=job.pk,
                answer_id=job.answer_id,
                token=token,
                generation=job.generation,
                deadline=deadline,
            )
    if expired:
        # Re-acquire locks in the canonical Interview → Item → Answer → Job
        # order; the claim transaction above held only the Job row.
        _fail_job_on_deadline(job_id, now, expected=failure_expected)
    return claim


def heartbeat(job_id, token, generation, *, now=None) -> bool:
    """Extend a live lease, never beyond the job deadline.

    When this worker still owns the claim but the processing deadline passed,
    the job is failed terminally after the Job lock is released (the failure
    path re-acquires the canonical chain). A heartbeat must never leave an
    expired job sitting in ``PROCESSING`` for a later recovery sweep.
    """
    expired_deadline = False
    with transaction.atomic():
        job = Job.objects.select_for_update().filter(pk=job_id).first()
        current = _clock(now)
        if _claim_matches(job, token, generation, current):
            expires = current + timedelta(seconds=settings.JOB_LEASE_SECONDS)
            if job.deadline is not None and expires > job.deadline:
                expires = job.deadline
            job.claim_expires_at = expires
            job.save(update_fields=["claim_expires_at", "updated_at"], clock_at=current)
            return True
        if _owns_claim(job, token, generation) and deadline_expired(job, current):
            expired_deadline = True
    if expired_deadline:
        _fail_job_on_deadline(job_id, now, expected=(JobState.PROCESSING, generation, token))
    return False


def reserve_physical_attempt(job_id, token, generation, *, now=None) -> int | None:
    """Reserve one physical STT request before sending it.

    Returns the new durable counter, or ``None`` when the claim is invalid or the
    budget is already exhausted. A crash after this call does not refund it.
    """
    with transaction.atomic():
        job = Job.objects.select_for_update().filter(pk=job_id).first()
        current = _clock(now)
        if not _claim_matches(job, token, generation, current):
            return None
        if job.physical_attempts >= settings.JOB_MAX_PHYSICAL_ATTEMPTS:
            return None
        job.physical_attempts += 1
        job.save(update_fields=["physical_attempts", "updated_at"], clock_at=current)
        return job.physical_attempts


def reserve_llm_generation_attempt(job_id, token, generation, *, now=None) -> int | None:
    """Reserve one physical LLM generation HTTP before sending it."""
    with transaction.atomic():
        job = Job.objects.select_for_update().filter(pk=job_id).first()
        current = _clock(now)
        if not _claim_matches(job, token, generation, current):
            return None
        if job.stage not in LLM_STAGES:
            return None
        if job.physical_attempts >= settings.LLM_MAX_GENERATION_ATTEMPTS:
            return None
        job.physical_attempts += 1
        job.save(update_fields=["physical_attempts", "updated_at"], clock_at=current)
        return job.physical_attempts


def reserve_oauth_attempt(job_id, token, generation, *, now=None) -> int | None:
    """Reserve one physical OAuth HTTP for the current stage."""
    with transaction.atomic():
        job = Job.objects.select_for_update().filter(pk=job_id).first()
        current = _clock(now)
        if not _claim_matches(job, token, generation, current):
            return None
        if job.stage not in LLM_STAGES:
            return None
        if job.oauth_attempts >= settings.LLM_MAX_OAUTH_ATTEMPTS:
            return None
        job.oauth_attempts += 1
        job.save(update_fields=["oauth_attempts", "updated_at"], clock_at=current)
        return job.oauth_attempts


def reserve_schema_retry(job_id, token, generation, *, now=None) -> int | None:
    """Reserve the single allowed schema retry for this stage."""
    with transaction.atomic():
        job = Job.objects.select_for_update().filter(pk=job_id).first()
        current = _clock(now)
        if not _claim_matches(job, token, generation, current):
            return None
        if job.stage not in LLM_STAGES:
            return None
        if job.schema_retries >= settings.LLM_MAX_SCHEMA_RETRIES:
            return None
        job.schema_retries += 1
        job.save(update_fields=["schema_retries", "updated_at"], clock_at=current)
        return job.schema_retries


class HeartbeatThread:
    """Renew the lease every ``interval`` seconds, independently of HTTP."""

    def __init__(self, claim: Claim, interval: int | None = None) -> None:
        self.claim = claim
        self.interval = interval or settings.JOB_HEARTBEAT_SECONDS
        self.lost = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            while not self._stop.wait(self.interval):
                try:
                    ok = heartbeat(
                        self.claim.job_id, self.claim.token, self.claim.generation
                    )
                except Exception:  # noqa: BLE001 - DB error means no lease
                    ok = False
                if not ok:
                    self.lost.set()
                    return
        finally:
            connections.close_all()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)


def _apply_failure(interview, item, answer, job, code: str, error: dict) -> None:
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
    if answer is not None and answer.state == AnswerState.TRANSCRIBING:
        answer.state = AnswerState.FAILED
        answer.error = error
        answer.error_job = job
        answer.save(
            update_fields=["state", "error", "error_job", "updated_at"]
        )
    if item is not None and item.state in (
        ItemState.MAIN_PROCESSING,
        ItemState.CLARIFICATION_PROCESSING,
    ):
        item.state = ItemState.FAILED
        item.save(update_fields=["state", "updated_at"])


def apply_llm_failure(interview, item, answer, job, code: str, error: dict) -> None:
    """Fail an LLM stage: job, submitted answer and pending item; no score."""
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
    if answer is not None and answer.state == AnswerState.SUBMITTED:
        answer.state = AnswerState.FAILED
        answer.error = error
        answer.error_job = job
        answer.save(
            update_fields=["state", "error", "error_job", "updated_at"]
        )
    if item is not None and item.state in (
        ItemState.DECISION_PENDING,
        ItemState.EVALUATION_PENDING,
    ):
        item.state = ItemState.FAILED
        item.save(update_fields=["state", "updated_at"])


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
        interview, item, answer, job = _lock_chain(claim.job_id)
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
        interview, item, answer, job = _lock_chain(claim.job_id)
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
        interview, item, answer, job = _lock_chain(claim.job_id)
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
            ], clock_at=current
        )
        enqueue(job, available_at=when)
        return "retry"


def run_transcription(job_id, generation, *, now=None) -> str:
    """Claim and process one transcription job. Safe on duplicate delivery."""
    # Keep ``None`` here: the claim must read the clock after the Job lock.
    claim = claim_job(
        job_id, generation, now=now, stages={JobStage.TRANSCRIPTION}
    )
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

    attempts = reserve_physical_attempt(
        claim.job_id, claim.token, claim.generation
    )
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
                    safe_error(_UNAUTHENTICATED, "Внутренний сервис распознавания отклонил запрос"),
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


def run_job(job_id, generation, *, now=None) -> str:
    """Dispatch one claimed-compatible job by stage; safe on redelivery."""
    stage = Job.objects.filter(pk=job_id).values_list("stage", flat=True).first()
    if stage == JobStage.TRANSCRIPTION:
        return run_transcription(job_id, generation, now=now)
    if stage in LLM_STAGES:
        from apps.evaluation.llm.pipeline import run_llm_job

        return run_llm_job(job_id, generation, now=now)
    return "not_claimed"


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


def _fail_job_on_deadline(job_id, now=None, *, expected=None) -> bool:
    """Terminally fail one expired job under the canonical lock order.

    Runs independently of outbox state, broker availability, grace, lease and
    the re-publication counter. The deadline is re-checked with the time the
    lock was actually acquired. Returns ``True`` only when this call performed
    the transition.
    """
    with transaction.atomic():
        interview, item, answer, job = _lock_chain(job_id)
        current = _recovery_clock(now)
        if job is None or job.state not in (JobState.PENDING, JobState.PROCESSING):
            return False
        if expected is not None and (job.state, job.generation, job.claim_token) != expected:
            return False
        if not deadline_expired(job, current):
            return False
        if interview is None or interview.generation != job.generation:
            return False
        _fail_on_deadline(interview, item, answer, job)
        return True


def _pending_job_is_claimable(stage, answer, item) -> bool:
    """Whether a still-pending job has the domain state a worker would claim.

    Recovery must not republish a job whose answer/item moved on (cancel,
    finish, failure, deletion): a late message would only be rejected by the
    claim guard and waste a physical attempt.
    """
    if stage in LLM_STAGES:
        if answer is None or answer.state != AnswerState.SUBMITTED:
            return False
        expected = (
            ItemState.DECISION_PENDING
            if stage == JobStage.DECISION
            else ItemState.EVALUATION_PENDING
        )
        return item is not None and item.state == expected
    if stage == JobStage.TRANSCRIPTION:
        return (
            answer is not None
            and answer.state == AnswerState.TRANSCRIBING
            and item is not None
            and item.state
            in (ItemState.MAIN_PROCESSING, ItemState.CLARIFICATION_PROCESSING)
        )
    return False


def _recover_expired_deadlines(now, limit: int) -> dict[str, int]:
    """Terminally fail jobs whose active deadline has passed.

    This pass is deliberately independent of outbox state, broker
    availability, the grace window, leases and the re-publication counter: an
    expired queue or processing deadline must always converge to a terminal
    domain state. It also prevents republish-exhausted jobs from starving
    other candidates because it never consumes the re-publication batch.
    """
    selection_now = _clock(now)
    ids = list(
        Job.objects.filter(
            state__in=[JobState.PENDING, JobState.PROCESSING],
            # Stale generations are cancelled by the domain transitions; do
            # not let them occupy the bounded deadline batch.
            answer__item__interview__generation=F("generation"),
        )
        .filter(_expired_deadline_filter(selection_now))
        .order_by("deadline", "queue_deadline", "created_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )
    failed = skipped = 0
    for job_id in ids:
        if _fail_job_on_deadline(job_id, now):
            failed += 1
        else:
            skipped += 1
    return {"failed": failed, "skipped": skipped}


def _recover_expired_leases(now, limit: int) -> dict[str, int]:
    """Requeue expired PROCESSING leases or fail exhausted jobs."""
    selection_now = _clock(now)
    ids = list(
        Job.objects.filter(
            state=JobState.PROCESSING,
            claim_expires_at__isnull=False,
            claim_expires_at__lte=selection_now,
            answer__item__interview__generation=F("generation"),
        )
        .order_by("claim_expires_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )
    recovered = failed = skipped = 0
    for job_id in ids:
        with transaction.atomic():
            interview, item, answer, job = _lock_chain(job_id)
            current = _recovery_clock(now)
            if (job is None or job.state != JobState.PROCESSING
                or interview is None or interview.generation != job.generation):
                skipped += 1
                continue
            if deadline_expired(job, current):
                _fail_on_deadline(interview, item, answer, job)
                failed += 1
                continue
            if job.claim_expires_at is None or job.claim_expires_at > current:
                skipped += 1
                continue
            if job.stage in LLM_STAGES:
                exhausted = (
                    job.physical_attempts >= settings.LLM_MAX_GENERATION_ATTEMPTS
                )
                failure_code = "LLM_RETRY_EXHAUSTED"
                failure_message = "Исчерпан лимит оценивания"
                requeue_code = "LLM_LEASE_EXPIRED"
            else:
                exhausted = (
                    job.physical_attempts >= settings.JOB_MAX_PHYSICAL_ATTEMPTS
                )
                failure_code = "STT_RETRY_EXHAUSTED"
                failure_message = "Исчерпан лимит распознавания"
                requeue_code = "STT_LEASE_EXPIRED"
            if exhausted:
                if job.stage in LLM_STAGES:
                    apply_llm_failure(
                        interview,
                        item,
                        answer,
                        job,
                        failure_code,
                        safe_error(_SERVICE_UNAVAILABLE, failure_message),
                    )
                else:
                    _apply_failure(
                        interview,
                        item,
                        answer,
                        job,
                        failure_code,
                        safe_error(_SERVICE_UNAVAILABLE, failure_message),
                    )
                failed += 1
                continue
            job.state = JobState.PENDING
            job.claim_token = None
            job.claim_expires_at = None
            job.next_attempt_at = current
            job.error_code = requeue_code
            job.save(
                update_fields=[
                    "state",
                    "claim_token",
                    "claim_expires_at",
                    "next_attempt_at",
                    "error_code",
                    "updated_at",
                ], clock_at=current
            )
            enqueue(job, available_at=current)
            recovered += 1
    return {"recovered": recovered, "failed": failed, "skipped": skipped}


def _recover_stuck_pending(now, limit: int) -> dict[str, int]:
    """Republish pending jobs whose outbox message was published but lost.

    A durable outbox row is only a promise to publish: if the broker accepted
    the message and the worker crashed before claiming, the job would otherwise
    stay ``PENDING`` forever because lease recovery only looks at ``PROCESSING``.
    Only rows older than the grace window and without an unpublished outbox
    entry are considered, so normal dispatch latency is never raced.

    Jobs at the re-publication limit and jobs whose deadline already passed are
    excluded from the selection so they cannot starve newer candidates. They
    are still handled by the deadline pass; exhaustion alone is never terminal.
    """
    grace = timedelta(seconds=settings.JOB_PENDING_RECOVERY_GRACE_SECONDS)
    selection_now = _clock(now)
    cutoff = selection_now - grace
    unpublished = JobOutbox.objects.filter(
        job_id=OuterRef("pk"), published_at__isnull=True
    )
    ids = list(
        Job.objects.filter(
            state=JobState.PENDING,
            updated_at__lte=cutoff,
            republish_count__lt=settings.JOB_MAX_REPUBLICATIONS,
            answer__item__interview__generation=F("generation"),
        )
        .filter(
            Q(next_attempt_at__isnull=True)
            | Q(next_attempt_at__lte=selection_now)
        )
        .exclude(_expired_deadline_filter(selection_now))
        .annotate(has_unpublished_outbox=Exists(unpublished))
        .filter(has_unpublished_outbox=False)
        .order_by("updated_at", "pk")
        .values_list("pk", "republish_count")[:limit]
    )
    republished = failed = skipped = 0
    for job_id, selected_republish_count in ids:
        with transaction.atomic():
            interview, item, answer, job = _lock_chain(job_id)
            current = _recovery_clock(now)
            if job is None or job.state != JobState.PENDING:
                skipped += 1
                continue
            if interview is None or interview.generation != job.generation:
                skipped += 1
                continue
            if deadline_expired(job, current):
                _fail_on_deadline(interview, item, answer, job)
                failed += 1
                continue
            if job.republish_count != selected_republish_count:
                skipped += 1
                continue
            if job.next_attempt_at is not None and job.next_attempt_at > current:
                skipped += 1
                continue
            # Re-check grace and the outbox under the lock: two concurrent
            # recoveries must not create two publications for one event.
            current_cutoff = current - grace
            if job.updated_at > current_cutoff:
                skipped += 1
                continue
            if JobOutbox.objects.filter(
                job_id=job.pk, published_at__isnull=True
            ).exists():
                skipped += 1
                continue
            if not _pending_job_is_claimable(job.stage, answer, item):
                skipped += 1
                continue
            if job.republish_count >= settings.JOB_MAX_REPUBLICATIONS:
                skipped += 1
                continue
            job.republish_count += 1
            job.error_code = (
                "LLM_REPUBLISHED"
                if job.stage in LLM_STAGES
                else "STT_REPUBLISHED"
            )
            job.save(
                update_fields=["republish_count", "error_code", "updated_at"], clock_at=current
            )
            # available_at is never earlier than the retry/backoff due time:
            # the due check above guarantees ``current`` already satisfies it.
            enqueue(job, available_at=current)
            republished += 1
    return {"republished": republished, "failed": failed, "skipped": skipped}


def recover_expired_jobs(*, now=None, limit: int = 100) -> dict[str, int]:
    """Run independent recovery passes. Keeps all budgets.

    The passes are deliberately separate so one class of jobs cannot starve
    another: expired deadlines converge to terminal failures, expired leases
    are requeued, and only eligible pending jobs are re-published. The active
    deadline, not the number of re-publications, decides terminal failure.
    ``recovered`` counts leases returned to the outbox; ``republished`` counts
    pending jobs re-published through it. No pass resets physical/OAuth/schema
    budgets or the processing deadline.
    """
    # Keep ``None``: candidate selection may use the pass start, but every
    # re-check under ``_lock_chain`` must use the time the lock was acquired.
    deadlines = _recover_expired_deadlines(now, limit)
    leases = _recover_expired_leases(now, limit)
    pending = _recover_stuck_pending(now, limit)
    return {
        "recovered": leases["recovered"],
        "republished": pending["republished"],
        "failed": (
            deadlines["failed"] + leases["failed"] + pending["failed"]
        ),
        "skipped": (
            deadlines["skipped"] + leases["skipped"] + pending["skipped"]
        ),
    }

