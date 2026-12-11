"""Правила отмены и сериализации действий клиента."""

from __future__ import annotations

import asyncio
import time
from functools import wraps


def _single_answer_action(method):
    @wraps(method)
    async def wrapped(self, item, kind, *args):
        if time.monotonic() < self._retry_not_before:
            return
        identity = (item.id, kind)
        if self.actions.peek(f"confirmed-submit:{item.id}:{kind}"):
            self.notify("Предыдущий ответ уже отправлен. Черновик сохранён.")
            return
        if identity in self._answer_inflight:
            return
        self._answer_inflight.add(identity)
        task = asyncio.current_task()
        if task is not None:
            self._answer_tasks.add(task)
        try:
            return await method(self, item, kind, *args)
        finally:
            self._answer_inflight.discard(identity)
            if task is not None:
                self._answer_tasks.discard(task)

    return wrapped


def _audio_serialized(method):
    @wraps(method)
    async def wrapped(self, *args, **kwargs):
        async with self._audio_lock:
            return await method(self, *args, **kwargs)

    return wrapped


def _session_task(method):
    @wraps(method)
    async def wrapped(self, *args, **kwargs):
        task = asyncio.current_task()
        generation = self._session_generation
        if task is not None:
            self._session_tasks[task] = self._session_tasks.get(task, 0) + 1
        try:
            return await method(self, *args, **kwargs)
        except asyncio.CancelledError:
            if (
                generation != self._session_generation
                and task is not None
                and self._session_tasks.get(task) == 1
            ):
                return None
            raise
        finally:
            if task is not None:
                count = self._session_tasks.get(task, 1) - 1
                if count:
                    self._session_tasks[task] = count
                else:
                    self._session_tasks.pop(task, None)

    return wrapped


def _auth_serialized(method):
    @wraps(method)
    async def wrapped(self, *args, **kwargs):
        async with self._auth_lock:
            return await method(self, *args, **kwargs)

    return wrapped
