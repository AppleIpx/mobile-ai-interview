"""Хранение токенов: только Keystore-backed secure storage."""

from __future__ import annotations

from typing import Protocol

from .models import Tokens

ACCESS_KEY = "aiinterview_access_token"
REFRESH_KEY = "aiinterview_refresh_token"
REFRESH_PENDING_KEY = "aiinterview_refresh_pending"
ORIGIN_KEY = "aiinterview_token_origin"


class TokenStore(Protocol):
    async def load(self) -> Tokens | None: ...

    async def save(self, tokens: Tokens) -> None: ...

    async def clear(self) -> None: ...


class InMemoryTokenStore:
    """Хранилище для тестов; в продукт не попадает."""

    def __init__(self, tokens: Tokens | None = None) -> None:
        self.tokens = tokens
        self.refresh_pending = False

    async def is_refresh_pending(self) -> bool:
        return self.refresh_pending

    async def set_refresh_pending(self, pending: bool) -> None:
        self.refresh_pending = pending

    async def load(self) -> Tokens | None:
        return self.tokens

    async def save(self, tokens: Tokens) -> None:
        self.tokens = tokens

    async def clear(self) -> None:
        self.tokens = None
        self.refresh_pending = False


class SecureTokenStore:
    """Обёртка над ``flet_secure_storage``.

    Если одна из частей пары отсутствует или чтение не удалось, пара считается
    недействительной и удаляется: приложение потребует вход. Значения токенов
    никогда не логируются.
    """

    def __init__(self, storage) -> None:
        self._storage = storage
        self._origin: str | None = None

    def set_origin(self, origin: str) -> None:
        from .config import normalize_base_url

        self._origin = normalize_base_url(origin)

    async def is_refresh_pending(self) -> bool:
        return bool(await self._storage.get(REFRESH_PENDING_KEY))

    async def set_refresh_pending(self, pending: bool) -> None:
        if pending:
            await self._storage.set(REFRESH_PENDING_KEY, "1")
        else:
            await self._storage.remove(REFRESH_PENDING_KEY)

    async def load(self) -> Tokens | None:
        try:
            origin = await self._storage.get(ORIGIN_KEY)
            if not self._origin or origin != self._origin:
                return None
            access = await self._storage.get(ACCESS_KEY)
            refresh = await self._storage.get(REFRESH_KEY)
        except Exception:  # noqa: BLE001 - не раскрываем детали клиенту
            return None
        if not access or not refresh:
            if access or refresh:
                await self.clear()
            return None
        return Tokens(access=access, refresh=refresh)

    async def save(self, tokens: Tokens) -> None:
        if not self._origin:
            raise ValueError("Не указан origin токенов")
        await self._storage.set(ORIGIN_KEY, "")
        await self._storage.set(ACCESS_KEY, tokens.access)
        await self._storage.set(REFRESH_KEY, tokens.refresh)
        await self._storage.set(ORIGIN_KEY, self._origin)

    async def clear(self) -> None:
        for key in (ORIGIN_KEY, ACCESS_KEY, REFRESH_KEY, REFRESH_PENDING_KEY):
            try:
                await self._storage.remove(key)
            except Exception:  # noqa: BLE001
                pass
