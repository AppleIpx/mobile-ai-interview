"""Захват задания, блокировки и продление аренды."""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.db import connections, transaction
from django.db.models import Q

from apps.common.db_clock import database_now
from apps.interviews.models import (
    Answer,
    AnswerState,
    Interview,
    InterviewItem,
    ItemState,
    Job,
    JobStage,
    JobState,
)

from .failures import LLM_STAGES, _fail_on_deadline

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
                ],
                clock_at=current,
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
        _fail_job_on_deadline(
            job_id, now, expected=(JobState.PROCESSING, generation, token)
        )
    return False


def _reserve_attempt(
    job_id, token, generation, field: str, limit: int, *, now=None, llm_only=False
) -> int | None:
    """Увеличивает счётчик под блокировкой до отправки внешнего запроса."""
    with transaction.atomic():
        job = Job.objects.select_for_update().filter(pk=job_id).first()
        current = _clock(now)
        if not _claim_matches(job, token, generation, current):
            return None
        if llm_only and job.stage not in LLM_STAGES:
            return None
        count = getattr(job, field)
        if count >= limit:
            return None

        setattr(job, field, count + 1)
        job.save(update_fields=[field, "updated_at"], clock_at=current)
        return count + 1


def reserve_physical_attempt(job_id, token, generation, *, now=None) -> int | None:
    return _reserve_attempt(
        job_id,
        token,
        generation,
        "physical_attempts",
        settings.JOB_MAX_PHYSICAL_ATTEMPTS,
        now=now,
    )


def reserve_llm_generation_attempt(
    job_id, token, generation, *, now=None
) -> int | None:
    return _reserve_attempt(
        job_id,
        token,
        generation,
        "physical_attempts",
        settings.LLM_MAX_GENERATION_ATTEMPTS,
        now=now,
        llm_only=True,
    )


def reserve_oauth_attempt(job_id, token, generation, *, now=None) -> int | None:
    return _reserve_attempt(
        job_id,
        token,
        generation,
        "oauth_attempts",
        settings.LLM_MAX_OAUTH_ATTEMPTS,
        now=now,
        llm_only=True,
    )


def reserve_schema_retry(job_id, token, generation, *, now=None) -> int | None:
    return _reserve_attempt(
        job_id,
        token,
        generation,
        "schema_retries",
        settings.LLM_MAX_SCHEMA_RETRIES,
        now=now,
        llm_only=True,
    )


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
        if (
            expected is not None
            and (job.state, job.generation, job.claim_token) != expected
        ):
            return False
        if not deadline_expired(job, current):
            return False
        if interview is None or interview.generation != job.generation:
            return False
        _fail_on_deadline(interview, item, answer, job)
        return True
