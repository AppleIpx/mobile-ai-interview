"""Клиентская валидация ввода и аудио, совпадающая с контрактом API."""

from __future__ import annotations

import re
import wave
from pathlib import Path

from .errors import ValidationError

MAX_TEXT_LENGTH = 8000
MIN_TEXT_LENGTH = 1
MAX_AUDIO_BYTES = 20 * 1024 * 1024
MAX_AUDIO_SECONDS = 180.0
AUDIO_EXTENSIONS = {".wav", ".m4a", ".aac"}

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def validate_email(value: str) -> str:
    email = (value or "").strip()
    if not email:
        raise ValidationError("Введите email", field_errors={"email": "Введите email"})
    if len(email) > 254 or not _EMAIL_RE.match(email):
        raise ValidationError(
            "Проверьте формат email",
            field_errors={"email": "Проверьте формат email"},
        )
    return email


def validate_name(value: str) -> str:
    name = (value or "").strip()
    if not name:
        raise ValidationError("Введите имя", field_errors={"name": "Введите имя"})
    if len(name) > 100:
        raise ValidationError(
            "Имя не должно быть длиннее 100 символов",
            field_errors={"name": "Не длиннее 100 символов"},
        )
    return name


def validate_password(value: str, *, registration: bool) -> str:
    password = value or ""
    if not password:
        raise ValidationError(
            "Введите пароль", field_errors={"password": "Введите пароль"}
        )
    if len(password) > 128:
        raise ValidationError(
            "Пароль не должен быть длиннее 128 символов",
            field_errors={"password": "Не длиннее 128 символов"},
        )
    if registration and len(password) < 8:
        raise ValidationError(
            "Пароль должен содержать не менее 8 символов",
            field_errors={"password": "Не менее 8 символов"},
        )
    return password


def validate_text(value: str) -> str:
    text = value if value is not None else ""
    if len(text) < MIN_TEXT_LENGTH:
        raise ValidationError(
            "Введите ответ", field_errors={"text": "Введите ответ"}
        )
    if len(text) > MAX_TEXT_LENGTH:
        raise ValidationError(
            f"Ответ не должен быть длиннее {MAX_TEXT_LENGTH} символов",
            field_errors={"text": f"Не длиннее {MAX_TEXT_LENGTH} символов"},
        )
    return text


def wav_duration_seconds(path: str | Path) -> float | None:
    """Длительность WAV из заголовка; для других форматов неизвестна."""

    try:
        with wave.open(str(path), "rb") as handle:
            frames = handle.getnframes()
            rate = handle.getframerate()
            if rate <= 0:
                return None
            return frames / float(rate)
    except (wave.Error, OSError, EOFError):
        return None


def validate_audio_file(path: str | Path) -> Path:
    """Проверяет размер, расширение и (для WAV) длительность."""

    file_path = Path(path)
    if not file_path.is_file():
        raise ValidationError("Аудиофайл не найден")
    if file_path.suffix.lower() not in AUDIO_EXTENSIONS:
        raise ValidationError("Поддерживаются WAV, M4A и AAC")
    size = file_path.stat().st_size
    if size <= 0:
        raise ValidationError("Аудиофайл пуст")
    if size > MAX_AUDIO_BYTES:
        raise ValidationError("Файл больше 20 МБ")
    duration = wav_duration_seconds(file_path)
    if duration is not None and duration > MAX_AUDIO_SECONDS:
        raise ValidationError("Запись длиннее 180 секунд")
    return file_path


def audio_content_type(path: str | Path) -> str:
    suffix = Path(path).suffix.lower()
    if suffix == ".wav":
        return "audio/wav"
    if suffix == ".aac":
        return "audio/aac"
    return "audio/mp4"
