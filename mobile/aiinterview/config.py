"""Конфигурация клиента: адрес backend, локальный CA и значения по умолчанию."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

DEFAULT_ANDROID_URL = "https://10.0.2.2:18766"
DEFAULT_DESKTOP_URL = "https://localhost:18766"
API_PREFIX = "/api/v1"
HEALTH_PATH = "/health/live"

# Версия согласия из docs/API_CONTRACT.md и .env.example. Если backend
# обновил версию, сервер вернёт актуальную в details.consent_version, и клиент
# повторит POST /consents уже с ней.
DEFAULT_CONSENT_VERSION = "2026-12-04"

CA_ENV = "AIINTERVIEW_CA_BUNDLE"


class ConfigError(ValueError):
    """Некорректная локальная конфигурация (URL, CA)."""


def normalize_base_url(raw: str) -> str:
    """Нормализует origin backend и требует HTTPS.

    Возвращает строку вида ``https://host[:port]`` без завершающего слэша.
    Путь, query, fragment и userinfo запрещены: приложение обращается к
    ``<origin>/api/v1`` и ``<origin>/health/live``.
    """

    if raw is None:
        raise ConfigError("Адрес backend не указан")
    value = raw.strip()
    if not value:
        raise ConfigError("Адрес backend не может быть пустым")
    if any(char.isspace() for char in value):
        raise ConfigError("Адрес backend не должен содержать пробелы")

    try:
        parts = urlsplit(value)
    except ValueError as exc:
        raise ConfigError("Некорректный адрес backend") from exc
    if parts.scheme.lower() != "https":
        raise ConfigError("Backend должен использовать HTTPS")
    if not parts.hostname:
        raise ConfigError("В адресе backend не указан хост")
    if parts.username is not None or parts.password is not None:
        raise ConfigError("Адрес backend не должен содержать логин или пароль")
    if parts.path not in ("", "/"):
        raise ConfigError("Укажите только адрес backend без пути")
    if parts.query or parts.fragment:
        raise ConfigError("Адрес backend не должен содержать query или fragment")
    try:
        port = parts.port
    except ValueError as exc:
        raise ConfigError("Некорректный порт backend") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ConfigError("Порт backend должен быть в диапазоне 1–65535")

    host = parts.hostname
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = host if port is None else f"{host}:{port}"
    return urlunsplit(("https", netloc, "", "", ""))


def default_base_url(is_android: bool) -> str:
    """Адрес по умолчанию: AVD видит Mac как 10.0.2.2, desktop — как localhost."""

    return DEFAULT_ANDROID_URL if is_android else DEFAULT_DESKTOP_URL


def api_base_url(origin: str) -> str:
    return f"{normalize_base_url(origin)}{API_PREFIX}"


def health_url(origin: str) -> str:
    return f"{normalize_base_url(origin)}{HEALTH_PATH}"


def ca_candidates(
    *, env: dict[str, str] | None = None, cwd: Path | None = None
) -> list[Path]:
    """Кандидаты на локальный CA в порядке приоритета."""

    environ = env if env is not None else os.environ
    current = cwd if cwd is not None else Path.cwd()
    here = Path(__file__).resolve()

    candidates: list[Path] = []
    override = environ.get(CA_ENV)
    if override:
        candidates.append(Path(override).expanduser())

    # CA, скопированный сборкой внутрь Python-пакета (попадает в app.zip APK).
    candidates.append(here.with_name("ca.crt"))
    # CA в стандартном каталоге assets проекта.
    candidates.append(here.parent.parent / "assets" / "ca.crt")
    assets_dir = environ.get("FLET_ASSETS_DIR")
    if assets_dir:
        candidates.append(Path(assets_dir) / "ca.crt")
    # Desktop/dev: CA, созданный ./scripts/setup в корне репозитория.
    candidates.append(here.parents[2] / ".local" / "tls" / "ca.crt")
    candidates.append(current / ".local" / "tls" / "ca.crt")
    return candidates


def resolve_ca_bundle(
    *, env: dict[str, str] | None = None, cwd: Path | None = None
) -> str:
    """Возвращает путь к существующему публичному CA проекта.

    Приватный ключ CA в APK не попадает. Если CA не найден, пользователю
    показывается понятная инструкция выполнить ``./scripts/setup``.
    """

    for candidate in ca_candidates(env=env, cwd=cwd):
        if candidate.is_file():
            return str(candidate)
    raise ConfigError(
        "Локальный CA не найден. Выполните ./scripts/setup и пересоберите "
        "APK, чтобы в пакет попал актуальный .local/tls/ca.crt."
    )


def theme_value(raw: str | None) -> str:
    return raw if raw in ("light", "dark", "system") else "system"
