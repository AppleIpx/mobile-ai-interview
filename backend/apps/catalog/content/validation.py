"""Проверка структуры и покрытия каталога."""

from __future__ import annotations

from collections import Counter

from .questions import _validate_duplicates, _validate_question
from .schema import (
    EXPECTED_COMBINATIONS,
    EXPECTED_LINKS,
    EXPECTED_QUESTIONS,
    EXPECTED_UNIQUE_TOPIC_PAIRS,
    LEVELS,
    QUESTIONS_PER_COMBINATION,
    SPECIALIZATION_SLUGS,
    TOPICS_PER_SPECIALIZATION,
    CatalogContent,
    SpecializationData,
    TechnologyData,
)


def _validate_catalog_structure(content: CatalogContent) -> list[str]:
    errors: list[str] = []
    if content.version != 1:
        errors.append(
            f"catalog.yaml: version должен быть 1, получено {content.version!r}"
        )

    technology_by_slug: dict[str, TechnologyData] = {}
    topic_names: dict[tuple[str, str], str] = {}
    for technology in content.technologies:
        if not technology.slug:
            errors.append("catalog.yaml: технология без slug")
            continue
        if technology.slug in technology_by_slug:
            errors.append(f"catalog.yaml: дубль технологии {technology.slug}")
        technology_by_slug[technology.slug] = technology
        if not technology.name.strip():
            errors.append(f"catalog.yaml: технология {technology.slug} без name")
        for topic in technology.topics:
            if not topic.slug:
                errors.append(
                    f"catalog.yaml: тема технологии {technology.slug} без slug"
                )
                continue
            key = (technology.slug, topic.slug)
            if key in topic_names:
                errors.append(
                    f"catalog.yaml: дубль темы {technology.slug}/{topic.slug}"
                )
            if not topic.name.strip():
                errors.append(
                    f"catalog.yaml: тема {technology.slug}/{topic.slug} без name"
                )
            topic_names[key] = topic.name

    spec_by_slug: dict[str, SpecializationData] = {}
    links: set[tuple[str, str, str]] = set()
    for specialization in content.specializations:
        if not specialization.slug:
            errors.append("catalog.yaml: специализация без slug")
            continue
        if specialization.slug in spec_by_slug:
            errors.append(f"catalog.yaml: дубль специализации {specialization.slug}")
        spec_by_slug[specialization.slug] = specialization
        if not specialization.name.strip():
            errors.append(f"catalog.yaml: специализация {specialization.slug} без name")
        seen_refs: set[tuple[str, str]] = set()
        for ref in specialization.topics:
            key = (ref.technology_slug, ref.topic_slug)
            if key not in topic_names:
                errors.append(
                    f"catalog.yaml: {specialization.slug} ссылается на неизвестную "
                    f"тему {key}"
                )
            if key in seen_refs:
                errors.append(
                    f"catalog.yaml: {specialization.slug} дублирует тему {key}"
                )
            seen_refs.add(key)
            links.add((specialization.slug, ref.technology_slug, ref.topic_slug))
        if len(seen_refs) != TOPICS_PER_SPECIALIZATION:
            errors.append(
                f"catalog.yaml: у {specialization.slug} тем {len(seen_refs)}, "
                f"ожидалось {TOPICS_PER_SPECIALIZATION}"
            )

    if set(spec_by_slug) != set(SPECIALIZATION_SLUGS):
        errors.append(
            "catalog.yaml: специализации "
            f"{sorted(spec_by_slug)}, ожидалось {sorted(SPECIALIZATION_SLUGS)}"
        )
    unique_pairs = {
        (technology_slug, topic_slug) for _spec, technology_slug, topic_slug in links
    }
    if len(links) != EXPECTED_LINKS:
        errors.append(
            f"catalog.yaml: связей специализация/тема {len(links)}, "
            f"ожидалось {EXPECTED_LINKS}"
        )
    if len(unique_pairs) != EXPECTED_UNIQUE_TOPIC_PAIRS:
        errors.append(
            f"catalog.yaml: уникальных пар technology/topic {len(unique_pairs)}, "
            f"ожидалось {EXPECTED_UNIQUE_TOPIC_PAIRS}"
        )
    if len(topic_names) != len(unique_pairs):
        errors.append(
            f"catalog.yaml: тем в technologies {len(topic_names)}, "
            f"а используются {len(unique_pairs)}"
        )
    return errors


