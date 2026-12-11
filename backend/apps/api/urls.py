"""Публичные маршруты API v1."""

from django.urls import include, path

from apps.catalog.views import CatalogView

urlpatterns = [
    path("", include("apps.accounts.urls")),
    path("catalog", CatalogView.as_view()),
    path("", include("apps.interviews.urls")),
    path("", include("apps.analytics.urls")),
]
