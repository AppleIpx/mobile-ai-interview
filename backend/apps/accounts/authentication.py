"""Аутентификация по подписанному access-токену, привязанному к сессии."""

from __future__ import annotations

from django.core import signing
from django.utils import timezone
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from apps.accounts.models import DeviceSession
from apps.accounts.tokens import ACCESS_SALT, ACCESS_TTL_SECONDS


class AccessTokenAuthentication(BaseAuthentication):
    keyword = "Bearer"

    def authenticate(self, request):
        header = request.headers.get("Authorization", "")
        parts = header.split()
        if not parts or parts[0].lower() != self.keyword.lower():
            return None
        if len(parts) != 2:
            raise AuthenticationFailed("Некорректный Authorization")
        try:
            payload = signing.loads(
                parts[1],
                salt=ACCESS_SALT,
                max_age=ACCESS_TTL_SECONDS,
            )
        except signing.BadSignature:
            raise AuthenticationFailed("Нет или истёк токен")

        session = (
            DeviceSession.objects.select_related("user")
            .filter(
                pk=payload.get("sid"),
                user_id=payload.get("uid"),
                revoked_at__isnull=True,
                expires_at__gt=timezone.now(),
            )
            .first()
        )
        if session is None or not session.user.is_active:
            raise AuthenticationFailed("Нет или истёк токен")
        return (session.user, session)

    def authenticate_header(self, request) -> str:
        return self.keyword
