"""Durable deletion of private audio files and orphaned staging files.

Markers live in ``AudioCleanup`` and survive user deletion. The sweeper removes
files idempotently: a missing file is success, a failed filesystem operation
keeps the marker for a later attempt, and arbitrary paths are never touched.
"""

from __future__ import annotations

import logging
import shutil
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.interviews.audio import storage
from apps.interviews.models import Answer, AudioCleanup

logger = logging.getLogger(__name__)


def request_cleanup(audio_name: str | None) -> AudioCleanup | None:
    """Create a durable cleanup marker for a validated generated name."""
    if not audio_name:
        return None
    return AudioCleanup.objects.get_or_create(audio_name=audio_name)[0]


def request_cleanup_for_answers(answers) -> int:
    created = 0
    for answer in answers:
        if request_cleanup(answer.audio_path) is not None:
            created += 1
    return created


def process_audio_cleanups(*, now=None, limit: int = 200) -> dict[str, int]:
    """Delete files for pending markers. Safe with concurrent sweepers."""
    now = now or timezone.now()
    root = Path(settings.PRIVATE_MEDIA_ROOT)
    pending = list(
        AudioCleanup.objects.filter(completed_at__isnull=True)
        .order_by("created_at")
        .values_list("pk", flat=True)[:limit]
    )
    completed = errors = 0
    for marker_id in pending:
        with transaction.atomic():
            marker = (
                AudioCleanup.objects.select_for_update()
                .filter(pk=marker_id)
                .first()
            )
            if marker is None or marker.completed_at is not None:
                continue
            try:
                storage.delete_audio(root, marker.audio_name)
            except (storage.InvalidAudio, OSError):
                marker.attempts += 1
                marker.save(update_fields=["attempts"])
                errors += 1
                logger.warning("audio cleanup failed for marker %s", marker_id)
                continue
            marker.attempts += 1
            marker.completed_at = now
            marker.save(update_fields=["attempts", "completed_at"])
            completed += 1
    return {"completed": completed, "errors": errors}


def _cleanup_temp_directories(root: Path, cutoff: float) -> int:
    removed = 0
    try:
        entries = list(root.iterdir())
    except FileNotFoundError:
        return 0
    for entry in entries:
        if not entry.name.startswith("validate-") or entry.is_symlink():
            continue
        try:
            if not entry.is_dir() or entry.stat().st_mtime > cutoff:
                continue
            shutil.rmtree(entry)
            removed += 1
        except OSError:
            continue
    return removed


def cleanup_orphaned_staging_files(*, now=None) -> int:
    """Remove generated files not referenced by DB rows after the upload window."""
    now = now or timezone.now()
    root = Path(settings.PRIVATE_MEDIA_ROOT)
    if not root.is_dir():
        return 0
    cutoff = (
        now - timedelta(seconds=settings.AUDIO_STAGING_WINDOW_SECONDS)
    ).timestamp()
    referenced = set(
        Answer.objects.filter(audio_path__isnull=False).values_list(
            "audio_path", flat=True
        )
    )
    markers = set(AudioCleanup.objects.values_list("audio_name", flat=True))
    removed = 0
    for name, path, mtime in storage.generated_audio_files(root):
        if name in referenced or name in markers:
            continue
        if mtime > cutoff:
            continue
        try:
            path.unlink()
            removed += 1
        except OSError:
            continue
    removed += _cleanup_temp_directories(root, cutoff)
    return removed
