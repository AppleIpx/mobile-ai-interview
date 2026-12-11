# P4-P5 FIX 2: separate the queue deadline from the processing deadline.

from datetime import timedelta

from django.db import migrations, models
from django.db.models import F

# Historical default used only to backfill rows created before the setting
# existed. New rows receive the configured JOB_QUEUE_DEADLINE_SECONDS.
QUEUE_DEADLINE_SECONDS = 3600


def backfill_queue_deadline(apps, schema_editor):
    """Give never-claimed legacy jobs a queue deadline based on their start.

    Jobs that were already claimed keep their original ``deadline`` untouched:
    the migration must never extend or reset a real processing deadline.
    """
    Job = apps.get_model("interviews", "Job")
    Job.objects.filter(state="pending", deadline__isnull=True).update(
        queue_deadline=F("created_at")
        + timedelta(seconds=QUEUE_DEADLINE_SECONDS)
    )


class Migration(migrations.Migration):

    dependencies = [
        ("interviews", "0007_job_republish_count"),
    ]

    operations = [
        migrations.AddField(
            model_name="job",
            name="queue_deadline",
            field=models.DateTimeField(null=True, blank=True),
        ),
        migrations.RunPython(
            backfill_queue_deadline, migrations.RunPython.noop
        ),
    ]
