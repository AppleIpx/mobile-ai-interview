"""Django project package. Exposes the Celery app for ``celery -A config``.

The import is defensive so that lightweight tooling without Celery installed
(e.g. syntax/primitive test runs) can still import ``config``. The worker image
always installs Celery through the project dependencies.
"""

from __future__ import annotations

try:  # pragma: no cover - exercised only when Celery is installed
    from .celery import app as celery_app
except ImportError:  # pragma: no cover - local lightweight environments
    celery_app = None

__all__ = ("celery_app",)
