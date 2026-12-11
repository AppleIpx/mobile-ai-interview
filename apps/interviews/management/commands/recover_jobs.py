"""Recover expired job leases about once per minute.

Runs separately from the five-second dispatcher so that recovery is not tied to
publication latency. Never resets the physical attempt budget.
"""

from __future__ import annotations

import logging
import time

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.common.readiness import clear_schema_cache, schema_status
from apps.interviews.worker import recover_expired_jobs

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Возвращает истёкшие lease в outbox или фиксирует failed"

    def add_arguments(self, parser):
        parser.add_argument(
            "--interval", type=int, default=settings.JOB_RECOVERY_INTERVAL_SECONDS
        )
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        while True:
            clear_schema_cache()
            if not schema_status().current:
                logger.info("recovery: schema не готова, ожидание")
            else:
                result = recover_expired_jobs()
                if any(result.values()):
                    logger.info(
                        "recovery: recovered=%s republished=%s failed=%s skipped=%s",
                        result["recovered"],
                        result["republished"],
                        result["failed"],
                        result["skipped"],
                    )
            if options["once"]:
                return
            time.sleep(options["interval"])
