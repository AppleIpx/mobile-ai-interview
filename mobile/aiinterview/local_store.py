"""Приватное локальное хранилище: настройки, черновики и аудиофайлы.

Все записи атомарные (временный файл + ``os.replace``), файлы создаются с
правами 0600, каталоги — 0700. Токены и пароли здесь не хранятся.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_AUDIO_MAX_AGE_SECONDS = 24 * 60 * 60


@dataclass
class Settings:
    backend_url: str | None = None
    theme: str = "system"
    accepted_consent_version: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "backend_url": self.backend_url,
            "theme": self.theme,
            "accepted_consent_version": self.accepted_consent_version,
        }

    @classmethod
    def from_dict(cls, payload: Any) -> "Settings":
        data = payload if isinstance(payload, dict) else {}
        theme = data.get("theme")
        version = data.get("accepted_consent_version")
        return cls(
            backend_url=data.get("backend_url") or None,
            theme=theme if theme in ("light", "dark", "system") else "system",
            accepted_consent_version=str(version) if version else None,
        )


@dataclass
class Draft:
    text: str = ""
    audio_path: str | None = None
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "audio_path": self.audio_path,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, payload: Any) -> "Draft":
        data = payload if isinstance(payload, dict) else {}
        return cls(
            text=str(data.get("text") or ""),
            audio_path=data.get("audio_path") or None,
            updated_at=float(data.get("updated_at") or 0.0),
        )


class LocalStore:
    """Каталог приложения с настройками, черновиками и локальным аудио."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.settings_path = self.root / "settings.json"
        self.drafts_dir = self.root / "drafts"
        self.audio_dir = self.root / "audio"
        self.settings = Settings()

    # --- lifecycle -----------------------------------------------------
    def initialize(self) -> None:
        for path in (self.root, self.drafts_dir, self.audio_dir):
            path.mkdir(parents=True, exist_ok=True, mode=0o700)
            try:
                os.chmod(path, 0o700)
            except OSError:
                pass
        self.settings = self._load_settings()
        self.cleanup_stale_audio()
        self.prune_missing_audio_refs()

    def _load_settings(self) -> Settings:
        payload = self._read_json(self.settings_path)
        return Settings.from_dict(payload)

    def save_settings(self) -> None:
        self._atomic_write(self.settings_path, self.settings.to_dict())

    # --- atomic io -----------------------------------------------------
    @staticmethod
    def _read_json(path: Path) -> Any:
        try:
            with open(path, encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None

    def _atomic_write(self, path: Path, payload: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        handle = tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            delete=False,
        )
        temp_path = Path(handle.name)
        try:
            os.chmod(temp_path, 0o600)
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.replace(temp_path, path)
        finally:
            try:
                handle.close()
            except Exception:  # noqa: BLE001
                pass
            if temp_path.exists():
                temp_path.unlink(missing_ok=True)

    # --- drafts --------------------------------------------------------
    @staticmethod
    def _draft_key(key: str) -> str:
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", key)[:80]
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
        return f"{safe}-{digest}"

    def _draft_path(self, key: str) -> Path:
        return self.drafts_dir / f"{self._draft_key(key)}.json"

    def load_draft(self, key: str) -> Draft | None:
        payload = self._read_json(self._draft_path(key))
        if payload is None:
            return None
        return Draft.from_dict(payload)

    def save_draft(self, key: str, draft: Draft) -> None:
        draft.updated_at = time.time()
        self._atomic_write(self._draft_path(key), draft.to_dict())

    def save_text_draft(self, key: str, text: str) -> None:
        draft = self.load_draft(key) or Draft()
        draft.text = text
        self.save_draft(key, draft)

    def save_audio_draft(self, key: str, audio_path: str) -> None:
        draft = self.load_draft(key) or Draft()
        draft.audio_path = audio_path
        self.save_draft(key, draft)

    def clear_audio_draft(self, key: str) -> Draft:
        draft = self.load_draft(key) or Draft()
        draft.audio_path = None
        if draft.text:
            self.save_draft(key, draft)
        else:
            self._draft_path(key).unlink(missing_ok=True)
        return draft

    def clear_draft(self, key: str) -> None:
        self._draft_path(key).unlink(missing_ok=True)

    def prune_missing_audio_refs(self) -> None:
        for path in self.drafts_dir.glob("*.json"):
            draft = Draft.from_dict(self._read_json(path))
            if draft.audio_path and not Path(draft.audio_path).is_file():
                draft.audio_path = None
                if draft.text:
                    self._atomic_write(path, draft.to_dict())
                else:
                    path.unlink(missing_ok=True)

    # --- audio files ---------------------------------------------------
    def new_audio_path(self, suffix: str = ".wav") -> str:
        extension = suffix if suffix.startswith(".") else f".{suffix}"
        name = f"{uuid.uuid4().hex}{extension.lower()}"
        return str(self.audio_dir / name)

    def delete_audio(self, path: str | None) -> bool:
        if not path:
            return False
        candidate = Path(path).resolve()
        try:
            candidate.relative_to(self.audio_dir.resolve())
        except (ValueError, OSError):
            return False
        try:
            candidate.unlink()
            return True
        except FileNotFoundError:
            return False
        except OSError:
            return False

    def cleanup_stale_audio(
        self, max_age_seconds: int = DEFAULT_AUDIO_MAX_AGE_SECONDS
    ) -> int:
        cutoff = time.time() - max_age_seconds
        referenced = {
            Path(draft.audio_path).resolve()
            for path in self.drafts_dir.glob("*.json")
            if (draft := Draft.from_dict(self._read_json(path))).audio_path
        }
        removed = 0
        for path in self.audio_dir.glob("*"):
            if not path.is_file() or path.resolve() in referenced:
                continue
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                continue
        return removed

    def audio_files(self) -> list[Path]:
        return sorted(path for path in self.audio_dir.glob("*") if path.is_file())

    def clear_all_drafts(self) -> None:
        for path in self.drafts_dir.glob("*"):
            if path.is_file():
                path.unlink(missing_ok=True)

    def clear_all_audio(self) -> None:
        for path in self.audio_dir.glob("*"):
            if path.is_file():
                path.unlink(missing_ok=True)
