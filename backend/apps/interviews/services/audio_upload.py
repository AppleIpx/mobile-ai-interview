"""Подготовка загруженного аудио и постановка транскрипции."""

from collections.abc import Iterable
from pathlib import Path
from uuid import UUID

from django.conf import settings
from rest_framework import status

from apps.accounts.models import User
from apps.common.errors import FILE_TOO_LARGE, APIError, invalid
from apps.interviews.audio import storage
from apps.interviews.models import Answer

from .answers import create_audio_answer


def upload_audio_answer(
    user: User, item_id: UUID, *, kind: str, chunks: Iterable[bytes]
) -> Answer:
    root = Path(settings.PRIVATE_MEDIA_ROOT)
    staged = None
    try:
        # В БД попадает только сгенерированное имя уже проверенного файла.
        staged = storage.stage_upload(root, chunks)
        answer, _, _ = create_audio_answer(user, item_id, kind, staged)
    except storage.AudioTooLarge:
        raise APIError(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            FILE_TOO_LARGE,
            "Файл больше 20 MiB",
        )
    except storage.InvalidAudio:
        raise invalid("Неподдерживаемый формат или длительность аудио")
    except BaseException:
        if staged is not None:
            try:
                storage.delete_audio(root, staged)
            except (storage.InvalidAudio, OSError):
                pass
        raise
    return answer
