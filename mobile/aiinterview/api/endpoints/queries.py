"""Чтение каталога и статистики."""

from __future__ import annotations

from ...models import (
    Catalog,
    Statistics,
)


class QueryEndpoints:
    async def get_catalog(self, level: str) -> Catalog:
        payload = await self._request(
            "GET", "/catalog", params={"level": level}, auth=True, idempotent=False
        )
        return Catalog.from_dict(payload)

    async def get_statistics(self) -> Statistics:
        payload = await self._request("GET", "/statistics", auth=True, idempotent=False)
        return Statistics.from_dict(payload)
