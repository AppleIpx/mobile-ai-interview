"""Фабрика LLM-провайдера; тесты подменяют ``LLM_PROVIDER_FACTORY``."""

from __future__ import annotations

from django.conf import settings

from apps.evaluation.llm.config import GigaChatConfig, load_factory_dotted_path


def build_provider():
    """Боевая фабрика: конфигурация из Django settings и адаптер GigaChat."""
    config = GigaChatConfig.from_settings()
    config.validate()
    from apps.evaluation.llm.gigachat import GigaChatProvider

    return GigaChatProvider(config)


def get_provider():
    """Создать провайдера через настроенную dotted-path фабрику."""
    factory = load_factory_dotted_path(settings.LLM_PROVIDER_FACTORY)
    return factory()
