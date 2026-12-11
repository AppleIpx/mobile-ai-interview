"""Ключи идемпотентности на пользовательское действие.

Один ключ живёт до подтверждённого успеха: сетевые повторы, 429 и 5xx
используют его же. Новое действие (другой вопрос, другой ответ) получает
новый ключ.
"""

from __future__ import annotations

import base64
import hashlib
import uuid
from pathlib import Path

from .local_store import LocalStore


class ActionKeys:
    def __init__(self, store: LocalStore | None = None) -> None:
        self._store = store
        self._path: Path | None = store.root / "pending-actions.json" if store else None
        data = store._read_json(self._path) if store and self._path else None
        self._keys: dict[str, str] = (
            dict(data.get("keys", {})) if isinstance(data, dict) else {}
        )
        self._bodies: dict[str, str] = (
            dict(data.get("bodies", {})) if isinstance(data, dict) else {}
        )
        self._payloads: dict[str, str] = (
            dict(data.get("payloads", {})) if isinstance(data, dict) else {}
        )

    def _save(self) -> None:
        if self._store and self._path:
            self._store._atomic_write(
                self._path,
                {
                    "keys": self._keys,
                    "bodies": self._bodies,
                    "payloads": self._payloads,
                },
            )

    def bind(self, action: str, body: bytes) -> str:
        fingerprint = hashlib.sha256(body).hexdigest()
        previous = self._bodies.get(action)
        if previous is not None and previous != fingerprint:
            raise ValueError(
                "Предыдущий ответ ещё не подтверждён сервером. Повторите его отправку."
            )
        self._bodies[action] = fingerprint
        if action.startswith(("text:", "patch:", "submit:")):
            self._payloads[action] = base64.b64encode(body).decode("ascii")
        key = self.get(action)
        self._save()
        return key

    def matches(self, action: str, body: bytes) -> bool:
        return self._bodies.get(action) == hashlib.sha256(body).hexdigest()

    def previous_body(self, action: str) -> bytes | None:
        encoded = self._payloads.get(action)
        return base64.b64decode(encoded) if encoded else None

    def get(self, action: str) -> str:
        key = self._keys.get(action)
        if key is None:
            key = str(uuid.uuid4())
            self._keys[action] = key
            self._save()
        return key

    def peek(self, action: str) -> str | None:
        return self._keys.get(action)

    def clear(self, action: str) -> None:
        self._keys.pop(action, None)
        self._bodies.pop(action, None)
        self._payloads.pop(action, None)
        self._save()

    def clear_all(self) -> None:
        self._keys.clear()
        self._bodies.clear()
        self._payloads.clear()
        self._save()
