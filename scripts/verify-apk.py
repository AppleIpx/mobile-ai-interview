#!/usr/bin/env python3
"""Проверка содержимого APK после успешной сборки."""

import base64
import binascii
import io
import re
import subprocess
import sys
import zipfile
from pathlib import PurePosixPath

# Распознаются конкретные форматы, не произвольные секреты.
SECRET_PATTERNS = (
    re.compile(rb"-----BEGIN (?:[A-Z0-9 ]* )?PRIVATE KEY-----"),
    re.compile(rb"openssh-key-v1\x00"),
    re.compile(rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    re.compile(rb"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b"),
    re.compile(rb"\bgithub_pat_[A-Za-z0-9_]{40,}\b"),
    re.compile(rb"\bsk-[A-Za-z0-9_-]{32,}\b"),
    re.compile(rb"\bAIza[0-9A-Za-z_-]{35}\b"),
    re.compile(rb"\bxox[baprs]-[A-Za-z0-9-]{20,}\b"),
    re.compile(
        rb"(?i)(?:api[_-]?key|client[_-]?secret|access[_-]?token|secret[_-]?access[_-]?key|password)[\"']?\s*[=:]\s*[\"']([A-Za-z0-9_./+\-=]{16,})[\"']"
    ),
)


def contains_secret(data: bytes) -> bool:
    if any(pattern.search(data) for pattern in SECRET_PATTERNS):
        return True
    # DER PKCS#1, PKCS#8 и EC: openssl распознаёт контейнер по содержимому.
    if len(data) >= 32 and data[0] == 0x30:
        length_byte = data[1]
        count = length_byte & 0x7F if length_byte & 0x80 else 0
        if count > 4 or len(data) < 2 + count:
            return False
        size = int.from_bytes(data[2 : 2 + count], "big") if count else length_byte
        if size != len(data) - 2 - count:
            return False
        try:
            result = subprocess.run(
                ["openssl", "pkey", "-inform", "DER", "-noout"],
                input=data,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
            return result.returncode == 0
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError("не удалось проверить DER на приватный ключ") from exc
    return False


def certificate_der(data: bytes) -> bytes:
    match = re.fullmatch(
        rb"\s*-----BEGIN CERTIFICATE-----\s+([A-Za-z0-9+/=\s]+)-----END CERTIFICATE-----\s*",
        data,
    )
    if not match:
        raise ValueError(
            "CA должен содержать один PEM-сертификат без посторонних данных"
        )
    try:
        decoded = base64.b64decode(re.sub(rb"\s+", b"", match.group(1)), validate=True)
    except binascii.Error as exc:
        raise ValueError("некорректный Base64 сертификата") from exc
    result = subprocess.run(
        ["openssl", "x509", "-outform", "DER"],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if result.returncode or not result.stdout or decoded != result.stdout:
        raise ValueError("некорректный сертификат CA")
    return decoded


def verify(apk: str, manifest: str, expected_ca: bytes) -> None:
    for flag in ("allowBackup", "fullBackupContent", "usesCleartextTraffic"):
        if not re.search(r"\b" + flag + r"\b[^\n]*\(type 0x12\)0x0(?:\s|$)", manifest):
            raise ValueError(f"{flag} должен быть явно false")
    with zipfile.ZipFile(apk) as outer:
        with zipfile.ZipFile(io.BytesIO(outer.read("assets/app.zip"))) as inner:
            names = inner.namelist()
            if (
                "aiinterview/ca.crt" not in names
                or not inner.read("aiinterview/ca.crt").strip()
            ):
                raise ValueError("CA отсутствует")
            if certificate_der(inner.read("aiinterview/ca.crt")) != certificate_der(
                expected_ca
            ):
                raise ValueError("CA не совпадает с проектным")
            for name in names:
                path = PurePosixPath(name)
                lower = name.lower()
                if any(
                    part in ("tests", "test", "__tests__") for part in path.parts
                ) or path.name.startswith("test_"):
                    raise ValueError(f"тестовый файл в app.zip: {name}")
                if path.name.lower() in (
                    ".env",
                    "credentials.json",
                    "credentials",
                    "service-account.json",
                    "id_rsa",
                    "id_ed25519",
                ) or lower.endswith((".key", ".p12", ".pfx", ".pem")):
                    raise ValueError(f"секретный файл в app.zip: {name}")
                if not name.endswith("/") and contains_secret(inner.read(name)):
                    raise ValueError(f"секрет или приватный ключ в app.zip: {name}")


if __name__ == "__main__":
    try:
        verify(
            sys.argv[1],
            open(sys.argv[2], encoding="utf-8").read(),
            open(sys.argv[3], "rb").read(),
        )
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
        sys.exit(f"FAIL: {exc}")
