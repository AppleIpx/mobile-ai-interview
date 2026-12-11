"""HTTP-ручки интервью, вопросов и ответов."""

from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ViewSet

from apps.common.idempotency import idempotent
from apps.common.pagination import decode_cursor, parse_limit

from .serializers import (
    AnswerAudioInputSerializer,
    AnswerPatchSerializer,
    AnswerTextInputSerializer,
    InterviewCreateSerializer,
    answer_payload,
    interview_payload,
)
from .services import create_interview, finish_interview, skip_item
from .services.answers import (
    create_text_answer,
    retry_answer,
    submit_answer,
    update_answer_transcript,
)
from .services.audio_upload import upload_audio_answer
from .services.queries import (
    get_active_interview,
    get_answer,
    get_interview,
    list_interviews,
    load_interview,
)


class InterviewViewSet(ViewSet):
    lookup_url_kwarg = "interview_id"
    lookup_value_converter = "uuid"

    def list(self, request):
        page, next_cursor = list_interviews(
            request.user,
            limit=parse_limit(request.query_params.get("limit")),
            cursor=decode_cursor(request.query_params.get("cursor")),
        )
        return Response(
            {
                "items": [interview_payload(item) for item in page],
                "next_cursor": next_cursor,
            }
        )

    @idempotent
    def create(self, request):
        serializer = InterviewCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        interview = create_interview(request.user, serializer.validated_data)
        return Response(
            interview_payload(load_interview(interview.pk)),
            status=status.HTTP_201_CREATED,
        )

    @action(detail=False)
    def active(self, request):
        return Response(interview_payload(get_active_interview(request.user)))

    def retrieve(self, request, interview_id):
        return Response(interview_payload(get_interview(request.user, interview_id)))

    @action(detail=True, methods=["post"])
    @idempotent
    def finish(self, request, interview_id):
        interview = finish_interview(request.user, interview_id)
        return Response(interview_payload(load_interview(interview.pk)))


class SkipItemView(APIView):
    @idempotent
    def post(self, request, item_id):
        interview = skip_item(request.user, item_id)
        return Response(interview_payload(load_interview(interview.pk)))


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
        serializer = AnswerAudioInputSerializer(
            data={"kind": request.data.get("kind"), "file": request.FILES.get("file")}
        )
        serializer.is_valid(raise_exception=True)
        answer = upload_audio_answer(
            request.user,
            item_id,
            kind=serializer.validated_data["kind"],
            chunks=serializer.validated_data["file"].chunks(),
        )
        return Response(answer_payload(answer), status=status.HTTP_202_ACCEPTED)


class AnswerDetailView(APIView):
    def get(self, request, answer_id):
        return Response(answer_payload(get_answer(request.user, answer_id)))

    @idempotent
    def patch(self, request, answer_id):
        serializer = AnswerPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        answer = update_answer_transcript(
            request.user, answer_id, **serializer.validated_data
        )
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
