"""Сессия пользователя, авторизация и согласие."""

from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from ..config import (
    DEFAULT_CONSENT_VERSION,
)
from ..errors import (
    ApiError,
    AppError,
    AuthExpired,
    NetworkError,
    TlsError,
    ValidationError,
)
from ..models import (
    Interview,
)
from .concurrency import _auth_serialized, _session_task
from .state import HistoryState, Route, SetupState


class SessionActions:
    def _invalidate_session(self) -> None:
        self._session_generation += 1
        if hasattr(self.api, "invalidate_session"):
            self.api.invalidate_session()
        current_task = asyncio.current_task()
        for task in tuple(self._session_tasks) + tuple(self._answer_tasks):
            if task is not current_task:
                task.cancel()

    async def _forget_tokens(self) -> None:
        if hasattr(self.api, "_save_tokens"):
            await self.api._save_tokens(None)
        elif hasattr(self.api, "tokens"):
            self.api.tokens = None

    async def _clear_session(self) -> None:
        self._invalidate_session()
        self.cancel_polling()
        if self.audio.recording:
            await self.cancel_recording()
        await self._forget_tokens()
        async with self._audio_lock:
            if self.audio.recording:
                await self.audio.cancel()
            self.local.clear_all_drafts()
            self.local.clear_all_audio()
        self.local.settings.accepted_consent_version = None
        self.local.save_settings()
        self.user = None
        self.consent_version = None
        self.history = HistoryState()
        self.catalogs.clear()
        self.catalog_index = None
        self.statistics = None
        self.statistics_error = None
        self.current_interview = None
        self.active_interview = None
        self.processing = None
        self.setup = SetupState()
        self.after_consent = None
        self.consent_return = None
        self.actions.clear_all()

    @_auth_serialized
    async def _handle_session_lost(
        self, expected_generation: int | None = None
    ) -> None:
        await self._handle_session_lost_unlocked(expected_generation)

    async def _handle_session_lost_unlocked(
        self, expected_generation: int | None = None
    ) -> None:
        if (
            expected_generation is not None
            and expected_generation != self._session_generation
        ):
            return
        await self._clear_session()
        self.route_stack = [Route("login")]
        self.last_error = AuthExpired("Сессия истекла. Войдите снова.")
        self.refresh()

    def _apply_me(self, me) -> None:
        self.user = me.user
        self.consent_version = me.consent_version
        theme = (
            me.user.theme if me.user.theme in ("light", "dark", "system") else "system"
        )
        self.theme = theme
        self.local.settings.theme = theme
        self.local.settings.backend_url = self.backend_url
        if me.consent_version:
            self.local.settings.accepted_consent_version = me.consent_version
        self.local.save_settings()

    @_session_task
    async def bootstrap(self) -> None:
        generation = self._session_generation
        self.route_stack = [Route("startup")]
        self.refresh()
        try:
            if hasattr(self.api, "initialize"):
                await self.api.initialize()
        except Exception:  # noqa: BLE001
            pass
        tokens = getattr(self.api, "tokens", None)
        if not tokens:
            self.replace_route("login")
            return
        try:
            me = await self.api.get_me()
        except AuthExpired:
            self.replace_route("login")
            return
        except (NetworkError, TlsError, ApiError) as exc:
            self.last_error = exc
            self.retry_action = self.bootstrap
            self.offline = isinstance(exc, NetworkError)
            self.route_stack = [Route("startup_error")]
            self.refresh()
            return
        if generation != self._session_generation:
            return
        self._apply_me(me)
        active = await self._find_active_interview()
        if generation != self._session_generation:
            return
        self.active_interview = active
        if active is not None:
            await self.open_interview(active)
        else:
            self.replace_route("home")

    async def _begin_authentication(self) -> None:
        self._invalidate_session()
        await self._forget_tokens()
        self.form_field_errors = {}

    async def _find_active_interview(self) -> Interview | None:
        try:
            return await self.api.get_active_interview()
        except (NetworkError, TlsError, ApiError):
            return None

    def _open_home_after_authentication(self) -> None:
        self.replace_route("home")
        if self.consent_version is None:
            self.open_consent(return_route=Route("home"), after=None, fresh=True)

    @_auth_serialized
    async def login(self, email: str, password: str) -> bool:
        await self._begin_authentication()
        generation = self._session_generation
        try:
            await self.api.login(email, password)
            me = await self.api.get_me()
        except ValidationError as exc:
            self.form_field_errors = dict(exc.field_errors)
            self.set_error(exc)
            return False
        except AppError as exc:
            self.set_error(exc)
            return False
        if generation != self._session_generation:
            return False
        self._apply_me(me)
        self.actions.clear_all()
        active = await self._find_active_interview()
        if generation != self._session_generation:
            return False
        self.active_interview = active
        if active is not None:
            await self.open_interview(active)
        else:
            self._open_home_after_authentication()
        return True

    @_auth_serialized
    async def register(self, name: str, email: str, password: str) -> bool:
        await self._begin_authentication()
        generation = self._session_generation
        try:
            await self.api.register(email, password, name)
            await self.api.login(email, password)
            me = await self.api.get_me()
        except ValidationError as exc:
            self.form_field_errors = dict(exc.field_errors)
            self.set_error(exc)
            return False
        except AppError as exc:
            self.set_error(exc)
            return False
        if generation != self._session_generation:
            return False
        self._apply_me(me)
        self.actions.clear_all()
        self._open_home_after_authentication()
        return True

    @_auth_serialized
    async def logout(self) -> None:
        revoked = False
        try:
            revoked = await self.api.logout()
        except Exception:  # noqa: BLE001
            pass
        await self._clear_session()
        self.backend_url_draft = None
        self.backend_url_revision += 1
        self.connection_message = None
        self.replace_route("login")
        self.notify(
            "Выход выполнен, сессия на сервере отозвана."
            if revoked
            else "Выполнен локальный выход. Отзыв сессии на сервере не подтверждён."
        )

    @_auth_serialized
    async def delete_account(self) -> None:
        key = self.actions.get("delete_account")
        try:
            await self.api.delete_me(idempotency_key=key)
        except AppError as exc:
            self.set_error(exc)
            return
        await self._clear_session()
        self.route_stack = [Route("login")]
        self.last_error = None
        self.refresh()
        self.notify("Аккаунт деактивирован. Данные удаляются в течение 24 часов.")

    def open_consent(
        self,
        *,
        return_route: Route | None = None,
        after: Callable[[], Awaitable[None]] | None = None,
        fresh: bool = False,
    ) -> None:
        self.consent_return = return_route or self.current_route
        self.after_consent = after
        self.navigate("consent")

    def guard_consent(self, action: Callable[[], Awaitable[None]]) -> bool:
        if self.consent_version is not None:
            return True
        self.open_consent(return_route=self.current_route, after=action)
        return False

    @_session_task
    async def accept_consent(self) -> bool:
        key = self.actions.get("consent")
        version = self.known_consent_version or DEFAULT_CONSENT_VERSION
        try:
            receipt = await self.api.accept_consent(version, idempotency_key=key)
        except ValidationError as exc:
            current = (exc.details or {}).get("consent_version")
            if current and current != version:
                self.known_consent_version = current
                try:
                    receipt = await self.api.accept_consent(
                        current, idempotency_key=self.actions.get("consent:current")
                    )
                except AppError as inner:
                    self.set_error(inner)
                    return False
            else:
                self.set_error(exc)
                return False
        except AppError as exc:
            self.set_error(exc)
            return False
        self.actions.clear("consent")
        self.actions.clear("consent:current")
        self.consent_version = receipt.version
        self.known_consent_version = receipt.version
        self.local.settings.accepted_consent_version = receipt.version
        self.local.save_settings()
        action = self.after_consent
        self.after_consent = None
        if action is not None:
            await action()
        else:
            target = self.consent_return or Route("home")
            self.replace_route(target.name, **target.params)
        return True

    def decline_consent(self) -> None:
        self.after_consent = None
        target = self.consent_return or Route("home")
        self.replace_route(target.name, **target.params)
        self.notify("Без согласия оценка ответов недоступна.")

    def confirm_logout(self) -> None:
        self.confirm(
            "Выйти?",
            "Токены будут удалены с устройства, незавершённые локальные "
            "черновики и аудио будут очищены.",
            self.logout,
            confirm_label="Выйти",
        )
