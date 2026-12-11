"""Доступность сервера и представление ошибок."""

from __future__ import annotations

import asyncio
import time
from typing import Awaitable, Callable

from ..errors import (
    AppError,
    AuthExpired,
    NetworkError,
    RateLimited,
)


class ConnectionActions:
    async def _invoke(self, factory: Callable[[], Awaitable[None]]) -> None:
        if time.monotonic() >= self._retry_not_before:
            await factory()

    def retry_connection(self) -> None:
        # Повторные нажатия не должны запускать параллельные проверки.
        task = self._connection_retry_task
        if task is not None and not task.done():
            return
        self._connection_retry_task = self.page.run_task(self._retry_connection_async)

    async def _retry_connection_async(self) -> None:
        try:
            await self.api.health()
        except AppError as exc:
            self.set_error(exc)
            return
        self.offline = False
        self.last_error = None
        if self.current_route.name == "home":
            await self.reload_active()
        self.refresh()

    def clear_error(self) -> None:
        self.last_error = None
        self.retry_action = None
        self.offline = False

    def set_error(
        self,
        error: AppError,
        *,
        retry: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        if isinstance(error, AuthExpired):
            self.page.run_task(self._handle_session_lost, self._session_generation)
            return
        self.last_error = error
        self.retry_action = retry
        if isinstance(error, RateLimited) and error.retry_after:
            self._retry_not_before = time.monotonic() + error.retry_after
            self.page.run_task(self._enable_retry_after, self._retry_not_before)
        else:
            self._retry_not_before = 0.0
        if isinstance(error, NetworkError):
            self.offline = True
        self.refresh()

    async def _enable_retry_after(self, deadline: float) -> None:
        await asyncio.sleep(max(0.0, deadline - time.monotonic()))
        if self._retry_not_before == deadline:
            self.refresh()
