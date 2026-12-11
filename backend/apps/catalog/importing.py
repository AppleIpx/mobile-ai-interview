"""Идемпотентный импорт production-каталога P3 в PostgreSQL.

Идентичность вопроса определяется детерминированным UUID от стабильного
``question_id``: повторный запуск не создаёт дублей и не меняет PK. Номер
``version`` из каталога — номер ревизии; новая версия создаёт
``QuestionRevision`` и активируется, а изменение содержания без повышения
версии или понижение версии считается ошибкой.

Импорт выполняется в одной транзакции: при любой ошибке частично применённый
каталог откатывается. Исторические ревизии и снимки интервью не удаляются.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from django.db import transaction

from apps.catalog.content import CatalogContent, QuestionData
from apps.catalog.models import (
    Question,
    QuestionRevision,
    Specialization,
    SpecializationTopic,
    Technology,
    Topic,
)

QUESTION_NAMESPACE = uuid.uuid5(
    uuid.NAMESPACE_URL, "https://aiinterview.local/catalog/questions"
)


class CatalogImportError(Exception):
    """Импорт отклонён; транзакция откатана, каталог не изменён."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


@dataclass
class ImportStats:
    specializations: int = 0
    technologies: int = 0
    topics: int = 0
    links: int = 0
    questions_created: int = 0
    revisions_created: int = 0
    revisions_activated: int = 0
    questions_unchanged: int = 0
    sources_backfilled: int = 0
    errors: list[str] = field(default_factory=list)


def question_uuid(question_id: str) -> uuid.UUID:
    """Стабильный PK вопроса: один и тот же ``question_id`` → один UUID."""
    return uuid.uuid5(QUESTION_NAMESPACE, question_id)


def _source_payload(data: QuestionData) -> list[dict[str, str]]:
    return [
        {"title": source.title, "url": source.url, "accessed": source.accessed}
        for source in data.sources
    ]


def _source_set(payload):
    return {
        (source.get("title"), source.get("url"), source.get("accessed"))
        for source in payload
    }


def _sources_match(revision: QuestionRevision, question: QuestionData) -> bool:
    """Sources may be backfilled into a revision that has none yet.

    A non-empty stored list is a content change if it differs from the catalog,
    so it must fail like every other same-version edit.
    """
    stored = list(revision.sources or [])
    if not stored:
        return True
    return _source_set(stored) == _source_set(_source_payload(question))


def _immutable_fields_match(revision: QuestionRevision, question: QuestionData) -> bool:
    """Exact match of every versioned field except ``sources``.

    Used both by idempotent re-import and by historical source backfill: a
    revision is only recognized when its number and immutable content match, so
    sources of a different version can never leak into it.
    """
    return (
        revision.text == question.statement
        and revision.reference_answer == question.reference_answer
        and list(revision.accepted_alternatives or [])
        == list(question.accepted_alternatives)
        and revision.rubric == question.rubric
        and revision.max_score == question.rubric.get("max_score", 100)
        and revision.verified == question.verified
    )


def _source_candidates(contents):
    candidates = {}
    for content in contents:
        for data in content.questions:
            candidates.setdefault(
                (question_uuid(data.question_id), data.version), []
            ).append(data)
    return candidates


def _same_question_identity(question, data):
    return (
        question.specialization.slug == data.specialization_slug
        and question.topic.technology.slug == data.technology_slug
        and question.topic.slug == data.topic_slug
        and question.level == data.level
    )


def _agreed_sources(question, revision, candidates):
    if not revision.verified or revision.sources:
        return None
    if any(
        not _same_question_identity(question, data)
        or not _immutable_fields_match(revision, data)
        for data in candidates
    ):
        return None
    payloads = [_source_payload(data) for data in candidates if data.sources]
    if not payloads or any(
        _source_set(value) != _source_set(payloads[0]) for value in payloads[1:]
    ):
        return None
    return payloads[0]


def _fill_sources_locked(question, revision, candidates):
    sources = _agreed_sources(question, revision, candidates)
    if sources is None:
        return False
    revision.sources = sources
    revision.save(update_fields=["sources"])
    return True


def _revision_matches(revision, data):
    return _immutable_fields_match(revision, data) and _sources_match(revision, data)


def _create_revision(question, data, candidates):
    revision = QuestionRevision(
        question=question,
        revision=data.version,
        text=data.statement,
        reference_answer=data.reference_answer,
        accepted_alternatives=list(data.accepted_alternatives),
        rubric=data.rubric,
        sources=[],
        max_score=data.rubric.get("max_score", 100),
        verified=data.verified,
    )
    revision.sources = (
        (_agreed_sources(question, revision, candidates) or [])
        if data.verified
        else _source_payload(data)
    )
    revision.save(force_insert=True)
    return revision


