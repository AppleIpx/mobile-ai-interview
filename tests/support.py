"""Общие помощники тестов P2: каталог, пользователи, токены, интервью."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from rest_framework.test import APIClient

from apps.catalog.models import (
    Question,
    QuestionRevision,
    Specialization,
    SpecializationTopic,
    Technology,
    Topic,
)

PASSWORD = "TestPass12345"
CONSENT_VERSION = "2026-12-04"


@dataclass
class Catalog:
    specialization: Specialization
    technology: Technology
    topic: Topic


def unique_email(prefix: str = "user") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}@example.com"


def new_key() -> str:
    return str(uuid.uuid4())


def make_catalog(
    questions: int = 3,
    level: str = "junior",
    *,
    spec_slug: str = "backend",
    technology_slug: str = "python",
    topic_slug: str = "types",
) -> Catalog:
    specialization = Specialization.objects.create(
        slug=spec_slug, name="Backend"
    )
    technology = Technology.objects.create(slug=technology_slug, name="Python")
    topic = Topic.objects.create(
        technology=technology, slug=topic_slug, name="Типы и объекты"
    )
    SpecializationTopic.objects.create(specialization=specialization, topic=topic)
    rubric = {
        "max_score": 100,
        "criteria": [
            {
                "id": criterion_id,
                "title": title,
                "weight": weight,
                "levels": {
                    "0": {"score": 0, "descriptor": "неверно"},
                    "1": {"score": weight // 2, "descriptor": "частично"},
                    "2": {"score": weight, "descriptor": "верно"},
                },
            }
            for criterion_id, title, weight in (
                ("correctness", "Техническая правильность", 40),
                ("completeness", "Полнота", 30),
                ("principles", "Понимание принципов", 20),
                ("terminology", "Терминология", 10),
            )
        ],
    }
    for index in range(questions):
        question = Question.objects.create(
            specialization=specialization,
            topic=topic,
            level=level,
        )
        revision = QuestionRevision.objects.create(
            question=question,
            revision=1,
            text=f"Вопрос {index + 1} по теме?",
            reference_answer="Эталонный ответ.",
            accepted_alternatives=["Альтернативный корректный ответ."],
            rubric=rubric,
            verified=True,
        )
        question.active_revision = revision
        question.save(update_fields=["active_revision"])
    return Catalog(
        specialization=specialization,
        technology=technology,
        topic=topic,
    )


def register_user(client: APIClient, email: str | None = None, name: str = "Test User"):
    email = email or unique_email()
    response = client.post(
        "/api/v1/auth/register",
        {"email": email, "password": PASSWORD, "name": name},
        format="json",
    )
    assert response.status_code == 201, response.content
    return email, response


def login_user(client: APIClient, email: str, password: str = PASSWORD):
    response = client.post(
        "/api/v1/auth/login",
        {"email": email, "password": password},
        format="json",
    )
    assert response.status_code == 200, response.content
    return response.json()


def authenticated_client(token: str) -> APIClient:
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def accept_consent(client: APIClient, version: str = CONSENT_VERSION):
    response = client.post(
        "/api/v1/consents",
        {"version": version},
        format="json",
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )
    assert response.status_code == 201, response.content
    return response


def create_interview(
    client: APIClient,
    catalog: Catalog,
    *,
    mode: str = "training",
    question_count: int = 1,
    key: str | None = None,
):
    return client.post(
        "/api/v1/interviews",
        {
            "mode": mode,
            "specialization_id": str(catalog.specialization.pk),
            "level": "junior",
            "topic_ids": [str(catalog.topic.pk)],
            "question_count": question_count,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=key or new_key(),
    )


def bootstrap(
    *,
    mode: str = "training",
    question_count: int = 1,
    consent: bool = True,
    questions: int = 3,
):
    """Создаёт каталог, пользователя, токен, согласие и интервью.

    Возвращает ``catalog``, ``email``, ``tokens``, ``client`` и ``interview``.
    """
    catalog = make_catalog(questions=questions)
    client = APIClient()
    email, _ = register_user(client)
    tokens = login_user(client, email)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    if consent:
        accept_consent(client)
    response = create_interview(
        client, catalog, mode=mode, question_count=question_count
    )
    assert response.status_code == 201, response.content
    return catalog, email, tokens, client, response.json()
