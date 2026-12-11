"""Safe, schema-compatible error payloads for ``Answer.error``.

Codes are restricted to the documented ``Error`` enum; job-level diagnostics
live in ``Job.error_code`` and are never exposed through the API.
"""

from __future__ import annotations

import uuid

AUDIO_UNAVAILABLE = "AUDIO_UNAVAILABLE"


def safe_error(code: str, message: str) -> dict:
    """Build the nested ``{"error": {...}}`` shape required by the contract."""
    return {
        "error": {
            "code": code,
            "message": message,
            "request_id": str(uuid.uuid4()),
        }
    }
