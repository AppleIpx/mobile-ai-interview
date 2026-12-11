"""Загрузка и валидация production-каталога P3 из YAML.

Каталог лежит в ``content/``: ``catalog.yaml`` описывает специализации,
технологии и темы, а ``questions/<specialization>/<topic>.yaml`` — девять
вопросов на тему (по три junior/middle/senior). Модуль не пишет в БД и не
меняет каталог: его используют management-команды ``validate_catalog`` и
``seed_catalog``.
"""

from __future__ import annotations

import difflib
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml

SPECIALIZATION_SLUGS = ("backend", "frontend", "qa", "devops")
LEVELS = ("junior", "middle", "senior")
CRITERIA_WEIGHTS = {
    "correctness": 40,
    "completeness": 30,
    "principles": 20,
    "terminology": 10,
}
TOPICS_PER_SPECIALIZATION = 11
EXPECTED_LINKS = 44
EXPECTED_UNIQUE_TOPIC_PAIRS = 42
EXPECTED_COMBINATIONS = 132
EXPECTED_QUESTIONS = 396
QUESTIONS_PER_COMBINATION = 3

QUESTION_ID_RE = re.compile(
    r"^q-(?P<spec>[a-z0-9-]+)-(?P<tech>[a-z0-9-]+)-(?P<topic>[a-z0-9-]+)-"
    r"(?P<level>junior|middle|senior)-(?P<num>0[1-9])$"
)
ACCESSED_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class CatalogContentError(Exception):
    """Файлы каталога не удалось прочитать или они структурно некорректны."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


@dataclass
class TopicRef:
    technology_slug: str
    topic_slug: str


@dataclass
class TopicData:
    slug: str
    name: str


@dataclass
class TechnologyData:
    slug: str
    name: str
    topics: list[TopicData] = field(default_factory=list)


@dataclass
class SpecializationData:
    slug: str
    name: str
    topics: list[TopicRef] = field(default_factory=list)


@dataclass
class SourceData:
    title: str
    url: str
    accessed: str


@dataclass
class QuestionData:
    question_id: str
    specialization_slug: str
    technology_slug: str
    topic_slug: str
    level: str
    version: Any
    statement: str
    reference_answer: str
    accepted_alternatives: list[str]
    rubric: dict[str, Any]
    sources: list[SourceData]
    verification_status: str
    verification_method: str
    verification_note: str
    reviewer_evidence: str

    @property
    def verified(self) -> bool:
        return self.verification_status == "verified"

    @property
    def link(self) -> tuple[str, str, str]:
        return (self.specialization_slug, self.technology_slug, self.topic_slug)


@dataclass
class CatalogContent:
    version: Any
    specializations: list[SpecializationData]
    technologies: list[TechnologyData]
    questions: list[QuestionData]
    root: Path | None = None

    def links(self) -> set[tuple[str, str, str]]:
        return {
            (spec.slug, ref.technology_slug, ref.topic_slug)
            for spec in self.specializations
            for ref in spec.topics
        }

    def topic_names(self) -> dict[tuple[str, str], str]:
        return {
            (technology.slug, topic.slug): topic.name
            for technology in self.technologies
            for topic in technology.topics
        }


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


def normalize_statement(text: str) -> str:
    text = text.lower().replace("ё", "е")
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _validate_catalog_structure(content: CatalogContent) -> list[str]:
    errors: list[str] = []
    if content.version != 1:
        errors.append(f"catalog.yaml: version должен быть 1, получено {content.version!r}")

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
                errors.append(f"catalog.yaml: тема технологии {technology.slug} без slug")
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
            errors.append(
                f"catalog.yaml: дубль специализации {specialization.slug}"
            )
        spec_by_slug[specialization.slug] = specialization
        if not specialization.name.strip():
            errors.append(
                f"catalog.yaml: специализация {specialization.slug} без name"
            )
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


def _validate_rubric(question: QuestionData) -> list[str]:
    qid = question.question_id or "<без id>"
    errors: list[str] = []
    rubric = question.rubric
    if not isinstance(rubric, dict):
        return [f"{qid}: rubric должен быть объектом"]
    if rubric.get("max_score") != 100:
        errors.append(f"{qid}: rubric.max_score должен быть 100")
    criteria = rubric.get("criteria")
    if not isinstance(criteria, list) or len(criteria) != 4:
        errors.append(f"{qid}: в rubric должно быть ровно 4 критерия")
        return errors

    seen: dict[str, dict[str, Any]] = {}
    for criterion in criteria:
        if not isinstance(criterion, dict):
            errors.append(f"{qid}: критерий должен быть объектом")
            continue
        criterion_id = criterion.get("id")
        if criterion_id in seen:
            errors.append(f"{qid}: дубль критерия {criterion_id}")
        if not isinstance(criterion_id, str) or not criterion_id:
            errors.append(f"{qid}: у критерия нет id")
            continue
        seen[criterion_id] = criterion
        if not _text(criterion.get("title")).strip():
            errors.append(f"{qid}: у критерия {criterion_id} пустой title")
        weight = criterion.get("weight")
        expected_weight = CRITERIA_WEIGHTS.get(criterion_id)
        if isinstance(weight, bool) or weight != expected_weight:
            errors.append(
                f"{qid}: вес {criterion_id}={weight!r}, ожидалось {expected_weight}"
            )
        levels = criterion.get("levels")
        if not isinstance(levels, dict):
            errors.append(f"{qid}: критерий {criterion_id} без levels")
            continue
        descriptors: list[str] = []
        scores: dict[str, int] = {}
        for level in ("0", "1", "2"):
            entry = levels.get(level)
            if not isinstance(entry, dict):
                errors.append(
                    f"{qid}: критерий {criterion_id} должен содержать уровень {level}"
                )
                continue
            score = entry.get("score")
            if isinstance(score, bool) or not isinstance(score, int):
                errors.append(
                    f"{qid}: критерий {criterion_id}, уровень {level}: score должен быть int"
                )
            else:
                scores[level] = score
            descriptor = _text(entry.get("descriptor")).strip()
            if not descriptor:
                errors.append(
                    f"{qid}: критерий {criterion_id}, уровень {level}: пустой descriptor"
                )
            descriptors.append(descriptor)
        if len(descriptors) == 3 and len(set(descriptors)) != 3:
            errors.append(
                f"{qid}: критерий {criterion_id}: descriptors 0/1/2 не различаются"
            )
        if "0" in scores and scores["0"] != 0:
            errors.append(f"{qid}: критерий {criterion_id}: score уровня 0 должен быть 0")
        if "2" in scores and expected_weight is not None:
            if scores["2"] != expected_weight:
                errors.append(
                    f"{qid}: критерий {criterion_id}: score уровня 2 должен равняться весу"
                )
        if "1" in scores and "2" in scores and scores["1"] > scores["2"]:
            errors.append(
                f"{qid}: критерий {criterion_id}: score уровня 1 больше уровня 2"
            )

    if set(seen) != set(CRITERIA_WEIGHTS):
        errors.append(
            f"{qid}: id критериев {sorted(seen)}, "
            f"ожидалось {sorted(CRITERIA_WEIGHTS)}"
        )
    else:
        total = 0
        for criterion_id in CRITERIA_WEIGHTS:
            levels = seen[criterion_id].get("levels") or {}
            entry = levels.get("2") if isinstance(levels, dict) else None
            score = entry.get("score") if isinstance(entry, dict) else None
            if isinstance(score, int) and not isinstance(score, bool):
                total += score
        if total != 100:
            errors.append(f"{qid}: сумма score уровня 2 = {total}, ожидалось 100")
    return errors


def _validate_question(
    question: QuestionData,
    spec_slugs: set[str],
    topic_names: dict[tuple[str, str], str],
    links: set[tuple[str, str, str]],
) -> list[str]:
    qid = question.question_id or "<без id>"
    errors: list[str] = []
    if not question.question_id:
        errors.append(f"{qid}: отсутствует question_id")
    else:
        match = QUESTION_ID_RE.fullmatch(question.question_id)
        if not match:
            errors.append(f"{qid}: question_id не соответствует шаблону")
        else:
            expected_prefix = (
                f"q-{question.specialization_slug}-{question.technology_slug}-"
                f"{question.topic_slug}-{question.level}-"
            )
            if not question.question_id.startswith(expected_prefix):
                errors.append(f"{qid}: question_id не совпадает с полями вопроса")
            if match.group("num") not in {"01", "02", "03"}:
                errors.append(f"{qid}: номер вопроса должен быть 01..03")

    if question.specialization_slug not in spec_slugs:
        errors.append(
            f"{qid}: неизвестная специализация {question.specialization_slug!r}"
        )
    if question.level not in LEVELS:
        errors.append(f"{qid}: неизвестный уровень {question.level!r}")
    topic_key = (question.technology_slug, question.topic_slug)
    if topic_key not in topic_names:
        errors.append(
            f"{qid}: неизвестная тема {question.technology_slug}/{question.topic_slug}"
        )
    if question.link not in links:
        errors.append(f"{qid}: тема {topic_key} не привязана к {question.specialization_slug}")

    if (
        isinstance(question.version, bool)
        or not isinstance(question.version, int)
        or question.version < 1
    ):
        errors.append(f"{qid}: version должен быть целым >= 1")

    if not 20 <= len(question.statement) <= 600:
        errors.append(f"{qid}: statement длиной {len(question.statement)}, ожидалось 20..600")
    if len(question.reference_answer) < 40:
        errors.append(f"{qid}: reference_answer слишком короткий")
    if not question.accepted_alternatives:
        errors.append(f"{qid}: нужна минимум одна accepted_alternative")
    else:
        for index, alternative in enumerate(question.accepted_alternatives, 1):
            if not isinstance(alternative, str) or not alternative.strip():
                errors.append(f"{qid}: альтернатива #{index} пустая")
    if not question.reviewer_evidence.strip():
        errors.append(f"{qid}: reviewer_evidence пуст")

    if not question.sources:
        errors.append(f"{qid}: нужен минимум один источник")
    for index, source in enumerate(question.sources, 1):
        if not source.title.strip():
            errors.append(f"{qid}: источник #{index} без title")
        parsed = urlparse(source.url)
        if parsed.scheme != "https" or not parsed.netloc:
            errors.append(f"{qid}: источник #{index} должен быть https URL")
        if not ACCESSED_RE.fullmatch(source.accessed):
            errors.append(
                f"{qid}: источник #{index}: accessed должен быть YYYY-MM-DD"
            )

    if question.verification_status not in ("verified", "unverified"):
        errors.append(f"{qid}: verification.status={question.verification_status!r}")
    if not question.verification_method.strip():
        errors.append(f"{qid}: verification.method пуст")
    if question.verification_status == "unverified" and not question.verification_note.strip():
        errors.append(f"{qid}: для unverified нужен verification.note")
    if question.verification_status == "verified" and not question.reviewer_evidence.strip():
        errors.append(f"{qid}: verified-вопрос без reviewer_evidence")

    errors.extend(_validate_rubric(question))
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
        (question.specialization_slug, question.technology_slug, question.topic_slug, question.level)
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
                errors.append(
                    f"{level}: вопросов {by_level[level]}, ожидалось 132"
                )
        if sum(1 for value in combinations.values() if value == 3) != EXPECTED_COMBINATIONS:
            errors.append(
                f"Комбинаций с {QUESTIONS_PER_COMBINATION} вопросами "
                f"{sum(1 for value in combinations.values() if value == 3)}, "
                f"ожидалось {EXPECTED_COMBINATIONS}"
            )
    return errors


def _validate_duplicates(content: CatalogContent) -> list[str]:
    errors: list[str] = []
    ids = Counter(question.question_id for question in content.questions)
    for question_id, count in sorted(ids.items()):
        if count > 1:
            errors.append(f"Дубль question_id: {question_id} ({count})")

    statements = [
        (question.question_id, normalize_statement(question.statement))
        for question in content.questions
        if question.statement
    ]
    for index, (left_id, left) in enumerate(statements):
        for right_id, right in statements[index + 1 :]:
            matcher = difflib.SequenceMatcher(None, left, right)
            # quick_ratio дешевле полного ratio и отсекает заведомо разные
            # формулировки; полное сравнение нужно только у близких пар.
            if matcher.quick_ratio() < 0.9:
                continue
            ratio = matcher.ratio()
            if ratio >= 0.9:
                errors.append(
                    f"Похожие формулировки ({ratio:.2f}): {left_id} и {right_id}"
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
