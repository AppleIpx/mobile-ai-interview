"""Ход интервью, критерии оценки и итог."""

from __future__ import annotations

import flet as ft

from ...flows import (
    counts_text,
    level_label,
    mode_label,
)
from ...models import (
    Criterion,
    Evaluation,
    Interview,
    Item,
    Summary,
)
from ...theme import CARD_RADIUS
from .feedback import chip, state_chip
from .forms import card, muted, section_title

CRITERION_LABELS = {
    "correctness": "Техническая правильность",
    "completeness": "Полнота",
    "principles": "Принципы",
    "terminology": "Терминология",
}


CRITERION_WEIGHTS = {
    "correctness": 40,
    "completeness": 30,
    "principles": 20,
    "terminology": 10,
}


LEVEL_NAMES = {0: "Неверно", 1: "Частично", 2: "Верно"}


def score_badge(
    score: int, max_score: int = 100, *, key: str | None = None
) -> ft.Container:
    percentage = round(score * 100 / max_score) if max_score else 0
    color = (
        ft.Colors.GREEN
        if percentage >= 70
        else ft.Colors.ORANGE
        if percentage >= 40
        else ft.Colors.ERROR
    )
    return ft.Container(
        key=key,
        content=ft.Column(
            [
                ft.Text(
                    str(score),
                    size=40,
                    weight=ft.FontWeight.BOLD,
                    color=color,
                    text_align=ft.TextAlign.CENTER,
                ),
                ft.Text(
                    f"из {max_score} · {percentage}%",
                    size=13,
                    color=ft.Colors.ON_SURFACE_VARIANT,
                ),
            ],
            spacing=0,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        padding=16,
        border_radius=CARD_RADIUS,
        bgcolor=ft.Colors.with_opacity(0.08, color),
        alignment=ft.Alignment.CENTER,
    )


def progress_header(
    interview: Interview, topic_title: str, *, question_number: int | None = None
) -> ft.Control:
    done = sum(1 for item in interview.items if item.state in ("evaluated", "skipped"))
    total = interview.question_count or len(interview.items)
    progress = done / total if total else 0
    return ft.Column(
        [
            ft.Row(
                [
                    chip(mode_label(interview.mode), key="question_mode"),
                    chip(level_label(interview.level)),
                    chip(topic_title or "Тема"),
                ],
                spacing=6,
                wrap=True,
            ),
            ft.Row(
                [
                    ft.Text(
                        f"Вопрос {question_number if question_number is not None else min(done + 1, total)} из {total}",
                        size=13,
                        weight=ft.FontWeight.W_600,
                        expand=True,
                    ),
                    ft.Text(
                        f"{done} завершено",
                        size=12,
                        color=ft.Colors.ON_SURFACE_VARIANT,
                    ),
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            ),
            ft.ProgressBar(value=progress, height=8, border_radius=4),
        ],
        spacing=8,
    )


def _criterion_row(criterion: Criterion) -> ft.Container:
    weight = CRITERION_WEIGHTS.get(criterion.id, 100)
    value = max(0.0, min(1.0, criterion.points / weight if weight else 0))
    return ft.Container(
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text(
                            CRITERION_LABELS.get(criterion.id, criterion.id),
                            size=14,
                            weight=ft.FontWeight.W_600,
                            expand=True,
                        ),
                        chip(
                            f"{LEVEL_NAMES.get(criterion.level, criterion.level)} · "
                            f"{criterion.points}/{weight}",
                            color=ft.Colors.PRIMARY,
                        ),
                    ],
                    spacing=8,
                ),
                ft.ProgressBar(value=value, height=6, border_radius=3),
                ft.Text(
                    criterion.evidence or "Пояснение не указано.",
                    size=12,
                    color=ft.Colors.ON_SURFACE_VARIANT,
                ),
            ],
            spacing=6,
        ),
        padding=10,
        border_radius=12,
        bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.ON_SURFACE),
    )


