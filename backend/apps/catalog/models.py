"""Каталог: специальности, технологии, темы и версии вопросов.

Наполнение каталога — P3; P2 только хранит структуру и отдаёт её API.
"""

from __future__ import annotations

import uuid

from django.db import models
from django.utils import timezone


class Level(models.TextChoices):
    JUNIOR = "junior", "Junior"
    MIDDLE = "middle", "Middle"
    SENIOR = "senior", "Senior"


class Specialization(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=120)

    class Meta:
        ordering = ["slug"]

    def __str__(self) -> str:  # pragma: no cover
        return self.slug


class Technology(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=120)

    class Meta:
        ordering = ["slug"]

    def __str__(self) -> str:  # pragma: no cover
        return self.slug


class Topic(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    technology = models.ForeignKey(
        Technology, on_delete=models.CASCADE, related_name="topics"
    )
    slug = models.SlugField(max_length=80)
    name = models.CharField(max_length=160)

    class Meta:
        ordering = ["technology__slug", "slug"]
        constraints = [
            models.UniqueConstraint(
                fields=["technology", "slug"], name="uniq_topic_technology_slug"
            )
        ]

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.technology.slug}/{self.slug}"


class SpecializationTopic(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    specialization = models.ForeignKey(
        Specialization,
        on_delete=models.CASCADE,
        related_name="specialization_topics",
    )
    topic = models.ForeignKey(
        Topic, on_delete=models.CASCADE, related_name="specialization_topics"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["specialization", "topic"],
                name="uniq_specialization_topic",
            )
        ]


class Question(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    specialization = models.ForeignKey(
        Specialization, on_delete=models.CASCADE, related_name="questions"
    )
    topic = models.ForeignKey(Topic, on_delete=models.CASCADE, related_name="questions")
    level = models.CharField(max_length=10, choices=Level.choices)
    active_revision = models.ForeignKey(
        "catalog.QuestionRevision",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="active_for",
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [
            models.Index(
                fields=["specialization", "level", "topic"],
                name="idx_question_selection",
            )
        ]

    def activate_revision(self, revision: "QuestionRevision") -> None:
        """Активирует только ревизию этого вопроса.

        Дополнительно к составному FK в PostgreSQL проверка останавливает
        ошибочную активацию до записи и даёт понятную ошибку импорту.
        """
        if revision.question_id != self.pk:
            raise ValueError("Ревизия принадлежит другому вопросу")
        self.active_revision = revision
        self.save(update_fields=["active_revision"])


class QuestionRevision(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    question = models.ForeignKey(
        Question, on_delete=models.CASCADE, related_name="revisions"
    )
    revision = models.PositiveIntegerField()
    text = models.TextField()
    reference_answer = models.TextField()
    accepted_alternatives = models.JSONField(default=list, blank=True)
    rubric = models.JSONField(default=dict)
    # Verified catalog sources: [{"title", "url", "accessed"}].
    sources = models.JSONField(default=list, blank=True)
    max_score = models.PositiveSmallIntegerField(default=100)
    verified = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["question", "revision"],
                name="uniq_question_revision_number",
            ),
            # Цель составного FK из Question(id, active_revision_id).
            models.UniqueConstraint(
                fields=["question", "id"],
                name="uniq_revision_question_id",
            ),
        ]
        ordering = ["question_id", "revision"]
