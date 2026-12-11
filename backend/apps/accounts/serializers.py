"""Входные схемы и сериализация аккаунтов."""

from __future__ import annotations

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.accounts.models import User
from apps.common.errors import INVALID_INPUT, APIError
from apps.common.serializers import StrictSerializer


def user_payload(user: User) -> dict:
    return {
        "id": str(user.pk),
        "email": user.email,
        "name": user.name,
        "theme": user.theme,
    }


class RegisterSerializer(StrictSerializer):
    email = serializers.EmailField()
    password = serializers.CharField(min_length=8, max_length=128)
    name = serializers.CharField(min_length=1, max_length=100)

    def validate_email(self, value: str) -> str:
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("Email уже зарегистрирован")
        return value

    def validate(self, attrs):
        candidate = User(email=attrs["email"], name=attrs["name"])
        try:
            validate_password(attrs["password"], candidate)
        except DjangoValidationError as exc:
            raise APIError(
                400,
                INVALID_INPUT,
                "Пароль не соответствует политике",
                {"fields": {"password": exc.messages}},
            )
        return attrs


class LoginSerializer(StrictSerializer):
    email = serializers.EmailField()
    password = serializers.CharField(min_length=1, max_length=128)


class RefreshSerializer(StrictSerializer):
    refresh = serializers.CharField(min_length=1)


class ProfileUpdateSerializer(StrictSerializer):
    name = serializers.CharField(min_length=1, max_length=100, required=False)
    theme = serializers.ChoiceField(
        choices=["light", "dark", "system"], required=False
    )

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError(
                {"non_field_errors": ["Нужно хотя бы одно поле"]}
            )
        return attrs


class ConsentInputSerializer(StrictSerializer):
    version = serializers.CharField(min_length=1, max_length=40)