def import_catalog(
    content: CatalogContent, *history_contents: CatalogContent
) -> ImportStats:
    stats = ImportStats()
    errors = []
    candidates = _source_candidates((content, *history_contents))
    current_questions = {
        question_uuid(data.question_id): data for data in content.questions
    }
    with transaction.atomic():
        spec_by_slug = {}
        for data in sorted(content.specializations, key=lambda x: x.slug):
            spec_by_slug[data.slug], _ = Specialization.objects.update_or_create(
                slug=data.slug, defaults={"name": data.name}
            )
        stats.specializations = len(spec_by_slug)
        tech_by_slug, topic_by_key = {}, {}
        for tech in sorted(content.technologies, key=lambda x: x.slug):
            technology, _ = Technology.objects.update_or_create(
                slug=tech.slug, defaults={"name": tech.name}
            )
            tech_by_slug[tech.slug] = technology
            for data in sorted(tech.topics, key=lambda x: x.slug):
                topic_by_key[(tech.slug, data.slug)], _ = (
                    Topic.objects.update_or_create(
                        technology=technology,
                        slug=data.slug,
                        defaults={"name": data.name},
                    )
                )
        stats.technologies, stats.topics = len(tech_by_slug), len(topic_by_key)
        for data in sorted(content.specializations, key=lambda x: x.slug):
            for ref in sorted(
                data.topics, key=lambda x: (x.technology_slug, x.topic_slug)
            ):
                topic = topic_by_key.get((ref.technology_slug, ref.topic_slug))
                if topic is None:
                    errors.append(
                        f"{data.slug}: тема {ref.technology_slug}/{ref.topic_slug} отсутствует в technologies"
                    )
                    continue
                SpecializationTopic.objects.get_or_create(
                    specialization=spec_by_slug[data.slug], topic=topic
                )
                stats.links += 1
        for identifier in sorted({key[0] for key in candidates}):
            data = current_questions.get(identifier)
            question = (
                Question.objects.select_related("specialization", "topic__technology")
                .select_for_update(of=("self",), no_key=True)
                .filter(pk=identifier)
                .first()
            )
            if data is not None:
                specialization = spec_by_slug.get(data.specialization_slug)
                topic = topic_by_key.get((data.technology_slug, data.topic_slug))
                if specialization is None or topic is None:
                    errors.append(
                        f"{data.question_id}: неизвестная специализация или тема"
                    )
                    continue
                if question is None:
                    question, created = Question.objects.select_for_update(
                        of=("self",), no_key=True
                    ).get_or_create(
                        pk=identifier,
                        defaults={
                            "specialization": specialization,
                            "topic": topic,
                            "level": data.level,
                        },
                    )
                    if created:
                        stats.questions_created += 1
                if not _same_question_identity(question, data):
                    errors.append(
                        f"{data.question_id}: PK уже принадлежит другому вопросу"
                    )
                    continue
            if question is None:
                continue
            revisions = {
                rev.revision: rev
                for rev in QuestionRevision.objects.select_for_update()
                .filter(question=question)
                .order_by("revision", "pk")
            }
            if data is not None:
                max_revision = max(revisions, default=0)
                existing = revisions.get(data.version)
                if data.version < max_revision or (
                    existing is None and data.version <= max_revision
                ):
                    errors.append(
                        f"{data.question_id}: понижение version {data.version} < {max_revision}"
                    )
                    continue
                if existing is not None and not _revision_matches(existing, data):
                    errors.append(
                        f"{data.question_id}: содержание версии {data.version} изменено без повышения version"
                    )
                    continue
                if existing is None:
                    existing = _create_revision(
                        question, data, candidates[(identifier, data.version)]
                    )
                    stats.revisions_created += 1
                else:
                    stats.questions_unchanged += 1
                if data.verified and question.active_revision_id != existing.pk:
                    question.active_revision = existing
                    question.save(update_fields=["active_revision"])
                    stats.revisions_activated += 1
            for version, revision in revisions.items():
                versions = candidates.get((identifier, version))
                if versions and _fill_sources_locked(question, revision, versions):
                    stats.sources_backfilled += 1
        if errors:
            stats.errors = errors
            raise CatalogImportError(errors)
    return stats


def backfill_revision_sources(
    content: CatalogContent, *other_contents: CatalogContent
) -> int:
    candidates = _source_candidates((content, *other_contents))
    filled = 0
    with transaction.atomic():
        for identifier in sorted({key[0] for key in candidates}):
            question = (
                Question.objects.select_related("specialization", "topic__technology")
                .select_for_update(of=("self",), no_key=True)
                .filter(pk=identifier)
                .first()
            )
            if question is None:
                continue
            for revision in (
                QuestionRevision.objects.select_for_update()
                .filter(question=question)
                .order_by("revision", "pk")
            ):
                versions = candidates.get((identifier, revision.revision))
                if versions and _fill_sources_locked(question, revision, versions):
                    filled += 1
    return filled
