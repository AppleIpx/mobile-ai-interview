"""Создание, чтение и завершение интервью."""

from __future__ import annotations

from typing import Any

from ...errors import (
    NotFound,
)
from ...models import (
    Interview,
    InterviewPage,
)


class InterviewEndpoints:
    async def create_interview(
        self,
        *,
        mode: str,
        specialization_id: str,
        level: str,
        topic_ids: list[str],
        question_count: int,
        idempotency_key: str | None = None,
    ) -> Interview:
        payload = await self._request(
            "POST",
            "/interviews",
            json_body={
                "mode": mode,
                "specialization_id": specialization_id,
                "level": level,
                "topic_ids": topic_ids,
                "question_count": question_count,
            },
            idempotency_key=idempotency_key,
        )
        return Interview.from_dict(payload)

    async def list_interviews(
        self, *, cursor: str | None = None, limit: int = 20
    ) -> InterviewPage:
        if not 1 <= limit <= 100:
            raise ValueError("limit должен быть 1–100")
        params: dict[str, Any] = {"limit": limit}
        if cursor:
            params["cursor"] = cursor
        payload = await self._request(
            "GET", "/interviews", params=params, auth=True, idempotent=False
        )
        return InterviewPage.from_dict(payload)

    async def get_active_interview(self) -> Interview | None:
        try:
            payload = await self._request(
                "GET", "/interviews/active", auth=True, idempotent=False
            )
        except NotFound:
            return None
        return Interview.from_dict(payload)

    async def get_interview(self, interview_id: str) -> Interview:
        payload = await self._request(
            "GET",
            f"/interviews/{interview_id}",
            auth=True,
            idempotent=False,
        )
        return Interview.from_dict(payload)

    async def finish_interview(
        self, interview_id: str, *, idempotency_key: str | None = None
    ) -> Interview:
        payload = await self._request(
            "POST",
            f"/interviews/{interview_id}/finish",
            json_body={},
            idempotency_key=idempotency_key,
        )
        return Interview.from_dict(payload)

    async def skip_item(
        self, item_id: str, *, idempotency_key: str | None = None
    ) -> Interview:
        payload = await self._request(
            "POST",
            f"/items/{item_id}/skip",
            json_body={},
            idempotency_key=idempotency_key,
        )
        return Interview.from_dict(payload)
