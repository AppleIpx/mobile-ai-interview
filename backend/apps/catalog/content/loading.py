"""Чтение YAML и построение каталога."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from .schema import (
    CatalogContent,
    CatalogContentError,
    QuestionData,
    SourceData,
    SpecializationData,
    TechnologyData,
    TopicData,
    TopicRef,
)


def _text(value: Any) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else str(value)


def _read_yaml(path: Path, errors: list[str]) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        errors.append(f"{path}: не удалось прочитать YAML: {exc}")
        return None


def _build_source(raw: Any) -> SourceData:
    if not isinstance(raw, dict):
        return SourceData("", "", "")
    return SourceData(
        title=_text(raw.get("title")),
        url=_text(raw.get("url")),
        accessed=_text(raw.get("accessed")),
    )


def _build_question(raw: dict[str, Any]) -> QuestionData:
    verification = raw.get("verification")
    if not isinstance(verification, dict):
        verification = {}
    alternatives = raw.get("accepted_alternatives")
    if not isinstance(alternatives, list):
        alternatives = []
    rubric = raw.get("rubric")
    if not isinstance(rubric, dict):
        rubric = {}
    sources = raw.get("sources")
    if not isinstance(sources, list):
        sources = []
    return QuestionData(
        question_id=_text(raw.get("question_id")),
        specialization_slug=_text(raw.get("specialization_slug")),
        technology_slug=_text(raw.get("technology_slug")),
        topic_slug=_text(raw.get("topic_slug")),
        level=_text(raw.get("level")),
        version=raw.get("version"),
        statement=_text(raw.get("statement")),
        reference_answer=_text(raw.get("reference_answer")),
        accepted_alternatives=[_text(item) for item in alternatives],
        rubric=rubric,
        sources=[_build_source(source) for source in sources],
        verification_status=_text(verification.get("status")),
        verification_method=_text(verification.get("method")),
        verification_note=_text(verification.get("note")),
        reviewer_evidence=_text(raw.get("reviewer_evidence")),
    )


def load_catalog_content(root: str | Path) -> CatalogContent:
    """Читает ``catalog.yaml`` и все файлы вопросов, не проверяя семантику.

    Ошибки чтения, отсутствующая тема или несовпадение заголовка файла с
    каталогом поднимают :class:`CatalogContentError`. Семантическая проверка
    выполняется отдельно :func:`validate_catalog_content`.
    """
    root = Path(root)
    errors: list[str] = []
    catalog_path = root / "catalog.yaml"
    if not catalog_path.is_file():
        raise CatalogContentError([f"нет файла каталога {catalog_path}"])

    raw = _read_yaml(catalog_path, errors)
    if not isinstance(raw, dict):
        errors.append(f"{catalog_path}: ожидался объект верхнего уровня")
        raise CatalogContentError(errors)

    technologies: list[TechnologyData] = []
    topic_names: dict[tuple[str, str], str] = {}
    for technology_raw in raw.get("technologies") or []:
        if not isinstance(technology_raw, dict):
            errors.append(f"{catalog_path}: технология должна быть объектом")
            continue
        technology = TechnologyData(
            slug=_text(technology_raw.get("slug")),
            name=_text(technology_raw.get("name")),
        )
        for topic_raw in technology_raw.get("topics") or []:
            if not isinstance(topic_raw, dict):
                errors.append(
                    f"{catalog_path}: тема технологии {technology.slug} должна быть объектом"
                )
                continue
            topic = TopicData(
                slug=_text(topic_raw.get("slug")),
                name=_text(topic_raw.get("name")),
            )
            technology.topics.append(topic)
            if technology.slug and topic.slug:
                topic_names[(technology.slug, topic.slug)] = topic.name
        technologies.append(technology)

    specializations: list[SpecializationData] = []
    for spec_raw in raw.get("specializations") or []:
        if not isinstance(spec_raw, dict):
            errors.append(f"{catalog_path}: специализация должна быть объектом")
            continue
        specialization = SpecializationData(
            slug=_text(spec_raw.get("slug")),
            name=_text(spec_raw.get("name")),
        )
        for ref_raw in spec_raw.get("topics") or []:
            if not isinstance(ref_raw, dict):
                errors.append(
                    f"{catalog_path}: ссылка темы специализации {specialization.slug} "
                    "должна быть объектом"
                )
                continue
            specialization.topics.append(
                TopicRef(
                    technology_slug=_text(ref_raw.get("technology_slug")),
                    topic_slug=_text(ref_raw.get("topic_slug")),
                )
            )
        specializations.append(specialization)

    questions: list[QuestionData] = []
    for path in sorted((root / "questions").glob("*/*.yaml")):
        data = _read_yaml(path, errors)
        if not isinstance(data, dict):
            errors.append(f"{path}: ожидался объект верхнего уровня")
            continue
        header = {
            "specialization_slug": _text(data.get("specialization_slug")),
            "technology_slug": _text(data.get("technology_slug")),
            "topic_slug": _text(data.get("topic_slug")),
            "topic_name": _text(data.get("topic_name")),
        }
        expected_name = topic_names.get(
            (header["technology_slug"], header["topic_slug"])
        )
        if expected_name is None:
            errors.append(
                f"{path}: тема {header['technology_slug']}/{header['topic_slug']} "
                "отсутствует в catalog.yaml"
            )
        elif header["topic_name"] != expected_name:
            errors.append(
                f"{path}: topic_name={header['topic_name']!r}, "
                f"в каталоге {expected_name!r}"
            )
        raw_questions = data.get("questions")
        if not isinstance(raw_questions, list) or not raw_questions:
            errors.append(f"{path}: нет списка questions")
            continue
        for raw_question in raw_questions:
            if not isinstance(raw_question, dict):
                errors.append(f"{path}: вопрос должен быть объектом")
                continue
            question = _build_question(raw_question)
            for field_name in (
                "specialization_slug",
                "technology_slug",
                "topic_slug",
            ):
                value = getattr(question, field_name)
                if value and value != header[field_name]:
                    errors.append(
                        f"{question.question_id or path.name}: {field_name}={value!r} "
                        f"не совпадает с заголовком файла {header[field_name]!r}"
                    )
            questions.append(question)

    if errors:
        raise CatalogContentError(errors)
    return CatalogContent(
        version=raw.get("version"),
        specializations=specializations,
        technologies=technologies,
        questions=questions,
        root=root,
    )
