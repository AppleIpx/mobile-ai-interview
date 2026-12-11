from django.urls import path

from .views import (
    ActiveInterviewView,
    AnswerDetailView,
    FinishInterviewView,
    InterviewDetailView,
    InterviewListCreateView,
    ItemAnswersView,
    RetryAnswerView,
    SkipItemView,
    StatisticsView,
    SubmitAnswerView,
)

urlpatterns = [
    path("interviews", InterviewListCreateView.as_view()),
    path("interviews/active", ActiveInterviewView.as_view()),
    path("interviews/<uuid:interview_id>", InterviewDetailView.as_view()),
    path("interviews/<uuid:interview_id>/finish", FinishInterviewView.as_view()),
    path("items/<uuid:item_id>/skip", SkipItemView.as_view()),
    path("items/<uuid:item_id>/answers", ItemAnswersView.as_view()),
    path("answers/<uuid:answer_id>", AnswerDetailView.as_view()),
    path("answers/<uuid:answer_id>/submit", SubmitAnswerView.as_view()),
    path("answers/<uuid:answer_id>/retry", RetryAnswerView.as_view()),
    path("statistics", StatisticsView.as_view()),
]
