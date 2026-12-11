"""HTTP-ручка каталога."""

from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.errors import invalid

from .selection import load_catalog
from .serializers import CatalogQuerySerializer, catalog_payload


class CatalogView(APIView):
    def get(self, request):
        serializer = CatalogQuerySerializer(data=request.query_params)
        if not serializer.is_valid():
            raise invalid(
                "Параметр level обязателен и должен быть junior|middle|senior",
                {"fields": {"level": ["Недопустимый уровень"]}},
            )
        return Response(catalog_payload(load_catalog(**serializer.validated_data)))
