"""Lightweight tests for P4 primitives; no Django database or STT model."""
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
import uuid
import wave
from unittest.mock import patch

from apps.interviews.audio import client, storage
from apps.interviews.audio.retry import next_retry


class StorageTests(unittest.TestCase):
    def test_real_wav_is_staged_and_validated(self):
        data = io.BytesIO()
        with wave.open(data, 'wb') as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(16000)
            audio.writeframes(b'\0\0' * 1600)
        with tempfile.TemporaryDirectory() as tmp:
            name = storage.stage_upload(Path(tmp), [data.getvalue()])
            path = storage.audio_path(Path(tmp), name)
            self.assertTrue(path.is_file())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_invalid_and_oversized_upload_cleaned(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(storage.InvalidAudio):
                storage.stage_upload(Path(tmp), [b'invalid'])
            with patch.object(storage, 'MAX_BYTES', 3):
                with self.assertRaises(storage.AudioTooLarge):
                    storage.stage_upload(Path(tmp), [b'1234'])
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_rejects_traversal_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(storage.InvalidAudio):
                storage.audio_path(Path(tmp), '../something')
            name = uuid.uuid4().hex + '.audio'
            (Path(tmp) / name).symlink_to('/tmp')
            with self.assertRaises(storage.InvalidAudio):
                storage.audio_path(Path(tmp), name)


class FakeConnection:
    def __init__(self, response):
        self.response = response
        self.sock = self
        self.headers = {}
    def connect(self): pass
    def settimeout(self, value): self.timeout = value
    def putrequest(self, *args): pass
    def putheader(self, name, value): self.headers[name] = value
    def endheaders(self): pass
    def send(self, value): pass
    def getresponse(self): return self.response
    def close(self): pass


class Response:
    def __init__(self, status, value, retry=''):
        self.status, self.value, self.retry = status, value, retry
    def getheader(self, name, default=''): return self.retry
    def read(self, size): return json.dumps(self.value).encode()


class ClientTests(unittest.TestCase):
    def invoke(self, response, job=None):
        job = job or uuid.uuid4()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'audio'
            path.write_bytes(b'abc')
            conn = FakeConnection(response)
            with patch.object(client.http.client, 'HTTPConnection', return_value=conn):
                result = client.transcribe('http://host.docker.internal:18767/v1/transcriptions', 'secret', job, path)
            return result, conn

    def test_success_and_timeouts(self):
        job = uuid.uuid4()
        result, conn = self.invoke(Response(200, {'job_id': str(job), 'text': 'текст'}), job)
        self.assertEqual(result, 'текст')
        self.assertEqual(conn.timeout, 600)
        self.assertEqual(conn.headers['Authorization'], 'Bearer secret')

    def test_mismatch_and_busy(self):
        with self.assertRaises(client.STTError) as error:
            self.invoke(Response(200, {'job_id': str(uuid.uuid4()), 'text': 'x'}))
        self.assertTrue(error.exception.retryable)
        with self.assertRaises(client.STTError) as error:
            self.invoke(Response(429, {}, '12'))
        self.assertEqual(error.exception.retry_after, 12)
        self.assertTrue(error.exception.retryable)
        with self.assertRaises(client.STTError) as error:
            self.invoke(Response(400, {}))
        self.assertFalse(error.exception.retryable)

class RetryTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.kw = dict(
            now=self.now,
            deadline=self.now + timedelta(seconds=30),
            jitter=.5,
        )

    def test_budget_retry_after_and_deadline(self):
        self.assertEqual(
            next_retry(attempts=1, retry_after=None, max_attempts=3, **self.kw),
            self.now + timedelta(seconds=1.5),
        )
        self.assertEqual(
            next_retry(attempts=2, retry_after=10, max_attempts=3, **self.kw),
            self.now + timedelta(seconds=10),
        )
        self.assertIsNone(
            next_retry(attempts=3, retry_after=None, max_attempts=3, **self.kw)
        )
        self.assertIsNone(
            next_retry(attempts=1, retry_after=30, max_attempts=3, **self.kw)
        )

    def test_single_configured_budget_is_honoured_at_every_boundary(self):
        for max_attempts in (2, 3, 4):
            with self.subTest(max_attempts=max_attempts):
                for attempts in range(1, max_attempts):
                    self.assertIsNotNone(
                        next_retry(
                            attempts=attempts,
                            retry_after=None,
                            max_attempts=max_attempts,
                            **self.kw,
                        )
                    )
                self.assertIsNone(
                    next_retry(
                        attempts=max_attempts,
                        retry_after=None,
                        max_attempts=max_attempts,
                        **self.kw,
                    )
                )
        # A larger budget must not stop a third attempt early.
        self.assertIsNotNone(
            next_retry(attempts=3, retry_after=None, max_attempts=4, **self.kw)
        )
        self.assertIsNone(
            next_retry(attempts=4, retry_after=None, max_attempts=4, **self.kw)
        )

if __name__ == '__main__':
    unittest.main()
