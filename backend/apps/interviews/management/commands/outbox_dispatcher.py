"""Publish pending outbox rows to Celery every few seconds."""

from __future__ import annotations

import logging
import time

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.common.readiness import clear_schema_cache, schema_status
from apps.interviews.outbox import dispatch_once

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Публикует transactional outbox в Celery (at-least-once)"

    def add_arguments(self, parser):
        parser.add_argument(
            "--interval", type=int, default=settings.OUTBOX_DISPATCH_INTERVAL_SECONDS
        )
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        while True:
            clear_schema_cache()
            if not schema_status().current:
                logger.info("outbox: schema не готова, публикация приостановлена")
            else:
                result = dispatch_once()
                if any(result.values()):
                    logger.info(
                        "outbox: published=%s skipped=%s failed=%s",
                        result["published"],
                        result["skipped"],
                        result["failed"],
                    )
            if options["once"]:
                return
            time.sleep(options["interval"])
