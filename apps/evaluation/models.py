"""Сохранённая оценка элемента интервью."""

from __future__ import annotations

import uuid

from django.db import models
from django.utils import timezone


class Evaluation(models.Model):
    STATUS_CHOICES = [
        ("pending", "Ожидает"),
        ("completed", "Готова"),
        ("failed", "Ошибка"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    item = models.OneToOneField(
        "interviews.InterviewItem",
        on_delete=models.CASCADE,
        related_name="evaluation",
    )
    rubric_version = models.CharField(max_length=40, default="v1")
    raw = models.JSONField(default=dict)
    score = models.PositiveSmallIntegerField(default=0)
    status = models.CharField(
        max_length=16, choices=STATUS_CHOICES, default="completed"
    )
    model = models.CharField(max_length=100, blank=True, default="")
    prompt_version = models.CharField(max_length=40, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(score__gte=0, score__lte=100),
                name="evaluation_score_0_100",
            )
        ]
