"""Параметры запроса и представление каталога."""

from rest_framework import serializers

from .models import Level, Specialization, Topic


class CatalogQuerySerializer(serializers.Serializer):
    level = serializers.ChoiceField(choices=Level.choices)


def catalog_payload(
    entries: list[tuple[Specialization, list[tuple[Topic, int]]]],
) -> dict:
    return {
        "specializations": [
            {
                "id": str(specialization.pk),
                "slug": specialization.slug,
                "name": specialization.name,
                "topics": [
                    {
                        "id": str(topic.pk),
                        "slug": topic.slug,
                        "name": topic.name,
                        "technology": {
                            "id": str(topic.technology_id),
                            "slug": topic.technology.slug,
                            "name": topic.technology.name,
                        },
                        "available_count": count,
                    }
                    for topic, count in topics
                ],
            }
            for specialization, topics in entries
        ],
        "levels": list(Level.values),
    }
