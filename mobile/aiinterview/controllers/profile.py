"""Профиль, тема и адрес сервера."""

from __future__ import annotations

from ..config import (
    normalize_base_url,
)
from ..errors import (
    AppError,
    AuthExpired,
    ValidationError,
)
from .concurrency import _auth_serialized, _session_task
from .state import Route


class ProfileActions:
    @_session_task
    async def save_profile_name(self, name: str) -> bool:
        from ..validators import validate_name

        try:
            clean = validate_name(name)
        except ValidationError as exc:
            self.set_error(exc)
            return False
        key = self.actions.get("profile:name")
        try:
            user = await self.api.patch_me(name=clean, idempotency_key=key)
        except AppError as exc:
            self.set_error(exc, retry=lambda: self.save_profile_name(name))
            return False
        self.actions.clear("profile:name")
        self.user = user
        self.clear_error()
        self.refresh()
        self.notify("Имя сохранено.")
        return True

    @_session_task
    async def set_theme(self, value: str) -> None:
        if value not in ("light", "dark", "system") or value == self.theme:
            return
        previous = self.theme
        key = self.actions.get("profile:theme")
        try:
            user = await self.api.patch_me(theme=value, idempotency_key=key)
        except AppError as exc:
            self.theme = previous
            self.set_error(exc, retry=lambda: self.set_theme(value))
            return
        self.actions.clear("profile:theme")
        self.user = user
        self.theme = value
        self.local.settings.theme = value
        self.local.save_settings()
        self.clear_error()
        self.refresh()

    def edit_backend_url(self, url: str) -> None:
        previous = (
            self.backend_url
            if self.backend_url_draft is None
            else self.backend_url_draft
        )
        if url != previous:
            self.backend_url_draft = url
            self.backend_url_revision += 1
            self.connection_message = None

    async def check_backend(self, url: str, revision: int | None = None) -> bool:
        probe = await self._probe_backend(url, revision)
        if probe is None:
            return False
        self.connection_message = "Соединение установлено."
        self.refresh()
        return True

    @_auth_serialized
    async def save_backend_url(self, url: str, revision: int | None = None) -> bool:
        probe = await self._probe_backend(url, revision)
        if probe is None:
            return False
        attempt, normalized = probe
        if normalized != normalize_base_url(self.backend_url):
            await self._clear_session()
            self.route_stack = [Route("login")]
        if attempt == self.backend_url_revision:
            self.backend_url_draft = None
        self.backend_url = normalized
        self.local.settings.backend_url = normalized
        self.local.save_settings()
        if hasattr(self.api, "reconfigure"):
            self.api.reconfigure(normalized, self.ca_path)
        message = "Адрес сохранён, соединение установлено."
        if self.user is not None:
            try:
                me = await self.api.get_me()
            except AuthExpired:
                await self._handle_session_lost_unlocked()
                return False
            except AppError as exc:
                message = f"Адрес сохранён, но профиль не загрузился: {exc}"
            else:
                self._apply_me(me)
                self.clear_error()
        if attempt == self.backend_url_revision:
            self.connection_message = message
        self.refresh()
        return True

    @_session_task
    async def delete_audio_files(self) -> None:
        key = self.actions.get("delete_audio")
        try:
            await self.api.delete_audio(idempotency_key=key)
        except AppError as exc:
            self.set_error(exc, retry=self.delete_audio_files)
            return
        self.actions.clear("delete_audio")
        if self.audio.recording:
            await self.cancel_recording()
        async with self._audio_lock:
            self.local.clear_all_audio()
            self.local.prune_missing_audio_refs()
        self.clear_error()
        self.refresh()
        self.notify("Очистка аудио запущена. Текст и оценки сохраняются.")
