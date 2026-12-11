"""Входные схемы и точная сериализация ответов API интервью."""

from __future__ import annotations

from rest_framework import serializers

from apps.catalog.models import Level
from apps.common.errors import invalid
from apps.common.serializers import StrictSerializer
from apps.evaluation.models import Evaluation
from apps.interviews.models import (
    Answer,
    AnswerKind,
    Interview,
    InterviewItem,
    InterviewState,
    ItemState,
    Mode,
)


class InterviewCreateSerializer(StrictSerializer):
    mode = serializers.ChoiceField(choices=Mode.choices)
    specialization_id = serializers.UUIDField()
    level = serializers.ChoiceField(choices=Level.choices)
    topic_ids = serializers.ListField(
        child=serializers.UUIDField(), min_length=1, max_length=20
    )
    question_count = serializers.IntegerField(min_value=1, max_value=20)

    def validate_topic_ids(self, value):
        if len({str(item) for item in value}) != len(value):
            raise serializers.ValidationError("Темы не должны повторяться")
        return value


class AnswerTextInputSerializer(StrictSerializer):
    kind = serializers.ChoiceField(choices=["main", "clarification"])
    text = serializers.CharField(min_length=1, max_length=8000)


class AnswerAudioInputSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=AnswerKind.choices)
    file = serializers.FileField(allow_empty_file=True)

    def to_internal_value(self, data):
        try:
            return super().to_internal_value(data)
        except serializers.ValidationError:
            raise invalid("Multipart требует kind (main|clarification) и файл file")


class AnswerPatchSerializer(StrictSerializer):
    text = serializers.CharField(min_length=1, max_length=8000)


def answer_payload(answer: Answer) -> dict:
    return {
        "id": str(answer.pk),
        "kind": answer.kind,
        "input_type": answer.input_type,
        "state": answer.state,
        "transcript": answer.transcript,
        "error": answer.error,
    }


def evaluation_payload(evaluation: Evaluation, item: InterviewItem) -> dict:
    raw = evaluation.raw or {}
    snapshot = item.snapshot or {}
    return {
        "score": evaluation.score,
        "max_score": 100,
        "criteria": raw.get("criteria", []),
        "errors": raw.get("errors", []),
        "strengths": raw.get("strengths", []),
        "recommendations": raw.get("recommendations", []),
        # Эталон и альтернативы неизменяемы: только сохранённый snapshot.
        "reference_answer": snapshot.get("reference_answer", ""),
        "alternative_answers": snapshot.get("accepted_alternatives", []),
    }


def item_payload(item: InterviewItem, interview: Interview) -> dict:
    answers = {}
    for answer in item.answers.all():
        answers[answer.kind] = answer
    evaluation = getattr(item, "evaluation", None)
    visible = (
        evaluation is not None
        and evaluation.status == "completed"
        and not (
            interview.mode == Mode.INTERVIEW
            and interview.state == InterviewState.ACTIVE
        )
    )
    return {
        "id": str(item.pk),
        "ordinal": item.ordinal,
        "topic_id": str(item.topic_id),
        "question": item.snapshot.get("text", ""),
        "state": item.state,
        "clarification": item.clarification,
        "main_answer": (answer_payload(answers["main"]) if "main" in answers else None),
        "clarification_answer": (
            answer_payload(answers["clarification"])
            if "clarification" in answers
            else None
        ),
        "evaluation": evaluation_payload(evaluation, item) if visible else None,
    }


def compute_summary(interview: Interview) -> dict:
    items = list(interview.items.all())
    evaluated = []
    skipped = 0
    failed = 0
    for item in items:
        evaluation = getattr(item, "evaluation", None)
        if evaluation is not None and evaluation.status == "completed":
            evaluated.append(evaluation)
        if item.state == ItemState.SKIPPED:
            skipped += 1
        elif item.state == ItemState.FAILED:
            failed += 1
    score = sum(item.score for item in evaluated)
    max_score = 100 * len(evaluated)
    unanswered = max(0, len(items) - len(evaluated) - skipped - failed)
    return {
        "score": score,
        "max_score": max_score,
        "percentage": round(score * 100 / max_score, 2) if max_score else None,
        "evaluated_count": len(evaluated),
        "skipped_count": skipped,
        "failed_count": failed,
        "unanswered_count": unanswered,
    }


def interview_payload(interview: Interview) -> dict:
    items = list(interview.items.all())
    return {
        "id": str(interview.pk),
        "mode": interview.mode,
        "specialization_id": str(interview.specialization_id),
        "level": interview.level,
        "topic_ids": [str(link.topic_id) for link in interview.topics.all()],
        "question_count": interview.question_count,
        "state": interview.state,
        "created_at": interview.created_at,
        "completed_at": interview.completed_at,
        "clarifications_used": interview.clarifications_used,
        "items": [item_payload(item, interview) for item in items],
        "summary": (
            None
            if interview.state == InterviewState.ACTIVE
            else compute_summary(interview)
        ),
    }
