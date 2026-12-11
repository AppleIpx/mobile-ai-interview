# Generated for P5: durable LLM budgets and decision evidence.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("interviews", "0005_audiocleanup_job_physical_attempts_joboutbox"),
    ]

    operations = [
        migrations.AddField(
            model_name="interviewitem",
            name="decision",
            field=models.JSONField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="job",
            name="oauth_attempts",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="job",
            name="schema_retries",
            field=models.PositiveSmallIntegerField(default=0),
        ),
    ]
