"""Проверка полей, разрешённых входным контрактом."""

from __future__ import annotations

from collections.abc import Mapping

from rest_framework import serializers


class StrictSerializer(serializers.Serializer):
    """Отклоняет поля, не описанные контрактом."""

    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            unknown = set(data.keys()) - set(self.fields)
            if unknown:
                raise serializers.ValidationError(
                    {field: ["Неизвестное поле"] for field in sorted(unknown)}
                )
        return super().to_internal_value(data)