def _validate_coverage(
    content: CatalogContent, *, require_verified: bool, require_full_coverage: bool
) -> list[str]:
    errors: list[str] = []
    if not require_full_coverage:
        return errors

    counted = [
        question
        for question in content.questions
        if not require_verified or question.verified
    ]
    combinations: Counter[tuple[str, str, str, str]] = Counter(
        (
            question.specialization_slug,
            question.technology_slug,
            question.topic_slug,
            question.level,
        )
        for question in counted
    )
    for specialization_slug, technology_slug, topic_slug in sorted(content.links()):
        for level in LEVELS:
            count = combinations[
                (specialization_slug, technology_slug, topic_slug, level)
            ]
            if count != QUESTIONS_PER_COMBINATION:
                errors.append(
                    f"Покрытие {specialization_slug}/{technology_slug}/{topic_slug}/"
                    f"{level}: {count}, ожидалось {QUESTIONS_PER_COMBINATION}"
                )

    total = len(content.questions)
    if total != EXPECTED_QUESTIONS:
        errors.append(f"Всего вопросов {total}, ожидалось {EXPECTED_QUESTIONS}")
    if require_verified:
        verified = sum(1 for question in content.questions if question.verified)
        if verified != EXPECTED_QUESTIONS:
            errors.append(
                f"Проверенных verified-вопросов {verified}, ожидалось {EXPECTED_QUESTIONS}"
            )

    if total == EXPECTED_QUESTIONS:
        by_specialization = Counter(
            question.specialization_slug for question in content.questions
        )
        for specialization_slug in SPECIALIZATION_SLUGS:
            if by_specialization[specialization_slug] != 99:
                errors.append(
                    f"{specialization_slug}: вопросов {by_specialization[specialization_slug]}, "
                    "ожидалось 99"
                )
        by_level = Counter(question.level for question in content.questions)
        for level in LEVELS:
            if by_level[level] != 132:
                errors.append(f"{level}: вопросов {by_level[level]}, ожидалось 132")
        if (
            sum(1 for value in combinations.values() if value == 3)
            != EXPECTED_COMBINATIONS
        ):
            errors.append(
                f"Комбинаций с {QUESTIONS_PER_COMBINATION} вопросами "
                f"{sum(1 for value in combinations.values() if value == 3)}, "
                f"ожидалось {EXPECTED_COMBINATIONS}"
            )
    return errors


def validate_catalog_content(
    content: CatalogContent,
    *,
    require_verified: bool = True,
    require_full_coverage: bool = True,
    check_duplicates: bool = True,
) -> list[str]:
    """Проверяет схему вопросов, покрытие и отсутствие дублей.

    ``require_verified`` требует 396 verified-вопросов, ``require_full_coverage``
    — полную матрицу 44×3×3. Для точечных unit-тестов проверки можно отключить.
    Возвращает список ошибок; пустой список означает, что каталог корректен.
    """
    errors: list[str] = []
    errors.extend(_validate_catalog_structure(content))

    spec_slugs = {spec.slug for spec in content.specializations}
    topic_names = content.topic_names()
    links = content.links()
    for question in content.questions:
        errors.extend(_validate_question(question, spec_slugs, topic_names, links))

    errors.extend(
        _validate_coverage(
            content,
            require_verified=require_verified,
            require_full_coverage=require_full_coverage,
        )
    )
    if check_duplicates:
        errors.extend(_validate_duplicates(content))
    return errors
