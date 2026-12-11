"""Постановка фонового задания в транзакции."""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings

from apps.common.db_clock import database_now
from apps.interviews.models import (
    Answer,
    Interview,
    Job,
)
from apps.interviews.outbox import enqueue


def _next_attempt(answer: Answer, stage: str) -> int:
    last = answer.jobs.filter(stage=stage).order_by("-attempt").first()
    return 1 if last is None else last.attempt + 1


def create_job(answer: Answer, stage: str, interview: Interview) -> Job:
    # The queue deadline is measured from the originally scheduled start, the
    # same instant the outbox entry becomes available. It is never extended by
    # later re-publication; the processing deadline starts only at the claim.
    scheduled_at = database_now()
    job = Job(
        answer=answer,
        stage=stage,
        attempt=_next_attempt(answer, stage),
        generation=interview.generation,
        queue_deadline=(
            scheduled_at + timedelta(seconds=settings.JOB_QUEUE_DEADLINE_SECONDS)
        ),
    )
    job.save(force_insert=True, clock_at=scheduled_at)
    # Same transaction as the job: no publication before commit.
    enqueue(job, available_at=scheduled_at)
    return job
