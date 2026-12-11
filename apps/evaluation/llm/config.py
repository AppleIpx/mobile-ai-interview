"""Конфигурация GigaChat и обязательный TLS-контекст.

Модуль не зависит от Django в ``from_env``, чтобы live-скрипты P5 могли
использовать тот же код без settings. Секреты не логируются и не попадают в
``repr``.
"""

from __future__ import annotations

import os
import ssl
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path

import certifi

from apps.evaluation.llm.errors import LLMConfigError

DEFAULT_BASE_URL = "https://api.giga.chat/v1"
DEFAULT_AUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
DEFAULT_CA_RELATIVE = Path("certs") / "russian_trusted_root_ca.pem"


@dataclass(frozen=True)
class GigaChatConfig:
    credentials: str = field(repr=False)
    scope: str = "GIGACHAT_API_PERS"
    model: str = "GigaChat-3-Ultra"
    base_url: str = DEFAULT_BASE_URL
    auth_url: str = DEFAULT_AUTH_URL
    ca_bundle: str = ""
    timeout_seconds: float = 30
    token_expiry_buffer_seconds: int = 30
    max_generation_attempts: int = 3
    max_oauth_attempts: int = 2
    max_schema_retries: int = 1
    max_retry_after_seconds: int = 30
    max_prompt_chars: int = 24000
    max_output_tokens: int = 1200

    @classmethod
    def from_settings(cls) -> "GigaChatConfig":
        """Собрать конфигурацию из Django settings."""
        from django.conf import settings as django_settings

        return cls(
            credentials=django_settings.GIGACHAT_CREDENTIALS,
            scope=django_settings.GIGACHAT_SCOPE,
            model=django_settings.GIGACHAT_MODEL,
            base_url=django_settings.GIGACHAT_BASE_URL,
            auth_url=django_settings.GIGACHAT_AUTH_URL,
            ca_bundle=str(django_settings.GIGACHAT_CA_BUNDLE),
            timeout_seconds=float(django_settings.GIGACHAT_TIMEOUT_SECONDS),
            token_expiry_buffer_seconds=int(
                django_settings.GIGACHAT_TOKEN_EXPIRY_BUFFER_SECONDS
            ),
            max_generation_attempts=int(django_settings.LLM_MAX_GENERATION_ATTEMPTS),
            max_oauth_attempts=int(django_settings.LLM_MAX_OAUTH_ATTEMPTS),
            max_schema_retries=int(django_settings.LLM_MAX_SCHEMA_RETRIES),
            max_retry_after_seconds=int(django_settings.LLM_MAX_RETRY_AFTER_SECONDS),
            max_prompt_chars=int(django_settings.LLM_MAX_PROMPT_CHARS),
            max_output_tokens=int(django_settings.LLM_MAX_OUTPUT_TOKENS),
        )

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "GigaChatConfig":
        """Собрать конфигурацию из переменных окружения без Django."""
        env = os.environ if environ is None else environ

        def value(name: str, default: str) -> str:
            return env.get(name, default) or default

        def number(name: str, default: int) -> int:
            raw = env.get(name)
            try:
                return int(raw) if raw not in (None, "") else default
            except (TypeError, ValueError) as exc:
                raise LLMConfigError(
                    f"Некорректное числовое значение {name}"
                ) from exc

        base_dir = Path(
            env.get("DJANGO_BASE_DIR")
            or Path(__file__).resolve().parents[3]
        )
        default_ca = str(base_dir / DEFAULT_CA_RELATIVE)
        return cls(
            credentials=env.get("GIGACHAT_CREDENTIALS", ""),
            scope=value("GIGACHAT_SCOPE", "GIGACHAT_API_PERS"),
            model=value("GIGACHAT_MODEL", "GigaChat-3-Ultra"),
            base_url=value("GIGACHAT_BASE_URL", DEFAULT_BASE_URL),
            auth_url=value("GIGACHAT_AUTH_URL", DEFAULT_AUTH_URL),
            ca_bundle=value("GIGACHAT_CA_BUNDLE", default_ca),
            timeout_seconds=float(number("GIGACHAT_TIMEOUT_SECONDS", 30)),
            token_expiry_buffer_seconds=number(
                "GIGACHAT_TOKEN_EXPIRY_BUFFER_SECONDS", 30
            ),
            max_generation_attempts=number("LLM_MAX_GENERATION_ATTEMPTS", 3),
            max_oauth_attempts=number("LLM_MAX_OAUTH_ATTEMPTS", 2),
            max_schema_retries=number("LLM_MAX_SCHEMA_RETRIES", 1),
            max_retry_after_seconds=number("LLM_MAX_RETRY_AFTER_SECONDS", 30),
            max_prompt_chars=number("LLM_MAX_PROMPT_CHARS", 24000),
            max_output_tokens=number("LLM_MAX_OUTPUT_TOKENS", 1200),
        )

    def validate(self) -> None:
        """Проверить обязательные значения и наличие CA до сетевого вызова."""
        if not self.credentials or not self.credentials.strip():
            raise LLMConfigError("GigaChat credentials не настроены")
        if not self.model.strip():
            raise LLMConfigError("Модель GigaChat не настроена")
        if not self.ca_bundle or not Path(self.ca_bundle).is_file():
            raise LLMConfigError("CA bundle GigaChat не найден")

    def ssl_context(self) -> ssl.SSLContext:
        """Системный certifi + официальный CA; проверка TLS и имени включена."""
        self.validate()
        context = ssl.create_default_context(cafile=certifi.where())
        context.load_verify_locations(cafile=self.ca_bundle)
        context.check_hostname = True
        context.verify_mode = ssl.CERT_REQUIRED
        return context

    @property
    def credentials_fingerprint(self) -> str:
        """SHA-256 credentials для ключа кеша; сам секрет не раскрывается."""
        import hashlib

        return hashlib.sha256(self.credentials.encode("utf-8")).hexdigest()


def load_factory_dotted_path(path: str):
    """Импортировать фабрику провайдера по dotted path."""
    module_name, _, attribute = path.rpartition(".")
    if not module_name or not attribute:
        raise LLMConfigError("Некорректный LLM_PROVIDER_FACTORY")
    try:
        module = import_module(module_name)
        factory = getattr(module, attribute)
    except (ImportError, AttributeError) as exc:
        raise LLMConfigError("Фабрика LLM-провайдера недоступна") from exc
    if not callable(factory):
        raise LLMConfigError("Фабрика LLM-провайдера не вызываема")
    return factory
