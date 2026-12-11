"""Очистка Answer.error_job для исторических неподдерживаемых стадий.

Первая версия backfill могла заполнить error_job задачей со стадией
``clarification``. Retry такую стадию не поддерживает, поэтому ссылка
обнуляется; сами Answer и Job не удаляются и остаются в истории.
"""

from __future__ import annotations

from django.db import migrations

# Миграция не импортирует актуальный код приложения: набор фиксируется
# литералами и совпадает с правилом retry на момент этой миграции.
SUPPORTED_STAGES = ("transcription", "decision", "evaluation")


def clear_unsupported_error_job(apps, schema_editor):
    Answer = apps.get_model("interviews", "Answer")
    Job = apps.get_model("interviews", "Job")

    unsupported_job_ids = Job.objects.exclude(
        stage__in=SUPPORTED_STAGES
    ).values_list("pk", flat=True)
    Answer.objects.filter(error_job_id__in=unsupported_job_ids).update(
        error_job_id=None
    )


class Migration(migrations.Migration):

    dependencies = [
        ("interviews", "0003_backfill_answer_error_job"),
    ]

    operations = [
        migrations.RunPython(
            clear_unsupported_error_job, migrations.RunPython.noop
        ),
    ]
