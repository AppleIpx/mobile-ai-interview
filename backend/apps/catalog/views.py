"""GET /catalog: темы специальности с числом доступных вопросов по уровню."""

from __future__ import annotations

from collections import defaultdict

from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalog.models import Level, Specialization, SpecializationTopic
from apps.catalog.selection import availability_counts
from apps.common.errors import invalid


class CatalogView(APIView):
    def get(self, request):
        level = request.query_params.get("level")
        if level not in Level.values:
            raise invalid(
                "Параметр level обязателен и должен быть junior|middle|senior",
                {"fields": {"level": ["Недопустимый уровень"]}},
            )

        counts = availability_counts(level)
        topics_by_specialization = defaultdict(list)
        links = SpecializationTopic.objects.select_related("topic__technology")
        for link in links:
            topic = link.topic
            technology = topic.technology
            specialization_id = str(link.specialization_id)
            topic_id = str(topic.pk)
            topics_by_specialization[specialization_id].append(
                {
                    "id": topic_id,
                    "slug": topic.slug,
                    "name": topic.name,
                    "technology": {
                        "id": str(technology.pk),
                        "slug": technology.slug,
                        "name": technology.name,
                    },
                    "available_count": counts.get((specialization_id, topic_id), 0),
                }
            )

        specializations = [
            {
                "id": str(spec.pk),
                "slug": spec.slug,
                "name": spec.name,
                "topics": sorted(
                    topics_by_specialization[str(spec.pk)],
                    key=lambda topic: (topic["technology"]["slug"], topic["slug"]),
                ),
            }
            for spec in Specialization.objects.order_by("slug")
        ]

        return Response(
            {"specializations": specializations, "levels": list(Level.values)}
        )
