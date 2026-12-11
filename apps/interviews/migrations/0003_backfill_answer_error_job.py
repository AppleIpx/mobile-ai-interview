"""Восстановление Answer.error_job для старых failed-ответов.

Заполняем ссылку только при однозначном соответствии: item в failed, у answer
ровно одна failed-задача поддерживаемой стадии, её generation совпадает с
generation интервью. При нескольких failed-задачах или исторической стадии
(например, clarification) стадия не угадывается; ответ остаётся failed.
"""

from __future__ import annotations

from django.db import migrations

# Миграция не импортирует актуальный код приложения: набор фиксируется
# литералами, чтобы будущие изменения JobStage не меняли историю.
SUPPORTED_STAGES = {"transcription", "decision", "evaluation"}


def backfill_error_job(apps, schema_editor):
    Answer = apps.get_model("interviews", "Answer")
    Job = apps.get_model("interviews", "Job")

    answers = (
        Answer.objects.filter(state="failed", error_job_id__isnull=True)
        .select_related("item__interview")
        .iterator()
    )
    for answer in answers:
        item = answer.item
        if item is None or item.state != "failed":
            continue
        failed_jobs = list(
            Job.objects.filter(answer_id=answer.pk, state="failed")
        )
        if len(failed_jobs) != 1:
            continue
        job = failed_jobs[0]
        if job.stage not in SUPPORTED_STAGES:
            continue
        if job.generation != item.interview.generation:
            continue
        Answer.objects.filter(pk=answer.pk).update(error_job_id=job.pk)


class Migration(migrations.Migration):

    dependencies = [
        ("interviews", "0002_answer_error_job_and_more"),
    ]

    operations = [
        migrations.RunPython(backfill_error_job, migrations.RunPython.noop),
    ]
