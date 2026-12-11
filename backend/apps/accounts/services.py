"""Операции аккаунта и сессий."""

from __future__ import annotations

from uuid import UUID

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import status

from apps.accounts.models import AccountDeletion, Consent, DeviceSession, User
from apps.accounts.tokens import (
    access_expires_in,
    hash_refresh_token,
    issue_access_token,
    new_refresh_token,
    refresh_expiry,
)
from apps.common.errors import INVALID_INPUT, UNAUTHENTICATED, APIError, invalid
from apps.common.rate_limit import refund_login_failure_slot, reserve_login_failure_slot
from apps.interviews.services.completion import (
    cancel_pending_work_for_user,
    delete_user_audio,
)
from apps.interviews.services.locking import lock_user


def register_account(*, email: str, password: str, name: str) -> User:
    try:
        with transaction.atomic():
            return User.objects.create_user(email=email, password=password, name=name)
    except IntegrityError:
        raise APIError(
            status.HTTP_400_BAD_REQUEST,
            INVALID_INPUT,
            "Email уже зарегистрирован",
            {"fields": {"email": ["Email уже зарегистрирован"]}},
        )


def _session_tokens(session: DeviceSession, refresh: str) -> dict[str, str | int]:
    return {
        "access": issue_access_token(session.user_id, session.pk),
        "refresh": refresh,
        "expires_in": access_expires_in(),
    }


def login_account(*, email: str, password: str, ip: str) -> dict[str, str | int]:
    reserve_login_failure_slot(email, ip)
    with transaction.atomic():
        user = User.objects.select_for_update().filter(email__iexact=email).first()
        if user is None or not user.is_active or not user.check_password(password):
            raise APIError(
                status.HTTP_401_UNAUTHORIZED,
                UNAUTHENTICATED,
                "Неверный email или пароль",
            )
        refresh = new_refresh_token()
        session = DeviceSession.objects.create(
            user=user,
            refresh_hash=hash_refresh_token(refresh),
            expires_at=refresh_expiry(),
        )
    refund_login_failure_slot(email, ip)
    return _session_tokens(session, refresh)


def refresh_session(*, refresh: str) -> dict[str, str | int]:
    token_hash = hash_refresh_token(refresh)
    with transaction.atomic():
        session = (
            DeviceSession.objects.filter(refresh_hash=token_hash)
            .only("pk", "user_id")
            .first()
        )
        if session is None:
            raise APIError(
                status.HTTP_401_UNAUTHORIZED,
                UNAUTHENTICATED,
                "Refresh-токен недействителен",
            )

        # При ротации и удалении аккаунта порядок один: User → DeviceSession.
        lock_user(session.user_id)
        session = (
            DeviceSession.objects.select_for_update()
            .select_related("user")
            .filter(pk=session.pk, refresh_hash=token_hash)
            .first()
        )
        now = timezone.now()
        if (
            session is None
            or session.revoked_at is not None
            or session.expires_at <= now
            or not session.user.is_active
        ):
            raise APIError(
                status.HTTP_401_UNAUTHORIZED,
                UNAUTHENTICATED,
                "Refresh-токен недействителен",
            )

        new_refresh = new_refresh_token()
        session.refresh_hash = hash_refresh_token(new_refresh)
        session.last_used_at = now
        session.expires_at = refresh_expiry()
        session.save(update_fields=["refresh_hash", "last_used_at", "expires_at"])
        return _session_tokens(session, new_refresh)


@transaction.atomic
def revoke_session(*, user: User, session_id: UUID, refresh: str) -> None:
    session = (
        DeviceSession.objects.select_for_update()
        .filter(pk=session_id, user=user)
        .first()
    )
    if (
        session is None
        or session.revoked_at is not None
        or hash_refresh_token(refresh) != session.refresh_hash
    ):
        raise APIError(
            status.HTTP_401_UNAUTHORIZED,
            UNAUTHENTICATED,
            "Refresh-токен не соответствует сессии",
        )
    session.revoked_at = timezone.now()
    session.save(update_fields=["revoked_at"])


def latest_consent(user: User) -> str | None:
    return (
        Consent.objects.filter(user=user)
        .order_by("-accepted_at")
        .values_list("version", flat=True)
        .first()
    )


@transaction.atomic
def update_profile(
    user: User, *, name: str | None = None, theme: str | None = None
) -> User:
    user = lock_user(user.pk)
    changes = {
        field: value
        for field, value in (("name", name), ("theme", theme))
        if value is not None
    }
    for field, value in changes.items():
        setattr(user, field, value)
    user.save(update_fields=list(changes))
    return user


def deactivate_account(user: User, now) -> AccountDeletion:
    """Начинает удаление. Вызывающий код держит блокировку User."""
    deletion, _created = AccountDeletion.objects.get_or_create(user=user)
    cancel_pending_work_for_user(user, now)
    user.is_active = False
    user.save(update_fields=["is_active"])
    return deletion


def request_account_deletion(user: User) -> AccountDeletion:
    now = timezone.now()
    with transaction.atomic():
        return deactivate_account(lock_user(user.pk), now)


@transaction.atomic
def request_audio_deletion(user: User) -> None:
    user = lock_user(user.pk)
    delete_user_audio(user, timezone.now())


def accept_consent(user: User, *, version: str) -> Consent:
    current = settings.CONSENT_VERSION
    if version != current:
        raise invalid(
            "Версия согласия не совпадает с текущей",
            {"consent_version": current},
        )
    with transaction.atomic():
        user = lock_user(user.pk)
        consent, _ = Consent.objects.get_or_create(user=user, version=version)
    return consent
