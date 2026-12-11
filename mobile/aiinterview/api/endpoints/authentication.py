"""Запросы входа и протокол токенов."""

from __future__ import annotations

from ...errors import (
    ApiError,
)
from ...models import (
    Tokens,
    User,
)


class AuthenticationEndpoints:
    async def register(self, email: str, password: str, name: str) -> User:
        payload = await self._request(
            "POST",
            "/auth/register",
            json_body={"email": email, "password": password, "name": name},
            auth=False,
            idempotent=False,
        )
        return User.from_dict((payload or {}).get("user"))

    async def login(self, email: str, password: str) -> Tokens:
        epoch = self._session_epoch
        payload = await self._request(
            "POST",
            "/auth/login",
            json_body={"email": email, "password": password},
            auth=False,
            idempotent=False,
        )
        tokens = Tokens.from_dict(payload)
        if not tokens.is_complete():
            raise ApiError("Сервер не вернул токены")
        await self._save_tokens(tokens, epoch=epoch)
        self._refresh_uncertain = False
        self._session_lost_notified = False
        await self._set_refresh_pending(False, epoch)
        return tokens

    async def logout(self) -> bool:
        epoch = self._session_epoch
        tokens = self._tokens
        if tokens is None:
            return False
        try:
            await self._request(
                "POST",
                "/auth/logout",
                json_body={"refresh": tokens.refresh},
                auth=True,
                idempotent=False,
                allow_refresh=True,
            )
            return True
        finally:
            await self._save_tokens(None, epoch=epoch)
