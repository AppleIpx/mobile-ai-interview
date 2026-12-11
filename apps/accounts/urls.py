from django.urls import path

from .views import (
    AudioDeleteView,
    ConsentView,
    LoginView,
    LogoutView,
    MeView,
    RefreshView,
    RegisterView,
)

urlpatterns = [
    path("auth/register", RegisterView.as_view()),
    path("auth/login", LoginView.as_view()),
    path("auth/refresh", RefreshView.as_view()),
    path("auth/logout", LogoutView.as_view()),
    path("me", MeView.as_view()),
    path("me/audio", AudioDeleteView.as_view()),
    path("consents", ConsentView.as_view()),
]
