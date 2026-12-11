from django.db import migrations, models
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [("interviews", "0008_job_queue_deadline")]
    operations = [migrations.AlterField(
        model_name="job", name="updated_at",
        field=models.DateTimeField(default=django.utils.timezone.now),
    )]
