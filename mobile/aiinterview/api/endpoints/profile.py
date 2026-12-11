"""Профиль, согласие и удаление данных."""

from __future__ import annotations

from typing import Any

from ...models import (
    ConsentReceipt,
    Deletion,
    Me,
    User,
)


class ProfileEndpoints:
    async def get_me(self) -> Me:
        payload = await self._request("GET", "/me")
        return Me.from_dict(payload)

    async def patch_me(
        self,
        *,
        name: str | None = None,
        theme: str | None = None,
        idempotency_key: str | None = None,
    ) -> User:
        body: dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if theme is not None:
            body["theme"] = theme
        payload = await self._request(
            "PATCH",
            "/me",
            json_body=body,
            idempotency_key=idempotency_key,
        )
        return User.from_dict((payload or {}).get("user"))

    async def delete_me(self, *, idempotency_key: str | None = None) -> Deletion:
        payload = await self._request("DELETE", "/me", idempotency_key=idempotency_key)
        return Deletion.from_dict(payload)

    async def accept_consent(
        self, version: str, *, idempotency_key: str | None = None
    ) -> ConsentReceipt:
        payload = await self._request(
            "POST",
            "/consents",
            json_body={"version": version},
            idempotency_key=idempotency_key,
        )
        return ConsentReceipt.from_dict(payload)

    async def delete_audio(self, *, idempotency_key: str | None = None) -> None:
        await self._request("DELETE", "/me/audio", idempotency_key=idempotency_key)
