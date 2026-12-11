"""Доменные переходы интервью под транзакционными блокировками.

Порядок блокировок единый: User → DeviceSession (если нужна) → Interview →
Item → Answer → Job. Это исключает взаимные блокировки с удалением аккаунта и
конкурентными переходами. Внешние вызовы здесь не выполняются.
"""

from __future__ import annotations

import random
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from rest_framework import status

from apps.accounts.models import Consent, DeviceSession, User
from apps.catalog.models import Question, Specialization, SpecializationTopic
from apps.catalog.selection import selectable_questions
from apps.common.db_clock import database_now
from apps.common.errors import (
    ACTIVE_INTERVIEW,
    CONSENT_REQUIRED,
    STATE_CONFLICT,
    UNAUTHENTICATED,
    APIError,
    conflict,
    invalid,
    not_found,
)
from apps.evaluation.models import Evaluation
from apps.interviews.audio import storage
from apps.interviews.audio.cleanup import request_cleanup
from apps.interviews.audio.errors import AUDIO_UNAVAILABLE, safe_error
from apps.interviews.models import (
    PROCESSING_STATES,
    Answer,
    AnswerKind,
    AnswerState,
    InputType,
    Interview,
    InterviewItem,
    InterviewState,
    InterviewTopic,
    ItemState,
    Job,
    JobStage,
    JobState,
    Mode,
)
from apps.interviews.outbox import enqueue


def lock_user(user_id) -> User:
    """Блокирует пользователя и проверяет, что удаление ещё не началось."""
    user = User.objects.select_for_update().filter(pk=user_id).first()
    if user is None or not user.is_active:
        raise APIError(
            status.HTTP_401_UNAUTHORIZED,
            UNAUTHENTICATED,
            "Учётная запись недоступна",
        )
    return user


DRAFT_ANSWER_STATES = (AnswerState.TRANSCRIBING, AnswerState.TRANSCRIPT_READY)
ACTIVE_JOB_STATES = (JobState.PENDING, JobState.PROCESSING)
RETRYABLE_STAGES = frozenset(
    {JobStage.TRANSCRIPTION, JobStage.DECISION, JobStage.EVALUATION}
)


