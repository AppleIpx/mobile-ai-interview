"""Совместимость уже обновлённой схемы: повторная безопасная нормализация.

Миграция 0002 в предыдущем окружении могла быть применена без предварительного
обнуления некорректных ссылок. Для такой БД составной FK уже не даёт создать
некорректную ссылку; повторный UPDATE ничего не меняет. Для чистой/старой схемы
очистка выполняется в 0002 до добавления FK.
"""

from __future__ import annotations

from django.db import migrations


def null_foreign_active_revisions(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "UPDATE catalog_question AS q "
            "SET active_revision_id = NULL "
            "FROM catalog_questionrevision AS r "
            "WHERE q.active_revision_id = r.id "
            "AND r.question_id <> q.id"
        )


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0002_questionrevision_uniq_revision_question_id"),
    ]

    operations = [
        migrations.RunPython(
            null_foreign_active_revisions,
            migrations.RunPython.noop,
        ),
    ]
