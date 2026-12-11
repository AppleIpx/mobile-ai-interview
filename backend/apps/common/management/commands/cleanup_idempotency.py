"""Удаление истёкших IdempotencyRecord по expires_at."""

from __future__ import annotations

import time

from django.core.management.base import BaseCommand

from apps.common.cleanup import cleanup_expired_idempotency


class Command(BaseCommand):
    help = "Удаляет истёкшие записи идемпотентности"

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true")
        parser.add_argument("--interval", type=int, default=3600)

    def handle(self, *args, **options):
        while True:
            deleted = cleanup_expired_idempotency()
            self.stdout.write(f"idempotency: deleted={deleted}")
            if not options["loop"]:
                return
            time.sleep(options["interval"])
