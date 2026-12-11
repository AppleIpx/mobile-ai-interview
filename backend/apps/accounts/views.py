"""Регистрация, вход, ротация refresh, logout, профиль и согласия."""

from __future__ import annotations

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Consent, DeviceSession, User
from apps.accounts.serializers import (
    ConsentInputSerializer,
    LoginSerializer,
    ProfileUpdateSerializer,
    RefreshSerializer,
    RegisterSerializer,
    user_payload,
)
from apps.accounts.services import deactivate_account
from apps.accounts.tokens import (
    access_expires_in,
    hash_refresh_token,
    issue_access_token,
    new_refresh_token,
    refresh_expiry,
)
from apps.common.errors import INVALID_INPUT, UNAUTHENTICATED, APIError, invalid
from apps.common.idempotency import idempotent
from apps.common.rate_limit import (
    enforce_login_request_limit,
    refund_login_failure_slot,
    reserve_login_failure_slot,
)
from apps.interviews.services import delete_user_audio


def _token_response(user, session, refresh: str) -> dict:
    return {
        "access": issue_access_token(user.pk, session.pk),
        "refresh": refresh,
        "expires_in": access_expires_in(),
    }


def _lock_active_user(user_id) -> User:
    """Блокирует User и повторно проверяет активность (порядок User → Session)."""
    user = User.objects.select_for_update().filter(pk=user_id).first()
    if user is None or not user.is_active:
        raise APIError(
            status.HTTP_401_UNAUTHORIZED,
            UNAUTHENTICATED,
            "Учётная запись недоступна",
        )
    return user


class RegisterView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    email=serializer.validated_data["email"],
                    password=serializer.validated_data["password"],
                    name=serializer.validated_data["name"],
                )
        except IntegrityError:
            raise APIError(
                400,
                INVALID_INPUT,
                "Email уже зарегистрирован",
                {"fields": {"email": ["Email уже зарегистрирован"]}},
            )
        return Response({"user": user_payload(user)}, status=status.HTTP_201_CREATED)


class LoginView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        enforce_login_request_limit(request)
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]
        password = serializer.validated_data["password"]
        reserve_login_failure_slot(email, request)
        with transaction.atomic():
            user = (
                User.objects.select_for_update()
                .filter(email__iexact=email)
                .first()
            )
            if (
                user is None
                or not user.is_active
                or not user.check_password(password)
            ):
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
        refund_login_failure_slot(email, request)
        return Response(_token_response(user, session, refresh))


class RefreshView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        serializer = RefreshSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        raw = serializer.validated_data["refresh"]
        token_hash = hash_refresh_token(raw)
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
            # Порядок блокировок: User -> DeviceSession, как при удалении аккаунта.
            _lock_active_user(session.user_id)
            session = (
                DeviceSession.objects.select_for_update()
                .select_related("user")
                .filter(pk=session.pk, refresh_hash=token_hash)
                .first()
            )
            # Время берём после захвата блокировок: ожидание могло длиться
            # дольше срока refresh.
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
            # Скользящий срок: 7 дней от последней успешной ротации.
            session.expires_at = refresh_expiry()
            session.save(
                update_fields=["refresh_hash", "last_used_at", "expires_at"]
            )
            return Response(
                _token_response(session.user, session, new_refresh)
            )


class LogoutView(APIView):
    def post(self, request):
        serializer = RefreshSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        raw = serializer.validated_data["refresh"]
        with transaction.atomic():
            session = (
                DeviceSession.objects.select_for_update()
                .filter(pk=request.auth.pk, user=request.user)
                .first()
            )
            if (
                session is None
                or session.revoked_at is not None
                or hash_refresh_token(raw) != session.refresh_hash
            ):
                raise APIError(
                    status.HTTP_401_UNAUTHORIZED,
                    UNAUTHENTICATED,
                    "Refresh-токен не соответствует сессии",
                )
            session.revoked_at = timezone.now()
            session.save(update_fields=["revoked_at"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    def get(self, request):
        consent_version = (
            Consent.objects.filter(user=request.user)
            .order_by("-accepted_at")
            .values_list("version", flat=True)
            .first()
        )
        return Response(
            {"user": user_payload(request.user), "consent_version": consent_version}
        )

    @idempotent
    def patch(self, request):
        serializer = ProfileUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            user = _lock_active_user(request.user.pk)
            changed = []
            for field in ("name", "theme"):
                if field in serializer.validated_data:
                    setattr(user, field, serializer.validated_data[field])
                    changed.append(field)
            user.save(update_fields=changed)
        return Response({"user": user_payload(user)})

    @idempotent
    def delete(self, request):
        now = timezone.now()
        with transaction.atomic():
            user = _lock_active_user(request.user.pk)
            deletion = deactivate_account(user, now)
        return Response(
            {"deletion_id": str(deletion.pk), "state": "pending"},
            status=status.HTTP_202_ACCEPTED,
        )


class AudioDeleteView(APIView):
    """Запрос очистки только собственных аудиофайлов.

    Готовые транскрипты и оценки сохраняются; незавершённые транскрипции
    получают безопасный ``AUDIO_UNAVAILABLE``. Физическое удаление выполняет
    sweeper по durable ``AudioCleanup``.
    """

    @idempotent
    def delete(self, request):
        with transaction.atomic():
            user = _lock_active_user(request.user.pk)
            delete_user_audio(user, timezone.now())
        return Response({"state": "pending"}, status=status.HTTP_202_ACCEPTED)


class ConsentView(APIView):
    @idempotent
    def post(self, request):
        serializer = ConsentInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        version = serializer.validated_data["version"]
        current = settings.CONSENT_VERSION
        if version != current:
            raise invalid(
                "Версия согласия не совпадает с текущей",
                {"consent_version": current},
            )
        with transaction.atomic():
            user = _lock_active_user(request.user.pk)
            consent, _ = Consent.objects.get_or_create(
                user=user, version=version
            )
        return Response(
            {"version": consent.version, "accepted_at": consent.accepted_at},
            status=status.HTTP_201_CREATED,
        )
