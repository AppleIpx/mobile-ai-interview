"""Диагностическая команда ожидания актуальной схемы для worker/очередей."""

from __future__ import annotations

import time

from django.core.management.base import BaseCommand, CommandError

from apps.common.readiness import clear_schema_cache, schema_status


class Command(BaseCommand):
    help = "Ждёт применения всех миграций БД перед запуском worker"

    def add_arguments(self, parser):
        parser.add_argument("--timeout", type=int, default=60)
        parser.add_argument("--interval", type=float, default=1.0)

    def handle(self, *args, **options):
        deadline = time.monotonic() + options["timeout"]
        while True:
            clear_schema_cache()
            status = schema_status()
            if status.current:
                self.stdout.write("schema: current")
                return
            if time.monotonic() >= deadline:
                raise CommandError(
                    "schema: не готова; pending=" + ",".join(status.pending)
                )
            time.sleep(options["interval"])
