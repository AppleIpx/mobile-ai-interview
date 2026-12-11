"""Отдельный запуск периодической очистки для диагностики."""

from __future__ import annotations

import logging
import time

from django.core.management.base import BaseCommand

from apps.common.cleanup import clean_up
from apps.common.readiness import clear_schema_cache, schema_status

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Периодическая очистка удалённых аккаунтов и истёкших idempotency"

    def add_arguments(self, parser):
        parser.add_argument("--interval", type=int, default=300)

    def handle(self, *args, **options):
        while True:
            clear_schema_cache()
            if not schema_status().current:
                logger.info("sweeper: schema не готова, ожидание")
            else:
                logger.info("Очистка данных: %s", clean_up())
            time.sleep(options["interval"])
