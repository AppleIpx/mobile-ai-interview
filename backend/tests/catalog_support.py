"""Общие помощники тестов P3: production-каталог, импорт и клиент."""

from __future__ import annotations

import io

from django.conf import settings
from django.core.management import call_command
from rest_framework.test import APIClient

from apps.catalog.content import CatalogContent, load_catalog_content
from tests.support import accept_consent, login_user, register_user


def production_content() -> CatalogContent:
    return load_catalog_content(settings.CATALOG_CONTENT_ROOT)


def seed_production_catalog() -> None:
    call_command("seed_catalog", stdout=io.StringIO(), stderr=io.StringIO())


def authenticated_client() -> tuple[APIClient, str]:
    client = APIClient()
    email, _ = register_user(client)
    tokens = login_user(client, email)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    accept_consent(client)
    return client, email
