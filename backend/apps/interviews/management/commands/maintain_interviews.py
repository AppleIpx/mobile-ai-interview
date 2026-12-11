"""Публикация задач и периодическое обслуживание данных."""

import logging
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from apps.common.cleanup import clean_up
from apps.interviews.outbox import dispatch_once
from apps.interviews.worker import recover_expired_jobs

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Публикует задачи, восстанавливает просроченные задания и очищает данные"

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Выполнить один проход")

    def handle(self, *args, **options):
        operations = (
            (dispatch_once, settings.OUTBOX_DISPATCH_INTERVAL_SECONDS),
            (recover_expired_jobs, settings.JOB_RECOVERY_INTERVAL_SECONDS),
            (clean_up, 60),
        )
        if any(interval <= 0 for _, interval in operations):
            raise CommandError("Интервалы обслуживания должны быть положительными")
        due_at = {}
        while True:
            for operation, interval in operations:
                if time.monotonic() < due_at.get(operation, 0):
                    continue
                close_old_connections()
                try:
                    result = operation()
                    if result and any(result.values()):
                        logger.info("%s: %s", operation.__name__, result)
                except Exception:
                    if options["once"]:
                        raise
                    logger.exception("Ошибка обслуживания: %s", operation.__name__)
                due_at[operation] = time.monotonic() + interval
            if options["once"]:
                return
            time.sleep(max(0, min(due_at.values()) - time.monotonic()))
