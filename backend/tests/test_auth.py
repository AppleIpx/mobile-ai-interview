"""Аутентификация, refresh-ротация, logout, согласия и профиль."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.hashers import identify_hasher
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountDeletion, Consent, DeviceSession, User
from tests.support import (
    CONSENT_VERSION,
    PASSWORD,
    accept_consent,
    login_user,
    new_key,
    register_user,
    unique_email,
)


class AuthTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_register_hashes_password_and_returns_user(self):
        email, response = register_user(self.client, email=unique_email("reg"))
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(set(body), {"user"})
        self.assertEqual(body["user"]["email"], email)
        self.assertEqual(body["user"]["theme"], "system")
        user = User.objects.get(email=email)
        self.assertEqual(identify_hasher(user.password).algorithm, "argon2")

    def test_duplicate_email_case_insensitive_rejected(self):
        email = unique_email("dup")
        register_user(self.client, email=email)
        response = self.client.post(
            "/api/v1/auth/register",
            {"email": email.upper(), "password": PASSWORD, "name": "Dup"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "INVALID_INPUT")

    def test_weak_password_rejected(self):
        response = self.client.post(
            "/api/v1/auth/register",
            {"email": unique_email("weak"), "password": "123", "name": "Weak"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.json()["error"]["details"]["fields"])

    def test_login_success_returns_15_minute_access(self):
        email, _ = register_user(self.client)
        body = login_user(self.client, email)
        self.assertEqual(body["expires_in"], 900)
        self.assertTrue(body["access"])
        self.assertTrue(body["refresh"])

    def test_wrong_password_and_unknown_email_are_401(self):
        email, _ = register_user(self.client)
        wrong = self.client.post(
            "/api/v1/auth/login",
            {"email": email, "password": "WrongPass12345"},
            format="json",
        )
        unknown = self.client.post(
            "/api/v1/auth/login",
            {"email": unique_email("nobody"), "password": PASSWORD},
            format="json",
        )
        for response in (wrong, unknown):
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json()["error"]["code"], "UNAUTHENTICATED")

    def test_access_token_expires_after_15_minutes(self):
        email, _ = register_user(self.client)
        tokens = login_user(self.client, email)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        self.assertEqual(self.client.get("/api/v1/me").status_code, 200)

        import django.core.signing as signing

        future = signing.time.time() + 901
        with patch.object(signing.time, "time", return_value=future):
            response = self.client.get("/api/v1/me")
        self.assertEqual(response.status_code, 401)

    def test_refresh_rotation_and_reuse_rejected(self):
        email, _ = register_user(self.client)
        tokens = login_user(self.client, email)
        old_refresh = tokens["refresh"]

        rotated = self.client.post(
            "/api/v1/auth/refresh",
            {"refresh": old_refresh},
            format="json",
        )
        self.assertEqual(rotated.status_code, 200)
        new_tokens = rotated.json()
        self.assertNotEqual(new_tokens["refresh"], old_refresh)

        reused = self.client.post(
            "/api/v1/auth/refresh",
            {"refresh": old_refresh},
            format="json",
        )
        self.assertEqual(reused.status_code, 401)
        self.assertEqual(reused.json()["error"]["code"], "UNAUTHENTICATED")

        again = self.client.post(
            "/api/v1/auth/refresh",
            {"refresh": new_tokens["refresh"]},
            format="json",
        )
        self.assertEqual(again.status_code, 200)

    def test_sequential_refresh_rotations_slide_seven_days(self):
        email, _ = register_user(self.client)
        tokens = login_user(self.client, email)
        current = tokens["refresh"]
        previous_expiry = DeviceSession.objects.get(user__email=email).expires_at
        seen = {current}
        for _ in range(3):
            response = self.client.post(
                "/api/v1/auth/refresh",
                {"refresh": current},
                format="json",
            )
            self.assertEqual(response.status_code, 200, response.content)
            body = response.json()
            self.assertNotIn(body["refresh"], seen)
            seen.add(body["refresh"])
            session = DeviceSession.objects.get(user__email=email)
            self.assertGreaterEqual(session.expires_at, previous_expiry)
            self.assertGreater(
                session.expires_at, timezone.now() + timedelta(days=6, hours=23)
            )
            previous_expiry = session.expires_at
            current = body["refresh"]

    def test_expired_refresh_rejected(self):
        email, _ = register_user(self.client)
        tokens = login_user(self.client, email)
        DeviceSession.objects.filter(user__email=email).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        response = self.client.post(
            "/api/v1/auth/refresh",
            {"refresh": tokens["refresh"]},
            format="json",
        )
        self.assertEqual(response.status_code, 401)

    def test_logout_revokes_access_and_refresh(self):
        email, _ = register_user(self.client)
        tokens = login_user(self.client, email)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        logout = self.client.post(
            "/api/v1/auth/logout",
            {"refresh": tokens["refresh"]},
            format="json",
        )
        self.assertEqual(logout.status_code, 204)

        self.assertEqual(self.client.get("/api/v1/me").status_code, 401)
        refresh = self.client.post(
            "/api/v1/auth/refresh",
            {"refresh": tokens["refresh"]},
            format="json",
        )
        self.assertEqual(refresh.status_code, 401)

    def test_logout_with_foreign_refresh_rejected(self):
        email, _ = register_user(self.client)
        tokens = login_user(self.client, email)
        other_email, _ = register_user(self.client)
        other = login_user(self.client, other_email)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        response = self.client.post(
            "/api/v1/auth/logout",
            {"refresh": other["refresh"]},
            format="json",
        )
        self.assertEqual(response.status_code, 401)

    def test_consent_version_must_match(self):
        email, _ = register_user(self.client)
        tokens = login_user(self.client, email)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")

        wrong = self.client.post(
            "/api/v1/consents",
            {"version": "old-version"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(wrong.status_code, 400)
        self.assertEqual(wrong.json()["error"]["code"], "INVALID_INPUT")

        ok = accept_consent(self.client)
        self.assertEqual(ok.json()["version"], CONSENT_VERSION)
        me = self.client.get("/api/v1/me").json()
        self.assertEqual(me["consent_version"], CONSENT_VERSION)
        self.assertTrue(Consent.objects.filter(user__email=email).exists())

    def test_profile_update_and_account_deletion(self):
        email, _ = register_user(self.client)
        tokens = login_user(self.client, email)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")

        patch_key = new_key()
        updated = self.client.patch(
            "/api/v1/me",
            {"name": "Renamed", "theme": "dark"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=patch_key,
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["user"]["name"], "Renamed")
        self.assertEqual(updated.json()["user"]["theme"], "dark")

        deleted = self.client.delete(
            "/api/v1/me", HTTP_IDEMPOTENCY_KEY=new_key()
        )
        self.assertEqual(deleted.status_code, 202)
        self.assertEqual(deleted.json()["state"], "pending")
        self.assertTrue(
            AccountDeletion.objects.filter(user__email=email).exists()
        )

        self.assertEqual(self.client.get("/api/v1/me").status_code, 401)
        relogin = self.client.post(
            "/api/v1/auth/login",
            {"email": email, "password": PASSWORD},
            format="json",
        )
        self.assertEqual(relogin.status_code, 401)

    def test_account_deletion_replay_after_revoke_is_401(self):
        email, _ = register_user(self.client)
        tokens = login_user(self.client, email)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        key = new_key()
        self.assertEqual(
            self.client.delete(
                "/api/v1/me", HTTP_IDEMPOTENCY_KEY=key
            ).status_code,
            202,
        )
        replay = self.client.delete(
            "/api/v1/me", HTTP_IDEMPOTENCY_KEY=key
        )
        self.assertEqual(replay.status_code, 401)
