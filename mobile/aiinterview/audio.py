"""Запись, прослушивание и удаление локального аудио."""

from __future__ import annotations

import time

import flet as ft
import flet_audio as fa
import flet_audio_recorder as far
import flet_permission_handler as fph

from .local_store import LocalStore
from .validators import MAX_AUDIO_SECONDS


class AudioController:
    """Обёртка над Flet-плагинами с понятными ошибками для UI."""

    def __init__(self, page: ft.Page, local: LocalStore) -> None:
        self.page = page
        self.local = local
        self.recorder = far.AudioRecorder(
            configuration=far.AudioRecorderConfiguration(
                encoder=far.AudioEncoder.WAV,
                channels=1,
                sample_rate=16000,
            )
        )
        self.permissions = fph.PermissionHandler()
        self.player: fa.Audio | None = None
        self.recording = False
        self.path: str | None = None
        self.started_at: float | None = None
        self.last_error: str | None = None
        self.permission_denied = False
        self._mounted = False

    def mount(self) -> None:
        if self._mounted:
            return
        try:
            self.page.services.append(self.recorder)
            self.page.services.append(self.permissions)
        except Exception:  # noqa: BLE001 - сервисы могут быть недоступны в web
            pass
        self._mounted = True

    @property
    def elapsed_seconds(self) -> int:
        if self.started_at is None:
            return 0
        return min(int(time.monotonic() - self.started_at), int(MAX_AUDIO_SECONDS))

    async def request_permission(self) -> bool:
        self.last_error = None
        try:
            status = await self.permissions.get_status(fph.Permission.MICROPHONE)
            if status != fph.PermissionStatus.GRANTED:
                status = await self.permissions.request(fph.Permission.MICROPHONE)
        except Exception:  # noqa: BLE001
            status = None
        if status == fph.PermissionStatus.GRANTED:
            self.permission_denied = False
            return True
        self.permission_denied = True
        if status == fph.PermissionStatus.PERMANENTLY_DENIED:
            self.last_error = (
                "Микрофон запрещён в настройках Android. Откройте настройки "
                "приложения или ответьте текстом."
            )
        else:
            self.last_error = (
                "Без разрешения на микрофон запись недоступна. "
                "Разрешите микрофон или ответьте текстом."
            )
        return False

    async def open_settings(self) -> None:
        try:
            await self.permissions.open_app_settings()
        except Exception:  # noqa: BLE001
            pass

    async def start(self) -> bool:
        if self.recording:
            return True
        self.last_error = None
        if not await self.request_permission():
            return False
        path = self.local.new_audio_path(".wav")
        try:
            started = await self.recorder.start_recording(output_path=path)
        except Exception:  # noqa: BLE001
            started = False
        if not started:
            self.local.delete_audio(path)
            self.last_error = (
                "Не удалось начать запись. Проверьте микрофон или ответьте текстом."
            )
            return False
        self.recording = True
        self.path = path
        self.started_at = time.monotonic()
        return True

    async def stop(self) -> str | None:
        if not self.recording:
            return self.path
        try:
            result = await self.recorder.stop_recording()
        except Exception:  # noqa: BLE001
            result = None
        self.recording = False
        self.started_at = None
        if result:
            if self.path and result != self.path:
                self.local.delete_audio(self.path)
            self.path = result
        return self.path

    async def cancel(self) -> None:
        if self.recording:
            try:
                await self.recorder.cancel_recording()
            except Exception:  # noqa: BLE001
                pass
        self.recording = False
        self.started_at = None
        if self.path:
            self.local.delete_audio(self.path)
        self.path = None

    async def discard(self, path: str | None) -> None:
        if self.player is not None and path and self.player.src == path:
            await self.stop_playback()
        if path:
            self.local.delete_audio(path)
        if self.path == path:
            self.path = None

    async def play(self, path: str) -> None:
        await self.stop_playback()
        audio = fa.Audio(src=path, autoplay=True)
        try:
            self.page.services.append(audio)
        except Exception:  # noqa: BLE001
            pass
        self.player = audio
        try:
            self.page.update()
        except Exception:  # noqa: BLE001
            pass

    async def stop_playback(self) -> None:
        if self.player is None:
            return
        player, self.player = self.player, None
        try:
            await player.release()
        except Exception:  # noqa: BLE001
            pass
        try:
            if player in self.page.services:
                self.page.services.remove(player)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.page.update()
        except Exception:  # noqa: BLE001
            pass
