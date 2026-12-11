from django.urls import include, path
from rest_framework.routers import SimpleRouter

from .views import (
    AnswerDetailView,
    InterviewViewSet,
    ItemAnswersView,
    RetryAnswerView,
    SkipItemView,
    SubmitAnswerView,
)

router = SimpleRouter(trailing_slash=False, use_regex_path=False)
router.register("interviews", InterviewViewSet, basename="interview")

urlpatterns = [
    path("", include(router.urls)),
    path("items/<uuid:item_id>/skip", SkipItemView.as_view()),
    path("items/<uuid:item_id>/answers", ItemAnswersView.as_view()),
    path("answers/<uuid:answer_id>", AnswerDetailView.as_view()),
    path("answers/<uuid:answer_id>/submit", SubmitAnswerView.as_view()),
    path("answers/<uuid:answer_id>/retry", RetryAnswerView.as_view()),
]
