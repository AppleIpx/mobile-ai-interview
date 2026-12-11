"""Celery application for background STT/LLM jobs.

Configuration lives in Django settings with the ``CELERY_`` prefix. Tasks are
registered from ``apps.*.tasks`` via autodiscovery; only JSON payloads with job
identifiers are allowed, never user text, tokens or file paths.
"""

from __future__ import annotations

import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("aiinterview")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
