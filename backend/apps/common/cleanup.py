"""Очистка данных удалённых аккаунтов, аудио и записей идемпотентности."""

from __future__ import annotations

import logging
from datetime import timedelta

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.accounts.models import AccountDeletion, User
from apps.common.models import IdempotencyRecord
from apps.interviews.audio.cleanup import (
    cleanup_orphaned_staging_files,
    process_audio_cleanups,
)
from apps.interviews.services import cancel_pending_work_for_user

logger = logging.getLogger(__name__)

STALE_PROCESSING_AFTER = timedelta(hours=1)
MAX_ERROR_LENGTH = 200


def cleanup_expired_idempotency(now=None) -> int:
    now = now or timezone.now()
    deleted, _ = IdempotencyRecord.objects.filter(expires_at__lte=now).delete()
    return deleted


def _cancel_pending_work(user: User, now) -> None:
    """Совместимый seam для тестов; порядок блокировок задаёт сервис интервью."""
    cancel_pending_work_for_user(user, now)


def _record_failure(deletion_id, attempt_at, error: Exception) -> None:
    """Повторно блокирует запись и пишет ошибку только своему processing-attempt.

    Завершённую запись не трогаем; запись, которую уже перехватил другой
    sweeper, определяем по несовпадению last_attempt_at.
    """
    with transaction.atomic():
        deletion = (
            AccountDeletion.objects.select_for_update()
            .filter(pk=deletion_id)
            .first()
        )
        if deletion is None or deletion.state == "completed":
            return
        # Другой sweeper уже начал более новую попытку: не перезаписываем её.
        if (
            deletion.last_attempt_at is not None
            and deletion.last_attempt_at > attempt_at
        ):
            return
        if (
            deletion.state == "processing"
            and deletion.last_attempt_at != attempt_at
        ):
            return
        deletion.state = "pending"
        deletion.last_attempt_at = timezone.now()
        deletion.last_error = str(error)[:MAX_ERROR_LENGTH]
        deletion.attempts = F("attempts") + 1
        deletion.save(
            update_fields=[
                "state",
                "last_attempt_at",
                "last_error",
                "attempts",
            ]
        )


def _process_one(deletion_id) -> bool:
    attempt_at = timezone.now()
    initial_user_id = (
        AccountDeletion.objects.filter(pk=deletion_id)
        .values_list("user_id", flat=True)
        .first()
    )
    try:
        with transaction.atomic():
            # Порядок User → AccountDeletion; пользователь блокируется первым,
            # чтобы не пересекаться с DELETE /me и другими записями.
            user = None
            if initial_user_id is not None:
                user = (
                    User.objects.select_for_update()
                    .filter(pk=initial_user_id)
                    .first()
                )
            deletion = (
                AccountDeletion.objects.select_for_update()
                .filter(pk=deletion_id)
                .first()
            )
            if deletion is None or deletion.state == "completed":
                return True
            if deletion.user_id != initial_user_id:
                # Строка изменилась между чтением и блокировкой; не угадываем.
                return False

            deletion.state = "processing"
            deletion.last_attempt_at = attempt_at
            deletion.last_error = ""
            deletion.save(
                update_fields=["state", "last_attempt_at", "last_error"]
            )
            if user is not None:
                _cancel_pending_work(user, timezone.now())
                # P4: durable markers survive the user cascade; the sweeper
                # then removes private files. A filesystem error keeps the task.
                from apps.interviews.audio.cleanup import request_cleanup
                from apps.interviews.models import Answer

                audio_names = list(
                    Answer.objects.filter(
                        item__interview__owner=user, audio_path__isnull=False
                    ).values_list("audio_path", flat=True)
                )
                for audio_name in audio_names:
                    request_cleanup(audio_name)
                # Каскадно удаляются интервью/ответы/оценки/согласия/
                # сессии/idempotency. Аудио удаляет sweeper по маркерам.
                user.delete()
            deletion.user = None
            deletion.state = "completed"
            deletion.completed_at = timezone.now()
            deletion.last_error = ""
            deletion.attempts = F("attempts") + 1
            deletion.save(
                update_fields=[
                    "user",
                    "state",
                    "completed_at",
                    "last_error",
                    "attempts",
                ]
            )
        return True
    except Exception as exc:  # noqa: BLE001 - сбой сохраняется для повтора
        logger.exception("Не удалось очистить удаление %s", deletion_id)
        _record_failure(deletion_id, attempt_at, exc)
        return False


def process_account_deletions(limit: int = 100) -> tuple[int, int]:
    """Обрабатывает pending и зависшие processing. Возвращает (успех, ошибки)."""
    now = timezone.now()
    stale_before = now - STALE_PROCESSING_AFTER
    ids = list(
        AccountDeletion.objects.filter(state="pending")
        .order_by("requested_at")
        .values_list("pk", flat=True)[:limit]
    )
    ids += list(
        AccountDeletion.objects.filter(
            state="processing", last_attempt_at__lt=stale_before
        )
        .order_by("last_attempt_at")
        .values_list("pk", flat=True)[:limit]
    )
    succeeded = 0
    failed = 0
    for deletion_id in ids:
        if _process_one(deletion_id):
            succeeded += 1
        else:
            failed += 1
    return succeeded, failed


def clean_up() -> dict[str, int]:
    succeeded, failed = process_account_deletions()
    deleted = cleanup_expired_idempotency()
    audio = process_audio_cleanups()
    orphans = cleanup_orphaned_staging_files()
    return {
        "accounts_deleted": succeeded,
        "account_errors": failed,
        "idempotency_deleted": deleted,
        "audio_deleted": audio["completed"],
        "audio_errors": audio["errors"],
        "orphan_files_deleted": orphans,
    }
