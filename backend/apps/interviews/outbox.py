"""Публикация задач после фиксации в БД.

При сбое брокера запись остаётся в outbox, а повторную доставку обрабатывает
worker. Отправка в Redis не держит блокировки PostgreSQL.
"""

from __future__ import annotations

import logging

from apps.common.db_clock import database_now
from apps.interviews.models import Answer, Job, JobOutbox, JobStage, JobState

logger = logging.getLogger(__name__)


def enqueue(job: Job, *, generation: int | None = None, available_at=None) -> JobOutbox:
    """Persist one durable publication request for a job generation."""
    return JobOutbox.objects.create(
        job=job,
        generation=job.generation if generation is None else generation,
        available_at=available_at or database_now(),
    )


def _publish(job_id, generation: int, stage: str) -> None:
    """Send the job reference to Celery. Raises if the broker is unavailable."""
    from config.celery import app as celery_app

    queue = "transcription" if stage == JobStage.TRANSCRIPTION else "default"
    celery_app.send_task(
        "interviews.process_job",
        args=[str(job_id), int(generation)],
        queue=queue,
        retry=False,  # Следующую попытку планирует PostgreSQL outbox.
    )


def dispatch_once(*, now=None, limit: int = 100, publish=_publish) -> dict[str, int]:
    """Publish due outbox rows once.

    Stale generations and jobs that are not pending are marked published without
    a network call. A broker failure leaves the row unpublished for retry.
    """
    now = now or database_now()
    entries = list(
        JobOutbox.objects.select_related("job")
        .filter(published_at__isnull=True, available_at__lte=now)
        .order_by("created_at", "id")[:limit]
    )
    published = skipped = failed = 0
    for entry in entries:
        job = entry.job
        current_generation = None
        if job is not None:
            current_generation = (
                Answer.objects.filter(pk=job.answer_id)
                .values_list("item__interview__generation", flat=True)
                .first()
            )
        stale = (
            job is None
            or job.generation != entry.generation
            or job.state != JobState.PENDING
            or current_generation != job.generation
        )
        if stale:
            JobOutbox.objects.filter(pk=entry.pk, published_at__isnull=True).update(
                published_at=now
            )
            skipped += 1
            continue
        try:
            publish(job.id, entry.generation, job.stage)
        except Exception:  # noqa: BLE001 - transient broker failure
            failed += 1
            logger.warning("outbox: publication failed for job %s", job.id)
            continue
        JobOutbox.objects.filter(pk=entry.pk, published_at__isnull=True).update(
            published_at=now
        )
        published += 1
    return {"published": published, "skipped": skipped, "failed": failed}