def evaluation_view(
    evaluation: Evaluation, *, show_reference: bool = True
) -> ft.Control:
    controls: list[ft.Control] = [
        ft.Row(
            [
                score_badge(evaluation.score, evaluation.max_score),
                ft.Column(
                    [
                        ft.Text("Оценка ответа", size=16, weight=ft.FontWeight.BOLD),
                        muted(
                            "Балл рассчитан backend по четырём критериям; "
                            "эталон взят из сохранённого вопроса."
                        ),
                    ],
                    spacing=4,
                    expand=True,
                ),
            ],
            spacing=12,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        section_title("Критерии"),
    ]
    controls.extend(_criterion_row(criterion) for criterion in evaluation.criteria)

    if evaluation.errors:
        controls.append(section_title("Ошибки"))
        for mistake in evaluation.errors:
            controls.append(
                card(
                    ft.Column(
                        [
                            ft.Text(
                                mistake.issue,
                                size=14,
                                weight=ft.FontWeight.W_600,
                                color=ft.Colors.ERROR,
                            ),
                            ft.Text(mistake.explanation, size=13),
                        ],
                        spacing=4,
                    ),
                    padding=12,
                )
            )

    if evaluation.strengths:
        controls.append(section_title("Сильные стороны"))
        controls.extend(
            ft.Row(
                [
                    ft.Icon(ft.Icons.CHECK, size=16, color=ft.Colors.GREEN),
                    ft.Text(text, size=13, expand=True),
                ],
                spacing=6,
            )
            for text in evaluation.strengths
        )

    if evaluation.recommendations:
        controls.append(section_title("Рекомендации"))
        controls.extend(
            ft.Row(
                [
                    ft.Icon(
                        ft.Icons.LIGHTBULB_OUTLINE, size=16, color=ft.Colors.ORANGE
                    ),
                    ft.Text(text, size=13, expand=True),
                ],
                spacing=6,
            )
            for text in evaluation.recommendations
        )

    if show_reference and evaluation.reference_answer:
        controls.append(
            ft.ExpansionTile(
                title=ft.Text("Эталонный ответ", size=14, weight=ft.FontWeight.W_600),
                controls=[
                    ft.Container(
                        content=ft.Text(
                            evaluation.reference_answer, size=13, selectable=True
                        ),
                        padding=12,
                    )
                ],
            )
        )
    if show_reference and evaluation.alternative_answers:
        controls.append(
            ft.ExpansionTile(
                title=ft.Text(
                    "Принимаемые альтернативы", size=14, weight=ft.FontWeight.W_600
                ),
                controls=[
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text(item, size=13, selectable=True)
                                for item in evaluation.alternative_answers
                            ],
                            spacing=8,
                        ),
                        padding=12,
                    )
                ],
            )
        )
    return ft.Column(controls, spacing=12)


def summary_view(summary: Summary, state: str) -> ft.Control:
    controls: list[ft.Control] = []
    if state == "cancelled":
        controls.append(
            card(
                ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Icon(ft.Icons.CANCEL, color=ft.Colors.ERROR),
                                ft.Text(
                                    "Сессия отменена",
                                    size=16,
                                    weight=ft.FontWeight.BOLD,
                                ),
                            ],
                            spacing=8,
                        ),
                        muted("Нет оценённых ответов, поэтому статистика не создана."),
                    ],
                    spacing=6,
                )
            )
        )
    else:
        controls.append(
            score_badge(summary.score, summary.max_score, key="summary_score")
        )
        if state == "partial":
            controls.append(
                chip(
                    "Частичный результат",
                    color=ft.Colors.ORANGE,
                )
            )
    controls.append(muted(counts_text(summary), key="summary_counts"))
    return ft.Column(controls, spacing=12)


def item_row(item: Item, *, show_evaluation: bool = False) -> ft.Control:
    controls: list[ft.Control] = [
        ft.Row(
            [
                ft.Text(
                    f"Вопрос {item.ordinal}",
                    size=14,
                    weight=ft.FontWeight.W_600,
                    expand=True,
                ),
                state_chip(item.state),
            ]
        ),
        ft.Text(
            item.question, size=13, color=ft.Colors.ON_SURFACE_VARIANT, max_lines=3
        ),
    ]
    if show_evaluation and item.evaluation is not None:
        controls.append(
            ft.Text(
                f"Балл: {item.evaluation.score}/100",
                size=14,
                weight=ft.FontWeight.BOLD,
            )
        )
        controls.append(evaluation_view(item.evaluation, show_reference=True))
    # Без bgcolor: ExpansionTile/ListTile внутри цветного DecoratedBox
    # вызывает debug-assertion Flutter о невидимых ink splashes.
    return ft.Container(
        content=ft.Column(controls, spacing=8),
        padding=12,
        border_radius=12,
        border=ft.Border.all(1, ft.Colors.OUTLINE_VARIANT),
    )
