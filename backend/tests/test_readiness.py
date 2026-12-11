"""Readiness, gate миграций и JSON 413."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.common.readiness import schema_status


class ReadinessTests(TestCase):
    def test_schema_is_current_in_test_database(self):
        self.assertTrue(schema_status().current)

    def test_ready_reports_migrations_and_healthy_dependencies(self):
        response = self.client.get("/health/ready")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["checks"]["migrations"], "ok")
        self.assertEqual(body["checks"]["database"], "ok")
        cache_control = response.headers["Cache-Control"]
        self.assertIn("no-cache", cache_control)
        self.assertIn("no-store", cache_control)

    def test_ready_stays_diagnostic_when_migrations_pending(self):
        with patch(
            "apps.health.services.schema_status",
            return_value=SimpleNamespace(current=False, pending=["x"]),
        ):
            response = self.client.get("/health/ready")
        self.assertEqual(response.status_code, 503)
        body = response.json()
        self.assertEqual(body["status"], "degraded")
        self.assertEqual(body["checks"]["migrations"], "pending")
        # Liveness не зависит от БД и миграций.
        self.assertEqual(self.client.get("/health/live").status_code, 200)

    def test_ready_reports_unavailable_dependencies_without_crash(self):
        with patch("apps.health.services._database_status", return_value="unavailable"), patch(
            "apps.health.services._redis_status", return_value="unavailable"
        ):
            response = self.client.get("/health/ready")
        self.assertEqual(response.status_code, 503)
        body = response.json()
        self.assertEqual(body["checks"]["database"], "unavailable")
        self.assertEqual(body["checks"]["redis"], "unavailable")
        self.assertEqual(self.client.get("/health/live").status_code, 200)
        # После снятия подмены readiness восстанавливается без кеша.
        recovered = self.client.get("/health/ready")
        self.assertEqual(recovered.status_code, 200)
        self.assertEqual(recovered.json()["status"], "ok")

    def test_business_api_closed_before_migrations_but_health_open(self):
        with patch(
            "apps.common.middleware.schema_status_cached",
            return_value=SimpleNamespace(current=False, pending=["x"]),
        ):
            api = APIClient().get("/api/v1/me")
            health = APIClient().get("/health/live")
        self.assertEqual(api.status_code, 503)
        self.assertEqual(api.json()["error"]["code"], "SERVICE_UNAVAILABLE")
        self.assertEqual(health.status_code, 200)


@override_settings(DATA_UPLOAD_MAX_MEMORY_SIZE=16, MAX_REQUEST_BODY_BYTES=16)
class RequestTooLargeTests(TestCase):
    def test_oversized_body_returns_contract_json_413(self):
        response = APIClient().post(
            "/api/v1/auth/register",
            {"email": "x@example.com", "password": "TestPass12345", "name": "x"},
            format="json",
        )
        self.assertEqual(response.status_code, 413, response.content)
        body = response.json()
        self.assertEqual(body["error"]["code"], "FILE_TOO_LARGE")
        self.assertIn("request_id", body["error"])
