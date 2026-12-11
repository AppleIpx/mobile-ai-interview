"""Пропуск, завершение и отмена незавершённых заданий."""

from __future__ import annotations

from collections import defaultdict

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from apps.accounts.models import DeviceSession, User
from apps.common.errors import (
    conflict,
)
from apps.evaluation.models import Evaluation
from apps.interviews.audio.cleanup import request_cleanup
from apps.interviews.audio.errors import AUDIO_UNAVAILABLE, safe_error
from apps.interviews.models import (
    PROCESSING_STATES,
    Answer,
    AnswerKind,
    AnswerState,
    Interview,
    InterviewItem,
    InterviewState,
    ItemState,
    Job,
    JobStage,
    JobState,
)

from .access import current_item, ensure_consent, ensure_current
from .jobs import create_job
from .locking import lock_interview, lock_item

DRAFT_ANSWER_STATES = (AnswerState.TRANSCRIBING, AnswerState.TRANSCRIPT_READY)


ACTIVE_JOB_STATES = (JobState.PENDING, JobState.PROCESSING)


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
