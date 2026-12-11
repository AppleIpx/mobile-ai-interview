from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0003_cleanup_invalid_active_revisions"),
    ]

    operations = [
        migrations.AddField(
            model_name="questionrevision",
            name="sources",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
