"""Выбор вопросов P3: available_count, равномерность, границы и общие темы."""

from __future__ import annotations

import uuid
from collections import Counter

from django.test import TestCase

from apps.catalog.content import LEVELS
from apps.catalog.importing import import_catalog
from apps.catalog.models import Specialization, SpecializationTopic, Topic
from apps.catalog.selection import availability_counts, selectable_questions
from apps.interviews.models import Interview, InterviewItem
from tests.catalog_support import authenticated_client, production_content
from tests.support import new_key


def _create(
    client,
    specialization,
    topic_ids,
    *,
    mode="training",
    level="junior",
    count=1,
    key=None,
):
    return client.post(
        "/api/v1/interviews",
        {
            "mode": mode,
            "specialization_id": str(specialization.pk),
            "level": level,
            "topic_ids": [str(topic_id) for topic_id in topic_ids],
            "question_count": count,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=key or new_key(),
    )


class CatalogSelectionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        import_catalog(production_content())

    def setUp(self):
        self.client, self.email = authenticated_client()

    def _backend_links(self):
        return list(
            SpecializationTopic.objects.filter(
                specialization__slug="backend"
            )
            .select_related("topic__technology")
            .order_by("topic__technology__slug", "topic__slug")
        )

    def _available_pks(self, spec_slug, technology_slug, topic_slug, level="junior"):
        specialization = Specialization.objects.get(slug=spec_slug)
        topic = Topic.objects.get(
            technology__slug=technology_slug, slug=topic_slug
        )
        return set(
            selectable_questions(
                level=level,
                specialization_id=specialization.pk,
                topic_ids=[topic.pk],
            ).values_list("id", flat=True)
        )

    def test_available_count_matches_selector_for_all_combinations(self):
        counts_by_level = {level: availability_counts(level) for level in LEVELS}
        combinations = 0
        for specialization in Specialization.objects.all():
            topic_ids = list(
                specialization.specialization_topics.values_list(
                    "topic_id", flat=True
                )
            )
            self.assertEqual(len(topic_ids), 11)
            for topic_id in topic_ids:
                for level in LEVELS:
                    selected = selectable_questions(
                        level=level,
                        specialization_id=specialization.pk,
                        topic_ids=[topic_id],
                    ).count()
                    self.assertEqual(selected, 3)
                    self.assertEqual(
                        counts_by_level[level].get(
                            (str(specialization.pk), str(topic_id))
                        ),
                        selected,
                    )
                    combinations += 1
        self.assertEqual(combinations, 132)

    def test_catalog_api_matches_selector_for_every_spec_and_level(self):
        for level in LEVELS:
            body = self.client.get(f"/api/v1/catalog?level={level}").json()
            entries = {
                entry["slug"]: entry for entry in body["specializations"]
            }
            self.assertEqual(len(entries), 4)
            for specialization in Specialization.objects.all():
                entry = entries[specialization.slug]
                linked_ids = {
                    str(topic_id)
                    for topic_id in specialization.specialization_topics.values_list(
                        "topic_id", flat=True
                    )
                }
                self.assertEqual(len(entry["topics"]), 11)
                self.assertEqual(
                    {topic["id"] for topic in entry["topics"]}, linked_ids
                )
                for topic in entry["topics"]:
                    self.assertEqual(topic["available_count"], 3)

    def test_shared_topics_have_disjoint_questions(self):
        for level in LEVELS:
            backend_git = self._available_pks(
                "backend", "git", "branches-and-merge", level
            )
            frontend_git = self._available_pks(
                "frontend", "git", "branches-and-merge", level
            )
            backend_docker = self._available_pks(
                "backend", "docker", "images-and-containers", level
            )
            devops_docker = self._available_pks(
                "devops", "docker", "images-and-containers", level
            )
            self.assertEqual(len(backend_git), 3)
            self.assertEqual(len(frontend_git), 3)
            self.assertEqual(len(backend_docker), 3)
            self.assertEqual(len(devops_docker), 3)
            self.assertTrue(backend_git.isdisjoint(frontend_git))
            self.assertTrue(backend_docker.isdisjoint(devops_docker))

    def test_shared_topic_interview_uses_only_its_specialization(self):
        specialization = Specialization.objects.get(slug="backend")
        topic = Topic.objects.get(
            technology__slug="git", slug="branches-and-merge"
        )
        backend_pks = self._available_pks(
            "backend", "git", "branches-and-merge"
        )

        response = _create(self.client, specialization, [topic.pk])

        self.assertEqual(response.status_code, 201, response.content)
        item = InterviewItem.objects.get(pk=response.json()["items"][0]["id"])
        self.assertIn(uuid.UUID(item.snapshot["question_id"]), backend_pks)

    def test_multi_topic_selection_is_even_and_unique(self):
        links = self._backend_links()[:3]
        topic_ids = [link.topic_id for link in links]

        response = _create(
            self.client,
            links[0].specialization,
            topic_ids,
            mode="interview",
            count=5,
        )

        self.assertEqual(response.status_code, 201, response.content)
        items = response.json()["items"]
        self.assertEqual(len(items), 5)
        texts = [item["question"] for item in items]
        self.assertEqual(len(set(texts)), 5)
        counts = Counter(
            str(InterviewItem.objects.get(pk=item["id"]).topic_id)
            for item in items
        )
        # Остаток отдаётся первым темам в стабильном порядке slug.
        self.assertEqual(
            counts,
            Counter(
                {
                    str(topic_ids[0]): 2,
                    str(topic_ids[1]): 2,
                    str(topic_ids[2]): 1,
                }
            ),
        )

    def test_training_count_equal_to_available(self):
        links = self._backend_links()[:1]
        response = _create(
            self.client,
            links[0].specialization,
            [links[0].topic_id],
            count=3,
        )

        self.assertEqual(response.status_code, 201, response.content)
        items = response.json()["items"]
        self.assertEqual(len(items), 3)
        self.assertEqual(len({item["question"] for item in items}), 3)
        self.assertEqual(
            Counter(
                str(InterviewItem.objects.get(pk=item["id"]).topic_id)
                for item in items
            ),
            Counter({str(links[0].topic_id): 3}),
        )

    def test_training_full_count_for_each_level(self):
        link = self._backend_links()[0]
        for level in LEVELS:
            response = _create(
                self.client,
                link.specialization,
                [link.topic_id],
                level=level,
                count=3,
            )
            self.assertEqual(response.status_code, 201, response.content)
            items = response.json()["items"]
            self.assertEqual(len(items), 3)
            self.assertEqual(len({item["question"] for item in items}), 3)
            self.assertTrue(
                all(
                    InterviewItem.objects.get(pk=item["id"]).snapshot["level"]
                    == level
                    for item in items
                )
            )
            closed = self.client.post(
                f"/api/v1/interviews/{response.json()['id']}/finish",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY=new_key(),
            )
            self.assertEqual(closed.status_code, 200, closed.content)

    def test_question_count_less_than_topics(self):
        links = self._backend_links()[:3]
        response = _create(
            self.client,
            links[0].specialization,
            [link.topic_id for link in links],
            mode="interview",
            count=2,
        )

        self.assertEqual(response.status_code, 201, response.content)
        items = response.json()["items"]
        self.assertEqual(len(items), 2)
        self.assertEqual(len({item["question"] for item in items}), 2)
        self.assertEqual(
            Counter(
                str(InterviewItem.objects.get(pk=item["id"]).topic_id)
                for item in items
            ),
            Counter(
                {str(links[0].topic_id): 1, str(links[1].topic_id): 1}
            ),
        )

    def test_question_count_equals_topic_count(self):
        links = self._backend_links()[:3]
        response = _create(
            self.client,
            links[0].specialization,
            [link.topic_id for link in links],
            mode="interview",
            count=3,
        )

        self.assertEqual(response.status_code, 201, response.content)
        items = response.json()["items"]
        self.assertEqual(len(items), 3)
        self.assertEqual(
            Counter(
                str(InterviewItem.objects.get(pk=item["id"]).topic_id)
                for item in items
            ),
            Counter(
                {
                    str(links[0].topic_id): 1,
                    str(links[1].topic_id): 1,
                    str(links[2].topic_id): 1,
                }
            ),
        )

    def test_training_rejects_multiple_topics(self):
        links = self._backend_links()[:2]
        response = _create(
            self.client,
            links[0].specialization,
            [link.topic_id for link in links],
            mode="training",
            count=2,
        )

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(Interview.objects.count(), 0)

    def test_topic_and_question_count_bounds(self):
        specialization = Specialization.objects.get(slug="backend")
        too_many_topics = _create(
            self.client,
            specialization,
            [uuid.uuid4() for _ in range(21)],
        )
        self.assertEqual(too_many_topics.status_code, 400, too_many_topics.content)

        for count in (0, 21):
            response = _create(
                self.client,
                specialization,
                [uuid.uuid4()],
                count=count,
            )
            self.assertEqual(response.status_code, 400, response.content)

    def test_training_count_above_available_is_409_without_interview(self):
        links = self._backend_links()[:1]
        response = _create(
            self.client,
            links[0].specialization,
            [links[0].topic_id],
            count=4,
        )

        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()["error"]["code"], "STATE_CONFLICT")
        self.assertEqual(Interview.objects.count(), 0)

    def test_interview_two_topics_four_questions(self):
        links = self._backend_links()[:2]
        response = _create(
            self.client,
            links[0].specialization,
            [link.topic_id for link in links],
            mode="interview",
            count=4,
        )

        self.assertEqual(response.status_code, 201, response.content)
        items = response.json()["items"]
        self.assertEqual(len(items), 4)
        self.assertEqual(len({item["question"] for item in items}), 4)
        self.assertEqual(
            Counter(
                str(InterviewItem.objects.get(pk=item["id"]).topic_id)
                for item in items
            ),
            Counter(
                {str(links[0].topic_id): 2, str(links[1].topic_id): 2}
            ),
        )

    def test_interview_more_than_available_is_409(self):
        links = self._backend_links()[:2]
        response = _create(
            self.client,
            links[0].specialization,
            [link.topic_id for link in links],
            mode="interview",
            count=7,
        )

        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(Interview.objects.count(), 0)

    def test_interview_two_topics_six_questions_has_no_repeats(self):
        links = self._backend_links()[:2]
        response = _create(
            self.client,
            links[0].specialization,
            [link.topic_id for link in links],
            mode="interview",
            count=6,
        )

        self.assertEqual(response.status_code, 201, response.content)
        items = response.json()["items"]
        self.assertEqual(len(items), 6)
        self.assertEqual(len({item["question"] for item in items}), 6)
        self.assertEqual(
            Counter(
                str(InterviewItem.objects.get(pk=item["id"]).topic_id)
                for item in items
            ),
            Counter(
                {str(links[0].topic_id): 3, str(links[1].topic_id): 3}
            ),
        )
