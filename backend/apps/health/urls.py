from django.urls import path

from . import views

urlpatterns = [
    path("", views.ready, name="health-ready-root"),
    path("live", views.live, name="health-live"),
    path("ready", views.ready, name="health-ready"),
]
