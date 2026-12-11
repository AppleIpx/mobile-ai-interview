from __future__ import annotations

from pathlib import Path

import pytest

from aiinterview.config import (
    DEFAULT_ANDROID_URL,
    DEFAULT_DESKTOP_URL,
    ConfigError,
    api_base_url,
    ca_candidates,
    default_base_url,
    health_url,
    normalize_base_url,
    resolve_ca_bundle,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://10.0.2.2:18766", "https://10.0.2.2:18766"),
        (" https://10.0.2.2:18766/ ", "https://10.0.2.2:18766"),
        ("https://localhost", "https://localhost"),
        ("https://[::1]:18766", "https://[::1]:18766"),
    ],
)
def test_normalize_base_url_accepts_https(raw: str, expected: str) -> None:
    assert normalize_base_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "http://localhost:18766",
        "ftp://localhost",
        "localhost:18766",
        "https://",
        "https://user:pass@localhost:18766",
        "https://localhost:18766/api",
        "https://localhost:18766?x=1",
        "https://localhost:70000",
        "https://local host:18766",
        "https://[::1",
    ],
)
def test_normalize_base_url_rejects_invalid(raw: str) -> None:
    with pytest.raises(ConfigError):
        normalize_base_url(raw)


def test_defaults_by_platform() -> None:
    assert default_base_url(True) == DEFAULT_ANDROID_URL
    assert default_base_url(False) == DEFAULT_DESKTOP_URL


def test_api_and_health_urls() -> None:
    assert api_base_url("https://localhost:18766/") == "https://localhost:18766/api/v1"
    assert health_url("https://localhost:18766") == "https://localhost:18766/health/live"


def test_ca_candidates_priority(tmp_path: Path) -> None:
    override = tmp_path / "custom-ca.crt"
    candidates = ca_candidates(env={"AIINTERVIEW_CA_BUNDLE": str(override)}, cwd=tmp_path)
    assert candidates[0] == override


def test_resolve_ca_bundle_from_override(tmp_path: Path) -> None:
    ca = tmp_path / "ca.crt"
    ca.write_text("PUBLIC CERT")
    assert resolve_ca_bundle(env={"AIINTERVIEW_CA_BUNDLE": str(ca)}, cwd=tmp_path) == str(ca)


def test_resolve_ca_bundle_missing_has_actionable_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import aiinterview.config as config

    monkeypatch.setattr(
        config, "ca_candidates", lambda **_: [tmp_path / "nope.crt"]
    )
    with pytest.raises(ConfigError) as exc:
        resolve_ca_bundle(env={}, cwd=tmp_path)
    assert "./scripts/setup" in str(exc.value)
