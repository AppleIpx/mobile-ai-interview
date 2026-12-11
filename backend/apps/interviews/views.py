"""REST API v1 для интервью, вопросов, ответов и статистики."""

from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.analytics.services import build_statistics
from apps.common.errors import (
    FILE_TOO_LARGE,
    APIError,
    conflict,
    invalid,
    not_found,
)
from apps.common.idempotency import idempotent
from apps.common.pagination import decode_cursor, encode_cursor, parse_limit
from apps.interviews.audio import storage
from apps.interviews.models import (
    Answer,
    AnswerKind,
    AnswerState,
    Interview,
    InterviewState,
)
from apps.interviews.serializers import (
    AnswerPatchSerializer,
    AnswerTextInputSerializer,
    InterviewCreateSerializer,
    answer_payload,
    interview_payload,
)
from apps.interviews.services import (
    create_audio_answer,
    create_interview,
    create_text_answer,
    ensure_current,
    finish_interview,
    lock_answer,
    retry_answer,
    skip_item,
    submit_answer,
)


def _interview_queryset():
    return Interview.objects.select_related("specialization").prefetch_related(
        "topics", "items__answers", "items__evaluation"
    )


def _load_interview(interview_id) -> Interview:
    return _interview_queryset().get(pk=interview_id)


def _owned_answer(user, answer_id) -> Answer:
    answer = Answer.objects.filter(pk=answer_id, item__interview__owner=user).first()
    if answer is None:
        raise not_found("Ответ не найден")
    return answer


class InterviewListCreateView(APIView):
    def get(self, request):
        limit = parse_limit(request.query_params.get("limit"))
        cursor = decode_cursor(request.query_params.get("cursor"))
        queryset = _interview_queryset().filter(owner=request.user)
        if cursor is not None:
            created_at, object_id = cursor
            queryset = queryset.filter(
                Q(created_at__lt=created_at)
                | Q(created_at=created_at, pk__lt=object_id)
            )
        rows = list(queryset.order_by("-created_at", "-id")[: limit + 1])
        has_more = len(rows) > limit
        page = rows[:limit]
        next_cursor = (
            encode_cursor(page[-1].created_at, page[-1].pk)
            if has_more and page
            else None
        )
        return Response(
            {
                "items": [interview_payload(item) for item in page],
                "next_cursor": next_cursor,
            }
        )

    @idempotent
    def post(self, request):
        serializer = InterviewCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        interview = create_interview(request.user, serializer.validated_data)
        return Response(
            interview_payload(_load_interview(interview.pk)),
            status=status.HTTP_201_CREATED,
        )


class ActiveInterviewView(APIView):
    def get(self, request):
        interview = (
            _interview_queryset()
            .filter(owner=request.user, state=InterviewState.ACTIVE)
            .first()
        )
        if interview is None:
            raise not_found("Активное интервью не найдено")
        return Response(interview_payload(interview))


class InterviewDetailView(APIView):
    def get(self, request, interview_id):
        interview = (
            _interview_queryset().filter(owner=request.user, pk=interview_id).first()
        )
        if interview is None:
            raise not_found("Интервью не найдено")
        return Response(interview_payload(interview))


class FinishInterviewView(APIView):
    @idempotent
    def post(self, request, interview_id):
        interview = finish_interview(request.user, interview_id)
        return Response(interview_payload(_load_interview(interview.pk)))


class SkipItemView(APIView):
    @idempotent
    def post(self, request, item_id):
        interview = skip_item(request.user, item_id)
        return Response(interview_payload(_load_interview(interview.pk)))


class ItemAnswersView(APIView):
    @idempotent
    def post(self, request, item_id):
        if request.content_type and request.content_type.startswith("multipart/"):
            return self.upload_audio(request, item_id)

        serializer = AnswerTextInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        answer = create_text_answer(request.user, item_id, **serializer.validated_data)
        return Response(answer_payload(answer), status=status.HTTP_201_CREATED)

    def upload_audio(self, request, item_id):
        kind = request.data.get("kind")
        upload = request.FILES.get("file")
        if kind not in AnswerKind.values or upload is None:
            raise invalid("Multipart требует kind (main|clarification) и файл file")
        root = Path(settings.PRIVATE_MEDIA_ROOT)
        staged = None
        try:
            # Staging and ffprobe/FFmpeg validation happen before the domain
            # transaction; only the generated basename enters the database.
            staged = storage.stage_upload(root, upload.chunks())
            answer, _item, _interview = create_audio_answer(
                request.user, item_id, kind, staged
            )
        except storage.AudioTooLarge:
            raise APIError(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                FILE_TOO_LARGE,
                "Файл больше 20 MiB",
            )
        except storage.InvalidAudio:
            raise invalid("Неподдерживаемый формат или длительность аудио")
        except BaseException:
            # Remove only our own staged file on any rollback/race/error.
            if staged is not None:
                try:
                    storage.delete_audio(root, staged)
                except (storage.InvalidAudio, OSError):
                    pass
            raise
        return Response(answer_payload(answer), status=status.HTTP_202_ACCEPTED)


class AnswerDetailView(APIView):
    def get(self, request, answer_id):
        return Response(answer_payload(_owned_answer(request.user, answer_id)))

    @idempotent
    def patch(self, request, answer_id):
        serializer = AnswerPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            interview, item, answer = lock_answer(request.user.pk, answer_id)
            ensure_current(interview, item)
            if answer.state != AnswerState.TRANSCRIPT_READY:
                raise conflict("Редактировать можно только готовый черновик")
            # Готовая транскрипция аудиоответа редактируется как и текстовая:
            # это снижает ошибки распознавания терминов до submit.
            answer.transcript = serializer.validated_data["text"]
            answer.save(update_fields=["transcript", "updated_at"])
        return Response(answer_payload(answer))


class SubmitAnswerView(APIView):
    @idempotent
    def post(self, request, answer_id):
        answer, item, _interview = submit_answer(request.user, answer_id)
        return Response(
            {"answer": answer_payload(answer), "item_state": item.state},
            status=status.HTTP_202_ACCEPTED,
        )


class RetryAnswerView(APIView):
    @idempotent
    def post(self, request, answer_id):
        answer, item, _interview = retry_answer(request.user, answer_id)
        return Response(
            {"answer": answer_payload(answer), "item_state": item.state},
            status=status.HTTP_202_ACCEPTED,
        )


class StatisticsView(APIView):
    """Агрегированная статистика владельца по завершённым интервью."""

    def get(self, request):
        return Response(build_statistics(request.user))
