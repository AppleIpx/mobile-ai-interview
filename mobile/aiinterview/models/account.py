"""Профиль, сессия и согласие из API."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .parsing import _dict, parse_datetime


@dataclass(frozen=True)
class ErrorInfo:
    code: str = ""
    message: str = ""
    request_id: str | None = None

    @classmethod
    def from_dict(cls, payload: Any) -> "ErrorInfo | None":
        if not isinstance(payload, dict):
            return None
        return cls(
            code=str(payload.get("code") or ""),
            message=str(payload.get("message") or ""),
            request_id=payload.get("request_id"),
        )


@dataclass(frozen=True)
class User:
    id: str
    email: str
    name: str
    theme: str = "system"

    @classmethod
    def from_dict(cls, payload: Any) -> "User":
        data = _dict(payload)
        return cls(
            id=str(data.get("id") or ""),
            email=str(data.get("email") or ""),
            name=str(data.get("name") or ""),
            theme=str(data.get("theme") or "system"),
        )


@dataclass(frozen=True)
class Tokens:
    access: str
    refresh: str
    expires_in: int = 0

    @classmethod
    def from_dict(cls, payload: Any) -> "Tokens":
        data = _dict(payload)
        return cls(
            access=str(data.get("access") or ""),
            refresh=str(data.get("refresh") or ""),
            expires_in=int(data.get("expires_in") or 0),
        )

    def is_complete(self) -> bool:
        return bool(self.access and self.refresh)


@dataclass(frozen=True)
class Me:
    user: User
    consent_version: str | None = None

    @classmethod
    def from_dict(cls, payload: Any) -> "Me":
        data = _dict(payload)
        version = data.get("consent_version")
        return cls(
            user=User.from_dict(data.get("user")),
            consent_version=str(version) if version is not None else None,
        )


@dataclass(frozen=True)
class ConsentReceipt:
    version: str
    accepted_at: datetime | None

    @classmethod
    def from_dict(cls, payload: Any) -> "ConsentReceipt":
        data = _dict(payload)
        return cls(
            version=str(data.get("version") or ""),
            accepted_at=parse_datetime(data.get("accepted_at")),
        )


@dataclass(frozen=True)
class Deletion:
    deletion_id: str
    state: str

    @classmethod
    def from_dict(cls, payload: Any) -> "Deletion":
        data = _dict(payload)
        return cls(
            deletion_id=str(data.get("deletion_id") or ""),
            state=str(data.get("state") or ""),
        )
