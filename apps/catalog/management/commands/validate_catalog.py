"""Проверка production-каталога P3 без записи в БД."""

from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.catalog.content import (
    CatalogContentError,
    load_catalog_content,
    validate_catalog_content,
)


class Command(BaseCommand):
    help = "Проверяет схему, рубрики, покрытие и версии каталога из content/"

    def add_arguments(self, parser):
        parser.add_argument(
            "--content-root",
            default=None,
            help="Корень каталога (по умолчанию settings.CATALOG_CONTENT_ROOT)",
        )

    def handle(self, *args, **options):
        root = Path(options["content_root"] or settings.CATALOG_CONTENT_ROOT)
        try:
            content = load_catalog_content(root)
        except CatalogContentError as exc:
            for error in exc.errors:
                self.stderr.write(f"ERROR: {error}")
            raise CommandError(
                f"каталог не прочитан: {len(exc.errors)} ошибок"
            ) from exc

        errors = validate_catalog_content(content)
        if errors:
            for error in errors:
                self.stderr.write(f"ERROR: {error}")
            raise CommandError(f"каталог не прошёл валидацию: {len(errors)} ошибок")

        self.stdout.write(
            self.style.SUCCESS(
                "validate_catalog: PASS "
                f"({len(content.questions)} вопросов, "
                f"{len(content.links())} связей, "
                f"{len(content.specializations)} специализации)"
            )
        )
