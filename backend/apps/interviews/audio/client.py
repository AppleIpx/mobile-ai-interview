"""Internal native STT HTTP transport; retries are scheduled by the caller."""

from __future__ import annotations

import http.client
import json
import os
import stat
import uuid
from pathlib import Path
from urllib.parse import urlsplit


class STTError(Exception):
    def __init__(self, code: str, *, retryable: bool, retry_after: int | None = None):
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.retry_after = retry_after


def transcribe(
    url: str,
    token: str,
    job_id: uuid.UUID,
    path: Path,
    *,
    connect_timeout: float = 5,
    read_timeout: float = 600,
) -> str:
    """One physical attempt. Caller reserves budget and sends only private files."""
    endpoint = urlsplit(url)
    if (
        endpoint.scheme != "http"
        or not endpoint.hostname
        or endpoint.username
        or endpoint.password
        or endpoint.path != "/v1/transcriptions"
        or endpoint.query
        or endpoint.fragment
    ):
        raise ValueError("invalid internal STT URL")
    if not token or "\r" in token or "\n" in token:
        raise ValueError("invalid internal STT token")
    job_id = uuid.UUID(str(job_id))
    boundary = "stt-" + uuid.uuid4().hex
    before = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="job_id"\r\n\r\n{job_id}\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="audio"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode()
    after = f"\r\n--{boundary}--\r\n".encode()
    conn = http.client.HTTPConnection(
        endpoint.hostname, endpoint.port or 80, timeout=connect_timeout
    )
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as audio:
            metadata = os.fstat(audio.fileno())
            if (
                not stat.S_ISREG(metadata.st_mode)
                or not 0 < metadata.st_size <= 20 * 1024 * 1024
            ):
                raise STTError("INVALID_AUDIO", retryable=False)
            size = metadata.st_size
            conn.connect()
            conn.sock.settimeout(read_timeout)
            conn.putrequest("POST", endpoint.path)
            conn.putheader("Authorization", "Bearer " + token)
            conn.putheader("Content-Type", "multipart/form-data; boundary=" + boundary)
            conn.putheader("Content-Length", str(len(before) + size + len(after)))
            conn.endheaders()
            conn.send(before)
            remaining = size
            while remaining:
                chunk = audio.read(min(65536, remaining))
                if not chunk:
                    raise OSError("audio changed during upload")
                conn.send(chunk)
                remaining -= len(chunk)
            conn.send(after)
            response = conn.getresponse()
            if response.status != 200:
                value = response.getheader("Retry-After", "")
                retry_after = (
                    int(value)
                    if value.isascii() and value.isdigit() and len(value) <= 9
                    else None
                )
                if response.status in (401, 403):
                    # Never echo the supplied bearer token or response body.
                    raise STTError("STT_UNAUTHORIZED", retryable=False)
                retryable = response.status >= 500 or response.status == 429
                raise STTError(
                    "STT_UNAVAILABLE" if retryable else "INVALID_AUDIO",
                    retryable=retryable,
                    retry_after=retry_after,
                )
            raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise STTError("STT_INVALID_RESPONSE", retryable=True)
            try:
                result = json.loads(raw)
                if (
                    not isinstance(result, dict)
                    or result.get("job_id") != str(job_id)
                    or not isinstance(result.get("text"), str)
                ):
                    raise ValueError()
                return result["text"]
            except (ValueError, UnicodeError) as exc:
                raise STTError("STT_INVALID_RESPONSE", retryable=True) from exc
    except (OSError, http.client.HTTPException) as exc:
        raise STTError("STT_UNAVAILABLE", retryable=True) from exc
    finally:
        conn.close()
