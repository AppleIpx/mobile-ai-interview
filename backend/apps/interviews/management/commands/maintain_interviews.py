"""Публикация задач и периодическое обслуживание данных."""

import logging
import time

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections

from apps.common.cleanup import clean_up
from apps.interviews.outbox import dispatch_once
from apps.interviews.worker import recover_expired_jobs

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Публикует задачи, восстанавливает просроченные задания и очищает данные"

    def handle(self, *args, **options):
        operations = (
            (dispatch_once, settings.OUTBOX_DISPATCH_INTERVAL_SECONDS),
            (recover_expired_jobs, settings.JOB_RECOVERY_INTERVAL_SECONDS),
            (clean_up, 60),
        )
        next_run = [0.0] * len(operations)
        while True:
            for index, (operation, interval) in enumerate(operations):
                if time.monotonic() < next_run[index]:
                    continue
                close_old_connections()
                try:
                    result = operation()
                    if result and any(result.values()):
                        logger.info("%s: %s", operation.__name__, result)
                except Exception:
                    logger.exception("Ошибка обслуживания: %s", operation.__name__)
                next_run[index] = time.monotonic() + interval
            time.sleep(max(0, min(next_run) - time.monotonic()))
