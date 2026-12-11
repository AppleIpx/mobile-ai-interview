"""Очистка удалённых аккаунтов; повтор после сбоя через sweeper."""

from __future__ import annotations

import time

from django.core.management.base import BaseCommand

from apps.common.cleanup import process_account_deletions


class Command(BaseCommand):
    help = "Физически очищает данные аккаунтов из AccountDeletion"

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true")
        parser.add_argument("--interval", type=int, default=300)

    def handle(self, *args, **options):
        while True:
            succeeded, failed = process_account_deletions()
            self.stdout.write(f"deletions: completed={succeeded} failed={failed}")
            if not options["loop"]:
                return
            time.sleep(options["interval"])
