"""Статистика пользователя."""

from rest_framework.response import Response
from rest_framework.views import APIView

from .services import build_statistics


class StatisticsView(APIView):
    """Агрегированная статистика владельца по завершённым интервью."""

    def get(self, request):
        return Response(build_statistics(request.user))
