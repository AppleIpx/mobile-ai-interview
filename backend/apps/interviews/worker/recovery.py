"""Восстановление просроченных заданий и повторная публикация."""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q

from apps.interviews.audio.errors import safe_error
from apps.interviews.models import (
    AnswerState,
    ItemState,
    Job,
    JobOutbox,
    JobStage,
    JobState,
)
from apps.interviews.outbox import enqueue

from . import claims
from .claims import (
    _clock,
    _expired_deadline_filter,
    _fail_job_on_deadline,
    deadline_expired,
)
from .failures import (
    _SERVICE_UNAVAILABLE,
    LLM_STAGES,
    _apply_failure,
    _fail_on_deadline,
    apply_llm_failure,
)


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
            interview, item, answer, job = claims._lock_chain(job_id)
            current = claims._recovery_clock(now)
            if (
                job is None
                or job.state != JobState.PROCESSING
                or interview is None
                or interview.generation != job.generation
            ):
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
                exhausted = job.physical_attempts >= settings.JOB_MAX_PHYSICAL_ATTEMPTS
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
                ],
                clock_at=current,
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
        .filter(Q(next_attempt_at__isnull=True) | Q(next_attempt_at__lte=selection_now))
        .exclude(_expired_deadline_filter(selection_now))
        .annotate(has_unpublished_outbox=Exists(unpublished))
        .filter(has_unpublished_outbox=False)
        .order_by("updated_at", "pk")
        .values_list("pk", "republish_count")[:limit]
    )
    republished = failed = skipped = 0
    for job_id, selected_republish_count in ids:
        with transaction.atomic():
            interview, item, answer, job = claims._lock_chain(job_id)
            current = claims._recovery_clock(now)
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
                "LLM_REPUBLISHED" if job.stage in LLM_STAGES else "STT_REPUBLISHED"
            )
            job.save(
                update_fields=["republish_count", "error_code", "updated_at"],
                clock_at=current,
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
        "failed": (deadlines["failed"] + leases["failed"] + pending["failed"]),
        "skipped": (deadlines["skipped"] + leases["skipped"] + pending["skipped"]),
    }
