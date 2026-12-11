# P4-P5 FIX: durable limit for recovery-driven re-publication of stuck jobs.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("interviews", "0006_job_llm_budgets_item_decision"),
    ]

    operations = [
        migrations.AddField(
            model_name="job",
            name="republish_count",
            field=models.PositiveSmallIntegerField(default=0),
        ),
    ]
