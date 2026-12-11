"""Подготовка контекста и текстов ответов."""

from __future__ import annotations

from apps.evaluation.llm.errors import (
    LLMInputError,
)
from apps.interviews import worker
from apps.interviews.models import (
    AnswerKind,
    AnswerState,
    Interview,
    InterviewItem,
    Job,
)


class _StageContext:
    def __init__(self, job: Job, answer, item: InterviewItem, interview: Interview):
        self.job = job
        self.answer = answer
        self.item = item
        self.interview = interview


def _load_context(claim: worker.Claim, stage: str) -> _StageContext | None:
    job = (
        Job.objects.select_related("answer__item__interview__owner")
        .filter(pk=claim.job_id)
        .first()
    )
    if job is None or job.stage != stage:
        return None
    return _StageContext(job, job.answer, job.answer.item, job.answer.item.interview)


def _answer_text(answer) -> str | None:
    if answer is None:
        return None
    text = answer.transcript or ""
    return text if text.strip() else None


def _collect_answers(item: InterviewItem) -> dict:
    from apps.interviews.models import Answer

    return {answer.kind: answer for answer in Answer.objects.filter(item=item)}


def _evaluation_inputs(item: InterviewItem) -> tuple[str, str | None]:
    answers = _collect_answers(item)
    main = answers.get(AnswerKind.MAIN)
    clarification = answers.get(AnswerKind.CLARIFICATION)
    main_text = _answer_text(main)
    if main_text is None:
        raise LLMInputError("Основной ответ отсутствует")
    clarification_text = None
    if (
        clarification is not None
        and clarification.state == AnswerState.SUBMITTED
        and clarification.transcript
    ):
        clarification_text = clarification.transcript
    return main_text, clarification_text


def _decision_inputs(item: InterviewItem) -> tuple[str, str | None]:
    answers = _collect_answers(item)
    main = answers.get(AnswerKind.MAIN)
    main_text = _answer_text(main)
    if main_text is None:
        raise LLMInputError("Основной ответ отсутствует")
    clarification = answers.get(AnswerKind.CLARIFICATION)
    clarification_text = None
    if clarification is not None and clarification.state == AnswerState.SUBMITTED:
        clarification_text = clarification.transcript or None
    return main_text, clarification_text
