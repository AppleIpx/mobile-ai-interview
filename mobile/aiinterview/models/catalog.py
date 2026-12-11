"""Каталог, темы и индекс названий."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .parsing import _dict, _list


@dataclass(frozen=True)
class Technology:
    id: str
    slug: str
    name: str

    @classmethod
    def from_dict(cls, payload: Any) -> "Technology":
        data = _dict(payload)
        return cls(
            id=str(data.get("id") or ""),
            slug=str(data.get("slug") or ""),
            name=str(data.get("name") or ""),
        )


@dataclass(frozen=True)
class Topic:
    id: str
    slug: str
    name: str
    technology: Technology
    available_count: int = 0

    @classmethod
    def from_dict(cls, payload: Any) -> "Topic":
        data = _dict(payload)
        return cls(
            id=str(data.get("id") or ""),
            slug=str(data.get("slug") or ""),
            name=str(data.get("name") or ""),
            technology=Technology.from_dict(data.get("technology")),
            available_count=int(data.get("available_count") or 0),
        )


@dataclass(frozen=True)
class Specialization:
    id: str
    slug: str
    name: str
    topics: tuple[Topic, ...] = ()

    @classmethod
    def from_dict(cls, payload: Any) -> "Specialization":
        data = _dict(payload)
        return cls(
            id=str(data.get("id") or ""),
            slug=str(data.get("slug") or ""),
            name=str(data.get("name") or ""),
            topics=tuple(Topic.from_dict(item) for item in _list(data.get("topics"))),
        )


@dataclass(frozen=True)
class Catalog:
    specializations: tuple[Specialization, ...] = ()
    levels: tuple[str, ...] = ("junior", "middle", "senior")

    @classmethod
    def from_dict(cls, payload: Any) -> "Catalog":
        data = _dict(payload)
        levels = tuple(str(item) for item in _list(data.get("levels"))) or (
            "junior",
            "middle",
            "senior",
        )
        return cls(
            specializations=tuple(
                Specialization.from_dict(item)
                for item in _list(data.get("specializations"))
            ),
            levels=levels,
        )

    def specialization(self, specialization_id: str) -> Specialization | None:
        return next(
            (item for item in self.specializations if item.id == specialization_id),
            None,
        )

    def topic(self, topic_id: str) -> Topic | None:
        for specialization in self.specializations:
            for topic in specialization.topics:
                if topic.id == topic_id:
                    return topic
        return None

    def topic_name(self, topic_id: str) -> str:
        topic = self.topic(topic_id)
        return topic.name if topic else ""

    def technology_name(self, topic_id: str) -> str:
        topic = self.topic(topic_id)
        return topic.technology.name if topic else ""


@dataclass(frozen=True)
class CatalogIndex:
    """Имена специальностей, тем и технологий из каталогов всех уровней."""

    specializations: dict[str, str] = field(default_factory=dict)
    topics: dict[str, str] = field(default_factory=dict)
    technologies: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_catalogs(cls, catalogs: list[Catalog]) -> "CatalogIndex":
        specializations: dict[str, str] = {}
        topics: dict[str, str] = {}
        technologies: dict[str, str] = {}
        for catalog in catalogs:
            for specialization in catalog.specializations:
                specializations[specialization.id] = specialization.name
                for topic in specialization.topics:
                    topics[topic.id] = topic.name
                    technologies[topic.technology.id] = topic.technology.name
        return cls(
            specializations=specializations,
            topics=topics,
            technologies=technologies,
        )
