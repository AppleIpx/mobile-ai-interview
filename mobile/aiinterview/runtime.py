"""Сборка реальных зависимостей приложения (не используется в тестах)."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

import flet as ft
import flet_secure_storage as fss

from .api import AsyncApiClient
from .audio import AudioController
from .config import ConfigError, default_base_url, normalize_base_url, resolve_ca_bundle
from .local_store import LocalStore
from .tokens import SecureTokenStore


@dataclass
class Runtime:
    api: AsyncApiClient
    local: LocalStore
    audio: AudioController
    ca_path: str
    is_android: bool
    platform: str


async def _application_data_root() -> Path:
    env_root = os.environ.get("FLET_APP_STORAGE_DATA")
    if env_root:
        return Path(env_root)
    try:
        directory = await ft.StoragePaths().get_application_support_directory()
        if directory:
            return Path(directory)
    except Exception:  # noqa: BLE001 - на web/desktop API может быть недоступен
        pass
    cache = os.environ.get("FLET_APP_STORAGE_CACHE") or tempfile.gettempdir()
    return Path(cache)


async def build_runtime(page: ft.Page, *, is_android: bool) -> Runtime:
    """Создаёт реальные API, secure storage, локальное хранилище и аудио."""

    local = LocalStore(await _application_data_root() / "aiinterview")
    local.initialize()

    ca_path = resolve_ca_bundle()
    configured = local.settings.backend_url
    try:
        backend_url = normalize_base_url(configured or default_base_url(is_android))
    except ConfigError:
        backend_url = default_base_url(is_android)
        local.settings.backend_url = backend_url
        local.save_settings()

    token_store = SecureTokenStore(fss.SecureStorage())
    api = AsyncApiClient(backend_url, ca_path, token_store)
    audio = AudioController(page, local)
    audio.mount()
    platform = getattr(page.platform, "value", str(page.platform or "macos"))
    return Runtime(
        api=api,
        local=local,
        audio=audio,
        ca_path=ca_path,
        is_android=is_android,
        platform=platform,
    )
