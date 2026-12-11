"""Схема файлов каталога и ограничения учебного набора."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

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
