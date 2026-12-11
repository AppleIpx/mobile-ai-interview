"""Подписанные access-токены и однократно ротируемые refresh-токены."""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.utils import timezone

ACCESS_SALT = "aiinterview.access"
ACCESS_TTL_SECONDS = settings.ACCESS_TOKEN_TTL_SECONDS
REFRESH_TTL_DAYS = settings.REFRESH_TOKEN_TTL_DAYS


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue_access_token(user_id, session_id) -> str:
    return signing.dumps(
        {"uid": str(user_id), "sid": str(session_id)},
        salt=ACCESS_SALT,
        compress=True,
    )


def access_expires_in() -> int:
    return int(ACCESS_TTL_SECONDS)


def refresh_expiry():
    return timezone.now() + timedelta(days=REFRESH_TTL_DAYS)
