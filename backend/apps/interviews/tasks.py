"""Запуск задания интервью из Celery по идентификатору и поколению."""

from __future__ import annotations

import uuid
from datetime import timedelta

from celery import shared_task

from apps.common.db_clock import database_now
from apps.common.readiness import clear_schema_cache, schema_status
from apps.interviews.models import Job, JobState
from apps.interviews.outbox import enqueue


@shared_task(name="interviews.process_job", acks_late=True)
def process_job(job_id, generation):
    try:
        job_uuid = uuid.UUID(str(job_id))
        generation = int(generation)
    except (ValueError, TypeError):
        return "invalid_payload"

    clear_schema_cache()
    if not schema_status().current:
        # Do not claim on an incomplete schema; retry shortly through outbox.
        job = Job.objects.filter(
            pk=job_uuid, generation=generation, state=JobState.PENDING
        ).first()
        if job is not None:
            enqueue(job, available_at=database_now() + timedelta(seconds=5))
        return "schema_not_ready"

    from apps.interviews.worker import run_job

    return run_job(job_uuid, generation)
