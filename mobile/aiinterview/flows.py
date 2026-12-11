"""Чистая логика переходов между экранами и подписи состояний."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .models import Catalog, Interview, Item, Summary

TERMINAL_ITEM_STATES = {"evaluated", "skipped"}
PROCESSING_ITEM_STATES = {
    "main_processing",
    "decision_pending",
    "clarification_processing",
    "evaluation_pending",
}
ANSWER_PROCESSING_STATES = {"transcribing", "submitted"}

ITEM_STATE_LABELS = {
    "awaiting_main": "Ожидает ответа",
    "main_processing": "Распознаём аудио",
    "decision_pending": "Проверяем уточнение",
    "awaiting_clarification": "Нужно уточнение",
    "clarification_processing": "Распознаём уточнение",
    "evaluation_pending": "Оцениваем ответ",
    "evaluated": "Оценён",
    "skipped": "Пропущен",
    "failed": "Ошибка обработки",
}

INTERVIEW_STATE_LABELS = {
    "active": "Активна",
    "completed": "Завершена",
    "partial": "Частичный результат",
    "cancelled": "Отменена",
}

MODE_LABELS = {"training": "Тренировка", "interview": "Собеседование"}
LEVEL_LABELS = {"junior": "Junior", "middle": "Middle", "senior": "Senior"}

TOPIC_STATUS_LABELS = {
    "weak": "Слабая тема",
    "ok": "В норме",
    "insufficient_data": "Недостаточно данных",
}

PROCESSING_MESSAGES = {
    "main_processing": "Распознаём аудио…",
    "decision_pending": "Проверяем, нужно ли уточнение…",
    "clarification_processing": "Распознаём уточняющий ответ…",
    "evaluation_pending": "Оцениваем ответ…",
}


def mode_label(mode: str) -> str:
    return MODE_LABELS.get(mode, mode)


def level_label(level: str) -> str:
    return LEVEL_LABELS.get(level, level)


def item_state_label(state: str) -> str:
    return ITEM_STATE_LABELS.get(state, state)


def interview_state_label(state: str) -> str:
    return INTERVIEW_STATE_LABELS.get(state, state)


def processing_message(item_state: str) -> str:
    return PROCESSING_MESSAGES.get(item_state, "Обрабатываем ответ…")


def format_percentage(value: float | None) -> str:
    if value is None:
        return "—"
    rounded = round(value, 1)
    if rounded == int(rounded):
        return f"{int(rounded)}%"
    return f"{rounded:.1f}%"


def format_datetime(value: datetime | None) -> str:
    if value is None:
        return "—"
    try:
        return value.strftime("%d.%m.%Y %H:%M")
    except (AttributeError, ValueError):
        return "—"


@dataclass(frozen=True)
class Flow:
    route: str
    kind: str = "main"
    expect: str = "result"
    message: str = ""


def decide_item_flow(interview: Interview, item: Item) -> Flow:
    """Определяет экран для текущего item по сохранённому состоянию сервера."""

    if interview.state != "active":
        return Flow("summary")
    state = item.state
    if state == "failed":
        return Flow(
            "processing",
            expect="result",
            message="Обработка не удалась. Проверьте соединение и повторите.",
        )
    if state == "main_processing":
        return Flow("processing", expect="transcript", message=processing_message(state))
    if state == "clarification_processing":
        return Flow(
            "processing",
            kind="clarification",
            expect="transcript",
            message=processing_message(state),
        )
    if state in ("decision_pending", "evaluation_pending"):
        return Flow("processing", expect="result", message=processing_message(state))
    if state == "awaiting_clarification":
        answer = item.clarification_answer
        if answer is not None:
            if answer.state == "transcript_ready" and answer.input_type == "audio":
                return Flow("transcript", kind="clarification")
            if answer.state in ANSWER_PROCESSING_STATES:
                return Flow(
                    "processing",
                    kind="clarification",
                    expect="transcript"
                    if answer.state == "transcribing"
                    else "result",
                    message=processing_message(state),
                )
            if answer.state == "failed":
                return Flow(
                    "processing",
                    kind="clarification",
                    expect="result",
                    message="Не удалось обработать уточнение. Повторите.",
                )
        return Flow("clarification", kind="clarification")
    if state == "awaiting_main":
        answer = item.main_answer
        if answer is not None:
            if answer.state == "transcript_ready" and answer.input_type == "audio":
                return Flow("transcript", kind="main")
            if answer.state == "transcript_ready" and answer.input_type == "text":
                return Flow("question", kind="main")
            if answer.state == "transcribing":
                return Flow("processing", expect="transcript", message="Распознаём аудио…")
            if answer.state == "failed":
                return Flow(
                    "processing",
                    expect="result",
                    message="Не удалось обработать ответ. Повторите.",
                )
            if answer.state == "submitted":
                return Flow(
                    "processing", expect="result", message="Обрабатываем ответ…"
                )
        return Flow("question", kind="main")
    # evaluated/skipped не бывают текущими, но переход должен быть безопасным.
    return next_flow(interview)


def next_flow(interview: Interview) -> Flow:
    """Экран после завершения текущего вопроса."""

    if interview.state != "active":
        return Flow("summary")
    item = interview.current_item()
    if item is None:
        return Flow("summary")
    return decide_item_flow(interview, item)


def setup_available_count(
    catalog: Catalog | None, specialization_id: str | None, topic_ids: list[str]
) -> int:
    if catalog is None or not specialization_id:
        return 0
    specialization = catalog.specialization(specialization_id)
    if specialization is None:
        return 0
    by_id = {topic.id: topic for topic in specialization.topics}
    return sum(
        by_id[topic_id].available_count
        for topic_id in topic_ids
        if topic_id in by_id
    )


def validate_setup(
    *,
    mode: str,
    specialization_id: str | None,
    level: str | None,
    topic_ids: list[str],
    question_count: int,
    available_count: int,
) -> str | None:
    """Возвращает текст ошибки или None. Не уменьшает количество молча."""

    if mode not in ("training", "interview"):
        return "Выберите режим"
    if not specialization_id:
        return "Выберите специальность"
    if level not in ("junior", "middle", "senior"):
        return "Выберите уровень"
    if not topic_ids:
        return "Выберите тему"
    if mode == "training" and len(topic_ids) != 1:
        return "Для тренировки выберите ровно одну тему"
    if not 1 <= question_count <= 20:
        return "Количество вопросов должно быть от 1 до 20"
    if available_count <= 0:
        return "По выбранным темам нет доступных вопросов"
    if question_count > available_count:
        return (
            f"Недостаточно вопросов: доступно {available_count}. "
            "Уменьшите количество или выберите другие темы."
        )
    return None


def counts_text(summary: Summary) -> str:
    return (
        f"Оценено: {summary.evaluated_count} · Пропущено: {summary.skipped_count} · "
        f"Ошибок: {summary.failed_count} · Без ответа: {summary.unanswered_count}"
    )


def progress_counts(interview: Interview) -> tuple[int, int]:
    total = interview.question_count or len(interview.items)
    done = sum(
        1 for item in interview.items if item.state in TERMINAL_ITEM_STATES
    )
    return done, total


def topic_names(interview: Interview, catalog: Catalog | None) -> list[str]:
    if catalog is None:
        return []
    return [catalog.topic_name(topic_id) for topic_id in interview.topic_ids]
