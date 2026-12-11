"""Создание, отправка и повторная обработка ответа."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

from django.conf import settings
from django.db import transaction
from rest_framework import status

from apps.accounts.models import User
from apps.common.errors import (
    STATE_CONFLICT,
    APIError,
    conflict,
)
from apps.interviews.audio import storage
from apps.interviews.audio.cleanup import request_cleanup
from apps.interviews.audio.errors import AUDIO_UNAVAILABLE
from apps.interviews.models import (
    Answer,
    AnswerKind,
    AnswerState,
    InputType,
    Interview,
    InterviewItem,
    ItemState,
    Job,
    JobStage,
    JobState,
    Mode,
)

from .access import ensure_consent, ensure_current
from .jobs import create_job
from .locking import lock_answer, lock_item

RETRYABLE_STAGES = frozenset(
    {JobStage.TRANSCRIPTION, JobStage.DECISION, JobStage.EVALUATION}
)


def _answer_slot(user, item_id, kind):
    interview, item = lock_item(user.pk, item_id)
    ensure_current(interview, item)
    expected = (
        ItemState.AWAITING_MAIN
        if kind == AnswerKind.MAIN
        else ItemState.AWAITING_CLARIFICATION
    )
    if item.state != expected:
        raise conflict("Этот ответ сейчас не принимается")

    answer = Answer.objects.select_for_update().filter(item=item, kind=kind).first()
    if answer is not None:
        if answer.state == AnswerState.FAILED:
            raise conflict("Повторите неудачный ответ через retry")
        if answer.state != AnswerState.CANCELLED:
            raise conflict("Ответ этого типа уже существует")
    return interview, item, answer


@transaction.atomic
def create_text_answer(user, item_id, kind, text) -> Answer:
    _, item, answer = _answer_slot(user, item_id, kind)
    if answer is None:
        return Answer.objects.create(
            item=item,
            kind=kind,
            input_type=InputType.TEXT,
            state=AnswerState.TRANSCRIPT_READY,
            transcript=text,
        )

    answer.input_type = InputType.TEXT
    answer.state = AnswerState.TRANSCRIPT_READY
    answer.transcript = text
    answer.error = None
    answer.error_job = None
    answer.save(
        update_fields=[
            "input_type",
            "state",
            "transcript",
            "error",
            "error_job",
            "updated_at",
        ]
    )
    return answer


def create_audio_answer(
    user, item_id, kind, audio_name
) -> tuple[Answer, InterviewItem, Interview]:
    """Заменяет отменённый ответ или создаёт новый и запускает транскрипцию."""
    with transaction.atomic():
        interview, item, existing = _answer_slot(user, item_id, kind)
        old_audio = None
        if existing is not None:
            old_audio = existing.audio_path
            existing.input_type = InputType.AUDIO
            existing.state = AnswerState.TRANSCRIBING
            existing.transcript = None
            existing.audio_path = audio_name
            existing.error = None
            existing.error_job = None
            existing.save(
                update_fields=[
                    "input_type",
                    "state",
                    "transcript",
                    "audio_path",
                    "error",
                    "error_job",
                    "updated_at",
                ]
            )
            answer = existing
        else:
            answer = Answer.objects.create(
                item=item,
                kind=kind,
                input_type=InputType.AUDIO,
                state=AnswerState.TRANSCRIBING,
                audio_path=audio_name,
            )
        if old_audio and old_audio != audio_name:
            request_cleanup(old_audio)
        create_job(answer, JobStage.TRANSCRIPTION, interview)
        item.state = (
            ItemState.MAIN_PROCESSING
            if kind == AnswerKind.MAIN
            else ItemState.CLARIFICATION_PROCESSING
        )
        item.save(update_fields=["state", "updated_at"])
        return answer, item, interview


def submit_answer(user, answer_id) -> tuple[Answer, InterviewItem, Interview]:
    with transaction.atomic():
        interview, item, answer = lock_answer(user.pk, answer_id)
        ensure_current(interview, item)
        if answer.state != AnswerState.TRANSCRIPT_READY:
            raise conflict("Ответ уже отправлен или недоступен", STATE_CONFLICT)
        expected = (
            ItemState.AWAITING_MAIN
            if answer.kind == AnswerKind.MAIN
            else ItemState.AWAITING_CLARIFICATION
        )
        if item.state != expected:
            raise conflict("Состояние вопроса не допускает этот ответ")
        ensure_consent(user)

        answer.state = AnswerState.SUBMITTED
        answer.save(update_fields=["state", "updated_at"])

        if answer.kind == AnswerKind.MAIN and interview.mode == Mode.INTERVIEW:
            item.state = ItemState.DECISION_PENDING
            create_job(answer, JobStage.DECISION, interview)
        else:
            item.state = ItemState.EVALUATION_PENDING
            create_job(answer, JobStage.EVALUATION, interview)
        item.save(update_fields=["state", "updated_at"])
        return answer, item, interview


def retry_answer(user, answer_id) -> tuple[Answer, InterviewItem, Interview]:
    with transaction.atomic():
        interview, item, answer = lock_answer(user.pk, answer_id)
        ensure_current(interview, item)
        if item.state != ItemState.FAILED:
            raise conflict("Повтор доступен только для вопроса с ошибкой")
        if answer.state != AnswerState.FAILED:
            raise conflict("Повтор доступен только для ответа с ошибкой")
        if answer.error_job_id is None:
            raise conflict("Текущая ошибочная стадия не указана")
        failed_job = (
            Job.objects.select_for_update()
            .filter(pk=answer.error_job_id, answer=answer, state=JobState.FAILED)
            .first()
        )
        if failed_job is None:
            raise conflict("Текущая ошибочная стадия не найдена")
        if failed_job.stage not in RETRYABLE_STAGES:
            # Исторические стадии (например, clarification) не перезапускаем:
            # иначе они были бы ошибочно восстановлены как evaluation.
            raise conflict("Историческая стадия не поддерживает повтор", STATE_CONFLICT)
        if failed_job.generation != interview.generation:
            raise conflict("Ошибка относится к устаревшей генерации")
        if failed_job.attempt >= 3:
            raise conflict("Исчерпан лимит повторов стадии")
        # Согласие нужно только для постановки LLM-задач; локальная STT
        # транскрипция его не требует.
        if failed_job.stage in {JobStage.DECISION, JobStage.EVALUATION}:
            ensure_consent(user)
        if failed_job.stage == JobStage.TRANSCRIPTION:
            root = Path(settings.PRIVATE_MEDIA_ROOT)
            if not answer.audio_path or not storage.audio_exists(
                root, answer.audio_path
            ):
                raise APIError(
                    status.HTTP_409_CONFLICT,
                    AUDIO_UNAVAILABLE,
                    "Аудио удалено; повторное распознавание недоступно",
                )

        create_job(answer, failed_job.stage, interview)
        if failed_job.stage == JobStage.TRANSCRIPTION:
            answer.state = AnswerState.TRANSCRIBING
            item.state = (
                ItemState.MAIN_PROCESSING
                if answer.kind == AnswerKind.MAIN
                else ItemState.CLARIFICATION_PROCESSING
            )
        elif failed_job.stage == JobStage.DECISION:
            answer.state = AnswerState.SUBMITTED
            item.state = ItemState.DECISION_PENDING
        else:  # JobStage.EVALUATION; остальные стадии отклонены выше.
            answer.state = AnswerState.SUBMITTED
            item.state = ItemState.EVALUATION_PENDING
        answer.error = None
        answer.error_job = None
        answer.save(update_fields=["state", "error", "error_job", "updated_at"])
        item.save(update_fields=["state", "updated_at"])
        return answer, item, interview


@transaction.atomic
def update_answer_transcript(user: User, answer_id: UUID, *, text: str) -> Answer:
    interview, item, answer = lock_answer(user.pk, answer_id)
    ensure_current(interview, item)
    if answer.state != AnswerState.TRANSCRIPT_READY:
        raise conflict("Редактировать можно только готовый черновик")
    answer.transcript = text
    answer.save(update_fields=["transcript", "updated_at"])
    return answer
