"""Идемпотентный импорт production-каталога P3 в PostgreSQL."""

from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.catalog.content import (
    CatalogContentError,
    load_catalog_content,
    validate_catalog_content,
)
from apps.catalog.importing import CatalogImportError, import_catalog
from apps.catalog.models import Question, QuestionRevision


class Command(BaseCommand):
    help = "Импортирует проверенный каталог из content/ повторяемым способом"

    def add_arguments(self, parser):
        parser.add_argument(
            "--content-root",
            default=None,
            help="Корень каталога (по умолчанию settings.CATALOG_CONTENT_ROOT)",
        )
        parser.add_argument(
            "--history-root",
            action="append",
            default=None,
            help=(
                "Исторический корень каталога для backfill источников старых "
                "ревизий (можно повторять); сам каталог не импортируется"
            ),
        )
        parser.add_argument(
            "--if-empty",
            action="store_true",
            help="Заполнить каталог при первом запуске",
        )
        parser.add_argument(
            "--check",
            action="store_true",
            help="Только проверить каталог, не записывая в БД",
        )

    def _load(self, root: Path):
        try:
            content = load_catalog_content(root)
        except CatalogContentError as exc:
            for error in exc.errors:
                self.stderr.write(f"ERROR: {error}")
            raise CommandError(
                f"каталог {root} не прочитан: {len(exc.errors)} ошибок"
            ) from exc
        errors = validate_catalog_content(content)
        if errors:
            for error in errors:
                self.stderr.write(f"ERROR: {error}")
            raise CommandError(
                f"каталог {root} не прошёл валидацию: {len(errors)} ошибок"
            )
        return content

    def handle(self, *args, **options):
        if options["if_empty"] and not options["check"] and Question.objects.exists():
            self.stdout.write("Каталог уже заполнен")
            return

        root = Path(options["content_root"] or settings.CATALOG_CONTENT_ROOT)
        content = self._load(root)

        history_roots = options.get("history_root") or []
        if isinstance(history_roots, str):
            history_roots = [history_roots]
        history_contents = [
            self._load(Path(history_root)) for history_root in history_roots
        ]

        if options["check"]:
            self.stdout.write(
                self.style.SUCCESS(
                    "seed_catalog: PASS (--check, изменения не записаны)"
                )
            )
            return

        try:
            stats = import_catalog(content, *history_contents)
        except CatalogImportError as exc:
            for error in exc.errors:
                self.stderr.write(f"ERROR: {error}")
            raise CommandError(f"импорт отклонён: {len(exc.errors)} ошибок") from exc

        active = Question.objects.filter(active_revision__isnull=False).count()
        revisions = QuestionRevision.objects.count()
        self.stdout.write(
            self.style.SUCCESS(
                "seed_catalog: PASS "
                f"(вопросов={Question.objects.count()}, "
                f"активных ревизий={active}, ревизий={revisions}, "
                f"создано ревизий={stats.revisions_created}, "
                f"без изменений={stats.questions_unchanged}, "
                f"backfilled_sources={stats.sources_backfilled})"
            )
        )
