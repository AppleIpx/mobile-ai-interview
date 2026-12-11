"""Служебные модели, не принадлежащие домену интервью."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.conf import settings
from django.db import models
from django.utils import timezone


class IdempotencyRecord(models.Model):
    """Результат идемпотентного запроса, сохранённый на 24 часа.

    Уникальность ``owner + method + path + key`` гарантирует один эффект на
    ключ. ``request_hash`` различает повтор с тем же и с другим телом.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="idempotency_records",
    )
    method = models.CharField(max_length=8)
    path = models.CharField(max_length=512)
    key = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    response_body = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "method", "path", "key"],
                name="uniq_idempotency_owner_method_path_key",
            )
        ]
        indexes = [
            models.Index(fields=["expires_at"], name="idx_idempotency_expires"),
        ]

    def is_expired(self, now: datetime | None = None) -> bool:
        return self.expires_at <= (now or timezone.now())
