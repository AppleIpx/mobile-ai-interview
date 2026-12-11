"""Модели интервью, элементов, ответов и заданий.

Снимок вопроса в ``InterviewItem.snapshot`` неизменяем: правка каталога не
меняет историю. ``generation`` служит fencing-токеном для будущих worker'ов;
``Job`` хранит стадию и claim, но обработчик появится в P4/P5.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.catalog.models import Level, Question, Specialization, Topic
from apps.common.db_clock import database_now


class Mode(models.TextChoices):
    TRAINING = "training", "Тренировка"
    INTERVIEW = "interview", "Собеседование"


class InterviewState(models.TextChoices):
    ACTIVE = "active", "Активно"
    COMPLETED = "completed", "Завершено"
    PARTIAL = "partial", "Частично"
    CANCELLED = "cancelled", "Отменено"


class ItemState(models.TextChoices):
    AWAITING_MAIN = "awaiting_main", "Ожидает основной ответ"
    MAIN_PROCESSING = "main_processing", "Обрабатывается основной ответ"
    DECISION_PENDING = "decision_pending", "Ожидает решения об уточнении"
    AWAITING_CLARIFICATION = "awaiting_clarification", "Ожидает уточнение"
    CLARIFICATION_PROCESSING = "clarification_processing", "Обрабатывается уточнение"
    EVALUATION_PENDING = "evaluation_pending", "Ожидает оценки"
    EVALUATED = "evaluated", "Оценено"
    SKIPPED = "skipped", "Пропущено"
    FAILED = "failed", "Ошибка"


PROCESSING_STATES = {
    ItemState.MAIN_PROCESSING,
    ItemState.DECISION_PENDING,
    ItemState.CLARIFICATION_PROCESSING,
    ItemState.EVALUATION_PENDING,
}


class AnswerKind(models.TextChoices):
    MAIN = "main", "Основной"
    CLARIFICATION = "clarification", "Уточнение"


class InputType(models.TextChoices):
    TEXT = "text", "Текст"
    AUDIO = "audio", "Аудио"


class AnswerState(models.TextChoices):
    TRANSCRIBING = "transcribing", "Распознаётся"
    TRANSCRIPT_READY = "transcript_ready", "Текст готов"
    SUBMITTED = "submitted", "Отправлен"
    FAILED = "failed", "Ошибка"
    CANCELLED = "cancelled", "Отменён"


class Interview(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="interviews",
    )
    specialization = models.ForeignKey(
        Specialization, on_delete=models.PROTECT, related_name="interviews"
    )
    level = models.CharField(max_length=10, choices=Level.choices)
    mode = models.CharField(max_length=16, choices=Mode.choices)
    state = models.CharField(
        max_length=16, choices=InterviewState.choices, default=InterviewState.ACTIVE
    )
    question_count = models.PositiveSmallIntegerField()
    clarifications_used = models.PositiveSmallIntegerField(default=0)
    generation = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner"],
                condition=models.Q(state="active"),
                name="uniq_active_interview_owner",
            ),
            models.CheckConstraint(
                condition=models.Q(clarifications_used__lte=3),
                name="interview_clarifications_lte_3",
            ),
        ]
        indexes = [
            models.Index(
                fields=["owner", "state", "created_at"],
                name="idx_interview_owner_state",
            )
        ]


class InterviewTopic(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    interview = models.ForeignKey(
        Interview, on_delete=models.CASCADE, related_name="topics"
    )
    topic = models.ForeignKey(
        Topic, on_delete=models.PROTECT, related_name="interview_topics"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["interview", "topic"], name="uniq_interview_topic"
            )
        ]


class InterviewItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    interview = models.ForeignKey(
        Interview, on_delete=models.CASCADE, related_name="items"
    )
    ordinal = models.PositiveSmallIntegerField()
    topic = models.ForeignKey(
        Topic, on_delete=models.PROTECT, related_name="interview_items"
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="interview_items",
    )
    snapshot = models.JSONField()
    state = models.CharField(
        max_length=32, choices=ItemState.choices, default=ItemState.AWAITING_MAIN
    )
    clarification = models.TextField(null=True, blank=True)
    clarification_declined_at = models.DateTimeField(null=True, blank=True)
    # Валидированное evidence решения об уточнении. Внутреннее поле: API его
    # не раскрывает, публично виден только сформированный clarification.
    decision = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["interview", "ordinal"], name="uniq_interview_item_ordinal"
            )
        ]
        indexes = [
            models.Index(
                fields=["interview", "state"], name="idx_item_interview_state"
            ),
        ]
        ordering = ["interview_id", "ordinal"]

    @property
    def question_text(self) -> str:
        return self.snapshot.get("text", "")

    @property
    def topic_id_value(self):
        return self.topic_id


class Answer(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    item = models.ForeignKey(
        InterviewItem, on_delete=models.CASCADE, related_name="answers"
    )
    kind = models.CharField(max_length=16, choices=AnswerKind.choices)
    input_type = models.CharField(max_length=8, choices=InputType.choices)
    state = models.CharField(
        max_length=20, choices=AnswerState.choices, default=AnswerState.TRANSCRIBING
    )
    transcript = models.TextField(null=True, blank=True)
    error = models.JSONField(null=True, blank=True)
    error_job = models.ForeignKey(
        "interviews.Job",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="error_for",
    )
    audio_path = models.CharField(max_length=512, null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["item", "kind"], name="uniq_answer_item_kind"
            )
        ]

    def cancel(self) -> None:
        self.state = AnswerState.CANCELLED
        self.save(update_fields=["state", "updated_at"])


class JobStage(models.TextChoices):
    TRANSCRIPTION = "transcription", "Транскрибация"
    DECISION = "decision", "Решение об уточнении"
    EVALUATION = "evaluation", "Оценивание"
    CLARIFICATION = "clarification", "Уточнение"


class JobState(models.TextChoices):
    PENDING = "pending", "Ожидает"
    PROCESSING = "processing", "Обрабатывается"
    COMPLETED = "completed", "Завершено"
    FAILED = "failed", "Ошибка"
    CANCELLED = "cancelled", "Отменено"


class Job(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    answer = models.ForeignKey(Answer, on_delete=models.CASCADE, related_name="jobs")
    stage = models.CharField(max_length=20, choices=JobStage.choices)
    attempt = models.PositiveIntegerField(default=1)
    state = models.CharField(
        max_length=16, choices=JobState.choices, default=JobState.PENDING
    )
    generation = models.PositiveIntegerField(default=0)
    physical_attempts = models.PositiveSmallIntegerField(default=0)
    oauth_attempts = models.PositiveSmallIntegerField(default=0)
    schema_retries = models.PositiveSmallIntegerField(default=0)
    # Number of recovery-driven re-publications for a still-pending job.
    # Durable so a stuck job cannot be re-published forever.
    republish_count = models.PositiveSmallIntegerField(default=0)
    claim_token = models.UUIDField(null=True, blank=True)
    claim_expires_at = models.DateTimeField(null=True, blank=True)
    # Processing deadline, fixed once at the first successful claim. Later
    # physical attempts and recovery reuse it instead of resetting the clock.
    deadline = models.DateTimeField(null=True, blank=True)
    # Queue deadline, fixed at creation from the originally scheduled start.
    # It governs only the wait for the first claim; re-publication never moves
    # it and never starts the processing deadline.
    queue_deadline = models.DateTimeField(null=True, blank=True)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=40, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    def save(self, *args, clock_at=None, **kwargs):
        fields = kwargs.get("update_fields")
        needs_clock = self._state.adding or fields is None or "updated_at" in fields
        current = (clock_at or database_now()) if needs_clock else None
        if self._state.adding and self.queue_deadline is None:
            self.queue_deadline = current + timedelta(
                seconds=settings.JOB_QUEUE_DEADLINE_SECONDS
            )
        if needs_clock:
            self.updated_at = current
        super().save(*args, **kwargs)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["answer", "stage", "attempt"],
                name="uniq_job_answer_stage_attempt",
            )
        ]
        indexes = [
            models.Index(fields=["state", "next_attempt_at"], name="idx_job_dispatch"),
            models.Index(fields=["claim_expires_at"], name="idx_job_lease"),
        ]


class JobOutbox(models.Model):
    """Durable publication record for one generation of a background job."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.ForeignKey(
        Job, on_delete=models.CASCADE, related_name="outbox_entries"
    )
    generation = models.PositiveIntegerField()
    available_at = models.DateTimeField(default=timezone.now)
    published_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [
            models.Index(
                fields=["published_at", "available_at"], name="idx_outbox_dispatch"
            )
        ]


class AudioCleanup(models.Model):
    """Durable file cleanup marker; basename is generated by the audio store."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    audio_name = models.CharField(max_length=38, unique=True)
    attempts = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)
    completed_at = models.DateTimeField(null=True, blank=True)