def _lock_and_cancel_pending_work(item_ids) -> None:
    """Блокирует Answer до Job и отменяет черновики и активные задачи.

    Interview и Item уже заблокированы вызывающим кодом, поэтому набор
    активных Job стабилен: новые задачи создаются только через submit/skip
    под теми же блокировками. Answer, связанные с активными Job, нужно
    заблокировать независимо от их состояния: иначе Job-запрос мог бы
    неявно заблокировать эти строки через JOIN в обратном порядке.

    Порядок внутри функции: Answer (по PK) → Job (по PK, только строки Job).
    """
    draft_ids = set(
        Answer.objects.filter(
            item_id__in=item_ids, state__in=DRAFT_ANSWER_STATES
        ).values_list("pk", flat=True)
    )
    job_answer_ids = set(
        Job.objects.filter(
            answer__item_id__in=item_ids, state__in=ACTIVE_JOB_STATES
        ).values_list("answer_id", flat=True)
    )
    answer_ids = sorted(draft_ids | job_answer_ids)
    locked_answers = list(
        Answer.objects.select_for_update().filter(pk__in=answer_ids).order_by("pk")
    )
    cancelled_ids = [
        answer.pk for answer in locked_answers if answer.state in DRAFT_ANSWER_STATES
    ]
    if cancelled_ids:
        Answer.objects.filter(pk__in=cancelled_ids).update(state=AnswerState.CANCELLED)

    # of=("self",) не даёт JOIN-фильтру заблокировать строки Answer.
    job_ids = list(
        Job.objects.select_for_update(of=("self",))
        .filter(answer_id__in=answer_ids, state__in=ACTIVE_JOB_STATES)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    if job_ids:
        Job.objects.filter(pk__in=job_ids).update(state=JobState.CANCELLED)


def cancel_pending_work_for_user(user: User, now) -> None:
    """Отменяет сессии/задачи пользователя в порядке блокировок.

    User уже должен быть заблокирован вызывающим кодом. Далее строго
    DeviceSession → Interview → Item → Answer → Job; множественные
    блокировки берутся в порядке PK.
    """
    session_ids = list(
        DeviceSession.objects.select_for_update()
        .filter(user=user, revoked_at__isnull=True)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    if session_ids:
        DeviceSession.objects.filter(pk__in=session_ids).update(revoked_at=now)

    interview_ids = list(
        Interview.objects.select_for_update()
        .filter(owner=user)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    if not interview_ids:
        return
    Interview.objects.filter(pk__in=interview_ids).update(
        generation=F("generation") + 1
    )
    item_ids = list(
        InterviewItem.objects.select_for_update()
        .filter(interview_id__in=interview_ids)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    if not item_ids:
        return
    _lock_and_cancel_pending_work(item_ids)


def _snapshot_sources(revision) -> list[dict[str, str]]:
    """Verified catalog sources copied into the immutable interview snapshot."""
    if not revision.verified:
        return []
    return [
        {
            "title": str(source.get("title") or ""),
            "url": str(source.get("url") or ""),
            "accessed": str(source.get("accessed") or ""),
        }
        for source in (revision.sources or [])
        if isinstance(source, dict)
    ]


def build_snapshot(question: Question, specialization: Specialization) -> dict:
    revision = question.active_revision
    if revision is None or revision.question_id != question.pk:
        raise ValueError("Активная ревизия не принадлежит вопросу")
    return {
        "question_id": str(question.pk),
        "revision_id": str(revision.pk),
        "revision": revision.revision,
        "text": revision.text,
        "reference_answer": revision.reference_answer,
        "accepted_alternatives": revision.accepted_alternatives,
        "rubric": revision.rubric,
        "sources": _snapshot_sources(revision),
        "max_score": revision.max_score,
        "topic_id": str(question.topic_id),
        "technology_id": str(question.topic.technology_id),
        "specialization_id": str(specialization.pk),
        "level": question.level,
    }


def select_questions(questions: list[Question], question_count: int) -> list[Question]:
    """Равномерно распределяет выбор между темами, случайно внутри темы."""
    by_topic: dict[str, list[Question]] = defaultdict(list)
    for question in questions:
        by_topic[str(question.topic_id)].append(question)

    topic_order = sorted(
        by_topic,
        key=lambda topic_id: (
            by_topic[topic_id][0].topic.technology.slug,
            by_topic[topic_id][0].topic.slug,
        ),
    )
    rng = random.SystemRandom()
    for topic_id in topic_order:
        rng.shuffle(by_topic[topic_id])

    selected: list[Question] = []
    while len(selected) < question_count:
        progressed = False
        for topic_id in topic_order:
            if len(selected) >= question_count:
                break
            if by_topic[topic_id]:
                selected.append(by_topic[topic_id].pop())
                progressed = True
        if not progressed:
            break
    return selected


def create_interview(user, data: dict) -> Interview:
    topic_ids = [str(value) for value in data["topic_ids"]]
    with transaction.atomic():
        lock_user(user.pk)
        if Interview.objects.filter(owner=user, state=InterviewState.ACTIVE).exists():
            raise conflict(
                "У пользователя уже есть активное интервью", ACTIVE_INTERVIEW
            )

        specialization = Specialization.objects.filter(
            pk=data["specialization_id"]
        ).first()
        if specialization is None:
            raise invalid(
                "Специализация не найдена",
                {"fields": {"specialization_id": ["Не найдена"]}},
            )

        links = set(
            SpecializationTopic.objects.filter(
                specialization=specialization,
                topic_id__in=topic_ids,
            ).values_list("topic_id", flat=True)
        )
        if {str(value) for value in links} != set(topic_ids):
            raise invalid(
                "Темы не принадлежат выбранной специальности",
                {"fields": {"topic_ids": ["Недопустимая тема"]}},
            )
        if data["mode"] == Mode.TRAINING and len(topic_ids) != 1:
            raise invalid(
                "Тренировка выбирает ровно одну тему",
                {"fields": {"topic_ids": ["Нужна одна тема"]}},
            )

        questions = list(
            selectable_questions(
                level=data["level"],
                specialization_id=specialization.pk,
                topic_ids=topic_ids,
            )
            .select_related("active_revision", "topic", "topic__technology")
            .order_by("topic__technology__slug", "topic__slug", "id")
        )
        if len(questions) < data["question_count"]:
            raise conflict("Недостаточно проверенных вопросов для выбранных параметров")

        selected = select_questions(questions, data["question_count"])

        interview = Interview.objects.create(
            owner=user,
            specialization=specialization,
            level=data["level"],
            mode=data["mode"],
            question_count=data["question_count"],
        )
        InterviewTopic.objects.bulk_create(
            [
                InterviewTopic(interview=interview, topic_id=topic_id)
                for topic_id in topic_ids
            ]
        )
        InterviewItem.objects.bulk_create(
            [
                InterviewItem(
                    interview=interview,
                    ordinal=index,
                    topic_id=question.topic_id,
                    question=question,
                    snapshot=build_snapshot(question, specialization),
                )
                for index, question in enumerate(selected, start=1)
            ]
        )
        return interview


def lock_interview(user_id, interview_id) -> Interview:
    lock_user(user_id)
    interview = (
        Interview.objects.select_for_update()
        .filter(pk=interview_id, owner_id=user_id)
        .first()
    )
    if interview is None:
        raise not_found("Интервью не найдено")
    return interview


def lock_item(user_id, item_id) -> tuple[Interview, InterviewItem]:
    lock_user(user_id)
    base = (
        InterviewItem.objects.filter(pk=item_id, interview__owner_id=user_id)
        .values("interview_id")
        .first()
    )
    if base is None:
        raise not_found("Вопрос не найден")
    interview = (
        Interview.objects.select_for_update()
        .filter(pk=base["interview_id"], owner_id=user_id)
        .first()
    )
    if interview is None:
        raise not_found("Вопрос не найден")
    item = (
        InterviewItem.objects.select_for_update()
        .filter(pk=item_id, interview=interview)
        .first()
    )
    if item is None:
        raise not_found("Вопрос не найден")
    return interview, item


def lock_answer(user_id, answer_id) -> tuple[Interview, InterviewItem, Answer]:
    lock_user(user_id)
    base = (
        Answer.objects.filter(pk=answer_id, item__interview__owner_id=user_id)
        .values("item_id")
        .first()
    )
    if base is None:
        raise not_found("Ответ не найден")
    item_base = (
        InterviewItem.objects.filter(pk=base["item_id"]).values("interview_id").first()
    )
    if item_base is None:
        raise not_found("Ответ не найден")
    interview = (
        Interview.objects.select_for_update()
        .filter(pk=item_base["interview_id"], owner_id=user_id)
        .first()
    )
    if interview is None:
        raise not_found("Ответ не найден")
    item = (
        InterviewItem.objects.select_for_update()
        .filter(pk=base["item_id"], interview=interview)
        .first()
    )
    if item is None:
        raise not_found("Ответ не найден")
    answer = Answer.objects.select_for_update().filter(pk=answer_id, item=item).first()
    if answer is None:
        raise not_found("Ответ не найден")
    return interview, item, answer


def current_item(interview: Interview) -> InterviewItem | None:
    return (
        interview.items.exclude(state__in=[ItemState.EVALUATED, ItemState.SKIPPED])
        .order_by("ordinal")
        .first()
    )


def ensure_current(interview: Interview, item: InterviewItem) -> None:
    if interview.state != InterviewState.ACTIVE:
        raise conflict("Интервью уже закрыто")
    current = current_item(interview)
    if current is None or current.pk != item.pk:
        raise conflict("Действие доступно только для текущего вопроса")


def ensure_consent(user) -> None:
    if not Consent.objects.filter(user=user, version=settings.CONSENT_VERSION).exists():
        raise APIError(
            status.HTTP_403_FORBIDDEN,
            CONSENT_REQUIRED,
            "Требуется актуальное согласие",
            {"consent_version": settings.CONSENT_VERSION},
        )


def _next_attempt(answer: Answer, stage: str) -> int:
    last = answer.jobs.filter(stage=stage).order_by("-attempt").first()
    return 1 if last is None else last.attempt + 1


def create_job(answer: Answer, stage: str, interview: Interview) -> Job:
    # The queue deadline is measured from the originally scheduled start, the
    # same instant the outbox entry becomes available. It is never extended by
    # later re-publication; the processing deadline starts only at the claim.
    scheduled_at = database_now()
    job = Job(
        answer=answer,
        stage=stage,
        attempt=_next_attempt(answer, stage),
        generation=interview.generation,
        queue_deadline=(
            scheduled_at + timedelta(seconds=settings.JOB_QUEUE_DEADLINE_SECONDS)
        ),
    )
    job.save(force_insert=True, clock_at=scheduled_at)
    # Same transaction as the job: no publication before commit.
    enqueue(job, available_at=scheduled_at)
    return job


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


def skip_item(user, item_id) -> Interview:
    with transaction.atomic():
        interview, item = lock_item(user.pk, item_id)
        ensure_current(interview, item)
        if item.state in PROCESSING_STATES:
            raise conflict("Нельзя пропустить вопрос во время обработки")

        if item.state == ItemState.AWAITING_MAIN:
            drafts = Answer.objects.select_for_update().filter(
                item=item,
                kind=AnswerKind.MAIN,
                state__in=[AnswerState.TRANSCRIBING, AnswerState.TRANSCRIPT_READY],
            )
            for draft in drafts:
                draft.cancel()
            item.state = ItemState.SKIPPED
        elif item.state == ItemState.AWAITING_CLARIFICATION:
            drafts = Answer.objects.select_for_update().filter(
                item=item,
                kind=AnswerKind.CLARIFICATION,
                state__in=[AnswerState.TRANSCRIBING, AnswerState.TRANSCRIPT_READY],
            )
            for draft in drafts:
                draft.cancel()
            main_answer = (
                Answer.objects.select_for_update()
                .filter(
                    item=item,
                    kind=AnswerKind.MAIN,
                    state=AnswerState.SUBMITTED,
                )
                .first()
            )
            if main_answer is None:
                raise conflict("Нет основного ответа для оценки")
            ensure_consent(user)
            item.clarification_declined_at = timezone.now()
            item.state = ItemState.EVALUATION_PENDING
            create_job(main_answer, JobStage.EVALUATION, interview)
        else:
            raise conflict("Пропуск недоступен в текущем состоянии")

        item.save(update_fields=["state", "clarification_declined_at", "updated_at"])
        maybe_finalize(interview)
        return interview


def maybe_finalize(interview: Interview) -> None:
    items = list(interview.items.all())
    if items and all(
        item.state in {ItemState.EVALUATED, ItemState.SKIPPED} for item in items
    ):
        has_evaluation = Evaluation.objects.filter(
            item__interview=interview, status="completed"
        ).exists()
        interview.state = (
            InterviewState.COMPLETED if has_evaluation else InterviewState.CANCELLED
        )
        interview.completed_at = timezone.now()
        interview.save(update_fields=["state", "completed_at"])


def finish_interview(user, interview_id) -> Interview:
    with transaction.atomic():
        interview = lock_interview(user.pk, interview_id)
        if interview.state != InterviewState.ACTIVE:
            return interview

        pending = current_item(interview)
        if pending is not None and pending.state in PROCESSING_STATES:
            raise conflict("Дождитесь завершения обработки или используйте retry")

        item_ids = list(
            interview.items.select_for_update()
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        _lock_and_cancel_pending_work(item_ids)

        interview.generation += 1
        items = list(interview.items.all())
        has_evaluation = Evaluation.objects.filter(
            item__interview=interview, status="completed"
        ).exists()
        all_done = bool(items) and all(
            item.state in {ItemState.EVALUATED, ItemState.SKIPPED} for item in items
        )
        if has_evaluation and all_done:
            interview.state = InterviewState.COMPLETED
        elif has_evaluation:
            interview.state = InterviewState.PARTIAL
        else:
            interview.state = InterviewState.CANCELLED
        interview.completed_at = timezone.now()
        interview.save(update_fields=["generation", "state", "completed_at"])
        return interview


def delete_user_audio(user, now) -> None:
    """Revoke transcription work and schedule deletion of the user's audio.

    The caller must already hold the ``User`` row lock. Lock order inside stays
    Interview → Item → Answer → Job. Ready transcripts and evaluations are kept;
    unfinished transcriptions become ``failed`` with a safe ``AUDIO_UNAVAILABLE``.
    """
    interviews = list(
        Interview.objects.select_for_update().filter(owner=user).order_by("pk")
    )
    interview_ids = [interview.pk for interview in interviews]
    if not interview_ids:
        return
    items = list(
        InterviewItem.objects.select_for_update()
        .filter(interview_id__in=interview_ids)
        .order_by("pk")
    )
    item_by_id = {item.pk: item for item in items}
    if not item_by_id:
        return

    answer_ids = list(
        Answer.objects.filter(item_id__in=item_by_id)
        .filter(Q(audio_path__isnull=False) | Q(state=AnswerState.TRANSCRIBING))
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    if not answer_ids:
        return
    answers = list(
        Answer.objects.select_for_update().filter(pk__in=answer_ids).order_by("pk")
    )
    answer_interview = {
        answer.pk: item_by_id[answer.item_id].interview_id for answer in answers
    }

    job_ids = list(
        Job.objects.select_for_update(of=("self",))
        .filter(
            answer_id__in=answer_ids,
            stage=JobStage.TRANSCRIPTION,
            state__in=ACTIVE_JOB_STATES,
        )
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    jobs = list(Job.objects.filter(pk__in=job_ids)) if job_ids else []

    affected = {
        answer_interview[answer.pk]
        for answer in answers
        if answer.state == AnswerState.TRANSCRIBING
    }
    affected |= {
        answer_interview[job.answer_id]
        for job in jobs
        if job.answer_id in answer_interview
    }
    generation_by_interview = {}
    for interview in interviews:
        if interview.pk in affected:
            interview.generation += 1
            interview.save(update_fields=["generation"])
        generation_by_interview[interview.pk] = interview.generation

    jobs_by_answer: dict = defaultdict(list)
    for job in jobs:
        jobs_by_answer[job.answer_id].append(job)

    for answer in answers:
        request_cleanup(answer.audio_path)
        active = jobs_by_answer.get(answer.pk, [])
        chosen = (
            max(active, key=lambda job: (job.attempt, str(job.pk))) if active else None
        )
        # Fail every still-active transcription job, even if the answer state
        # already differs, so a stale generation cannot be reclaimed forever.
        for job in active:
            job.state = JobState.FAILED
            job.error_code = AUDIO_UNAVAILABLE
            job.claim_token = None
            job.claim_expires_at = None
            job.next_attempt_at = None
            job.generation = generation_by_interview[answer_interview[answer.pk]]
            job.save(
                update_fields=[
                    "state",
                    "error_code",
                    "claim_token",
                    "claim_expires_at",
                    "next_attempt_at",
                    "generation",
                    "updated_at",
                ]
            )
        if answer.state != AnswerState.TRANSCRIBING:
            continue
        answer.state = AnswerState.FAILED
        answer.error = safe_error(
            AUDIO_UNAVAILABLE, "Аудио удалено до завершения распознавания"
        )
        answer.error_job = chosen
        answer.save(update_fields=["state", "error", "error_job", "updated_at"])
        item = item_by_id[answer.item_id]
        if item.state in (
            ItemState.MAIN_PROCESSING,
            ItemState.CLARIFICATION_PROCESSING,
        ):
            item.state = ItemState.FAILED
            item.save(update_fields=["state", "updated_at"])
