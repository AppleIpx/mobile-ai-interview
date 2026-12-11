"""P4: реальный multipart-аудиоприём, staging, лимиты и очистка."""

from __future__ import annotations

import io
import tempfile
import uuid
import wave
from pathlib import Path
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.interviews.models import (
    Answer,
    AnswerState,
    InterviewItem,
    ItemState,
    Job,
    JobOutbox,
    JobStage,
    JobState,
)
from tests.openapi_support import OpenAPIValidator
from tests.support import (
    accept_consent,
    create_interview,
    login_user,
    make_catalog,
    new_key,
    register_user,
)


def wav_bytes(frames: int = 1600) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\0\0" * frames)
    return buffer.getvalue()


class AudioUploadTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.validator = OpenAPIValidator()

    def setUp(self):
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        self.override = override_settings(PRIVATE_MEDIA_ROOT=Path(self.media.name))
        self.override.enable()
        self.addCleanup(self.override.disable)

        self.catalog = make_catalog()
        self.client = APIClient()
        email, _ = register_user(self.client)
        tokens = login_user(self.client, email)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        accept_consent(self.client)
        interview = create_interview(self.client, self.catalog).json()
        self.interview_id = interview["id"]
        self.item_id = interview["items"][0]["id"]
        self._bytes = wav_bytes()

    def upload(self, *, kind="main", data=None, name="answer.wav", key=None, item_id=None):
        return self.client.post(
            f"/api/v1/items/{item_id or self.item_id}/answers",
            {
                "kind": kind,
                "file": SimpleUploadedFile(
                    name, self._bytes if data is None else data, content_type="audio/wav"
                ),
            },
            format="multipart",
            HTTP_IDEMPOTENCY_KEY=key or new_key(),
        )

    def media_files(self):
        return [path for path in Path(self.media.name).iterdir() if path.is_file()]

    def test_upload_success_creates_answer_job_outbox_and_file(self):
        response = self.upload()
        self.assertEqual(response.status_code, 202, response.content)
        body = response.json()
        self.validator.validate_named(body, "Answer")
        self.assertEqual(body["state"], "transcribing")
        self.assertEqual(body["input_type"], "audio")

        answer = Answer.objects.get(pk=body["id"])
        self.assertEqual(answer.state, AnswerState.TRANSCRIBING)
        self.assertEqual(answer.input_type, "audio")
        self.assertIsNotNone(answer.audio_path)
        stored = Path(self.media.name) / answer.audio_path
        self.assertTrue(stored.is_file())
        self.assertEqual(stored.stat().st_mode & 0o777, 0o600)

        job = Job.objects.get(answer=answer, stage=JobStage.TRANSCRIPTION)
        self.assertEqual(job.state, JobState.PENDING)
        self.assertEqual(job.generation, 0)
        self.assertTrue(
            JobOutbox.objects.filter(job=job, generation=job.generation).exists()
        )
        self.assertEqual(
            InterviewItem.objects.get(pk=self.item_id).state,
            ItemState.MAIN_PROCESSING,
        )

    def test_oversized_upload_is_413_and_cleans_file(self):
        with patch("apps.interviews.audio.storage.MAX_BYTES", 10):
            response = self.upload()
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json()["error"]["code"], "FILE_TOO_LARGE")
        self.assertEqual(Answer.objects.count(), 0)
        self.assertEqual(self.media_files(), [])

    def test_invalid_audio_is_400_and_cleans_file(self):
        response = self.upload(data=b"not-audio", name="bad.wav")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "INVALID_INPUT")
        self.assertEqual(Answer.objects.count(), 0)
        self.assertEqual(self.media_files(), [])

    def test_missing_file_and_invalid_kind_are_400(self):
        missing = self.client.post(
            f"/api/v1/items/{self.item_id}/answers",
            {"kind": "main"},
            format="multipart",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(missing.json()["error"]["code"], "INVALID_INPUT")

        invalid_kind = self.upload(kind="other")
        self.assertEqual(invalid_kind.status_code, 400)
        self.assertEqual(self.media_files(), [])

    def test_idempotent_replay_returns_same_answer_without_second_file(self):
        key = new_key()
        first = self.upload(key=key)
        second = self.upload(key=key)
        self.assertEqual(first.status_code, 202, first.content)
        self.assertEqual(second.status_code, 202, second.content)
        self.assertEqual(first.json()["id"], second.json()["id"])
        self.assertEqual(Answer.objects.count(), 1)
        self.assertEqual(Job.objects.filter(stage=JobStage.TRANSCRIPTION).count(), 1)
        self.assertEqual(len(self.media_files()), 1)

    def test_duplicate_while_processing_is_409_and_cleans_staged_file(self):
        self.assertEqual(self.upload().status_code, 202)
        response = self.upload()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "STATE_CONFLICT")
        self.assertEqual(len(self.media_files()), 1)

    def test_wrong_state_rollback_cleans_only_own_file(self):
        InterviewItem.objects.filter(pk=self.item_id).update(
            state=ItemState.DECISION_PENDING
        )
        response = self.upload()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.media_files(), [])
        self.assertEqual(Answer.objects.count(), 0)

    def test_foreign_item_is_404_without_persisting(self):
        response = self.upload(item_id=uuid.uuid4())
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.media_files(), [])

    def test_filename_traversal_is_not_used(self):
        response = self.upload(name="../../evil.wav")
        self.assertEqual(response.status_code, 202, response.content)
        answer = Answer.objects.get(pk=response.json()["id"])
        self.assertNotIn("..", answer.audio_path)
        self.assertRegex(answer.audio_path, r"^[0-9a-f]{32}\.audio$")
        self.assertFalse((Path(self.media.name).parent / "evil.wav").exists())
