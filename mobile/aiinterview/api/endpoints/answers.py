"""Формирование и отправка текстовых и голосовых ответов."""

from __future__ import annotations

from ...models import (
    ActionResult,
    Answer,
)
from ...validators import audio_content_type, validate_audio_file, validate_text


class AnswerEndpoints:
    async def create_text_answer(
        self,
        item_id: str,
        kind: str,
        text: str,
        *,
        idempotency_key: str | None = None,
    ) -> Answer:
        validate_text(text)
        payload = await self._request(
            "POST",
            f"/items/{item_id}/answers",
            json_body={"kind": kind, "text": text},
            idempotency_key=idempotency_key,
        )
        return Answer.from_dict(payload)

    async def create_audio_answer(
        self,
        item_id: str,
        kind: str,
        file_path: str,
        *,
        idempotency_key: str | None = None,
    ) -> Answer:
        path = validate_audio_file(file_path)
        content = path.read_bytes()
        payload = await self._request(
            "POST",
            f"/items/{item_id}/answers",
            data={"kind": kind},
            files={
                "file": (
                    path.name,
                    content,
                    audio_content_type(path),
                )
            },
            idempotency_key=idempotency_key,
            timeout=(5.0, 120.0),
        )
        return Answer.from_dict(payload)

    async def patch_answer(
        self, answer_id: str, text: str, *, idempotency_key: str | None = None
    ) -> Answer:
        validate_text(text)
        payload = await self._request(
            "PATCH",
            f"/answers/{answer_id}",
            json_body={"text": text},
            idempotency_key=idempotency_key,
        )
        return Answer.from_dict(payload)

    async def submit_answer(
        self, answer_id: str, *, idempotency_key: str | None = None
    ) -> ActionResult:
        payload = await self._request(
            "POST",
            f"/answers/{answer_id}/submit",
            json_body={},
            idempotency_key=idempotency_key,
        )
        return ActionResult.from_dict(payload)

    async def retry_answer(
        self, answer_id: str, *, idempotency_key: str | None = None
    ) -> ActionResult:
        payload = await self._request(
            "POST",
            f"/answers/{answer_id}/retry",
            json_body={},
            idempotency_key=idempotency_key,
        )
        return ActionResult.from_dict(payload)

    async def get_answer(self, answer_id: str) -> Answer:
        payload = await self._request(
            "GET", f"/answers/{answer_id}", auth=True, idempotent=False
        )
        return Answer.from_dict(payload)
