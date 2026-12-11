"""Переиспользуемые визуальные компоненты и русские подписи."""

from __future__ import annotations

import flet as ft

from ..errors import AppError, NetworkError, RateLimited, TlsError
from ..flows import (
    INTERVIEW_STATE_LABELS,
    TOPIC_STATUS_LABELS,
    counts_text,
    item_state_label,
    level_label,
    mode_label,
)
from ..models import (
    Criterion,
    Evaluation,
    Interview,
    Item,
    Statistics,
    Summary,
)
from ..theme import CARD_RADIUS, CONTROL_HEIGHT, FIELD_RADIUS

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


def card(
    content: ft.Control,
    *,
    key: str | None = None,
    padding: int = 16,
    on_click=None,
    bgcolor: str | None = None,
) -> ft.Container:
    return ft.Container(
        content=content,
        key=key,
        padding=padding,
        border_radius=CARD_RADIUS,
        bgcolor=bgcolor or ft.Colors.SURFACE_CONTAINER,
        border=ft.Border.all(1, ft.Colors.OUTLINE_VARIANT),
        on_click=on_click,
    )


def section_title(text: str, *, key: str | None = None) -> ft.Text:
    return ft.Text(
        text,
        key=key,
        theme_style=ft.TextThemeStyle.TITLE_MEDIUM,
        weight=ft.FontWeight.BOLD,
    )


def muted(text: str, *, key: str | None = None, size: int | None = None) -> ft.Text:
    return ft.Text(
        text,
        key=key,
        size=size,
        color=ft.Colors.ON_SURFACE_VARIANT,
    )


def body(text: str, *, key: str | None = None, selectable: bool = False) -> ft.Text:
    return ft.Text(text, key=key, selectable=selectable, size=15)


def primary_button(
    text: str,
    on_click,
    *,
    key: str | None = None,
    icon=None,
    disabled: bool = False,
    expand: bool = False,
) -> ft.FilledButton:
    return ft.FilledButton(
        text,
        key=key,
        icon=icon,
        disabled=disabled,
        expand=expand,
        height=CONTROL_HEIGHT,
        on_click=on_click,
        style=ft.ButtonStyle(
            shape=ft.RoundedRectangleBorder(radius=FIELD_RADIUS),
        ),
    )


def secondary_button(
    text: str,
    on_click=None,
    *,
    key: str | None = None,
    icon=None,
    disabled: bool = False,
    expand: bool = False,
) -> ft.OutlinedButton:
    return ft.OutlinedButton(
        text,
        key=key,
        icon=icon,
        disabled=disabled,
        expand=expand,
        height=CONTROL_HEIGHT,
        on_click=on_click,
        style=ft.ButtonStyle(
            shape=ft.RoundedRectangleBorder(radius=FIELD_RADIUS),
        ),
    )


def text_button(
    text: str,
    on_click=None,
    *,
    key: str | None = None,
    icon=None,
    disabled: bool = False,
    expand: bool = False,
) -> ft.TextButton:
    return ft.TextButton(
        text,
        key=key,
        icon=icon,
        disabled=disabled,
        expand=expand,
        height=CONTROL_HEIGHT,
        on_click=on_click,
    )


def danger_button(
    text: str,
    on_click=None,
    *,
    key: str | None = None,
    icon=None,
    disabled: bool = False,
    expand: bool = False,
) -> ft.FilledButton:
    return ft.FilledButton(
        text,
        key=key,
        icon=icon,
        disabled=disabled,
        expand=expand,
        height=CONTROL_HEIGHT,
        on_click=on_click,
        bgcolor=ft.Colors.ERROR_CONTAINER,
        color=ft.Colors.ON_ERROR_CONTAINER,
        style=ft.ButtonStyle(
            shape=ft.RoundedRectangleBorder(radius=FIELD_RADIUS),
        ),
    )


def chip(
    text: str,
    *,
    key: str | None = None,
    color: str | None = None,
    bgcolor: str | None = None,
) -> ft.Container:
    return ft.Container(
        key=key,
        content=ft.Text(
            text,
            size=12,
            weight=ft.FontWeight.W_600,
            color=color or ft.Colors.ON_SURFACE,
        ),
        padding=ft.padding.Padding(left=10, right=10, top=5, bottom=5),
        border_radius=999,
        bgcolor=bgcolor
        or ft.Colors.with_opacity(0.10, color or ft.Colors.ON_SURFACE),
    )


def state_chip(state: str) -> ft.Container:
    palette = {
        "active": ft.Colors.PRIMARY,
        "completed": ft.Colors.GREEN,
        "partial": ft.Colors.ORANGE,
        "cancelled": ft.Colors.ERROR,
        "evaluated": ft.Colors.GREEN,
        "skipped": ft.Colors.ON_SURFACE_VARIANT,
        "failed": ft.Colors.ERROR,
        "awaiting_main": ft.Colors.PRIMARY,
        "awaiting_clarification": ft.Colors.PRIMARY,
        "main_processing": ft.Colors.PRIMARY,
        "decision_pending": ft.Colors.PRIMARY,
        "clarification_processing": ft.Colors.PRIMARY,
        "evaluation_pending": ft.Colors.PRIMARY,
    }
    label = INTERVIEW_STATE_LABELS.get(state) or item_state_label(state)
    return chip(label, color=palette.get(state, ft.Colors.ON_SURFACE_VARIANT))


def topic_status_chip(status: str) -> ft.Container:
    color = {
        "weak": ft.Colors.ERROR,
        "ok": ft.Colors.GREEN,
        "insufficient_data": ft.Colors.ON_SURFACE_VARIANT,
    }.get(status, ft.Colors.ON_SURFACE_VARIANT)
    return chip(TOPIC_STATUS_LABELS.get(status, status), color=color)


def form_field(
    label: str,
    *,
    key: str,
    value: str = "",
    password: bool = False,
    multiline: bool = False,
    min_lines: int | None = None,
    max_lines: int | None = None,
    max_length: int | None = None,
    keyboard_type=None,
    on_change=None,
    on_submit=None,
    autofocus: bool = False,
    hint: str | None = None,
    read_only: bool = False,
    counter: str | None = None,
) -> ft.TextField:
    return ft.TextField(
        key=key,
        label=label,
        hint_text=hint,
        value=value,
        password=password,
        can_reveal_password=password,
        multiline=multiline,
        min_lines=min_lines,
        max_lines=max_lines,
        max_length=max_length,
        keyboard_type=keyboard_type,
        on_change=on_change,
        on_submit=on_submit,
        autofocus=autofocus,
        read_only=read_only,
        counter=counter,
        filled=True,
        border_radius=FIELD_RADIUS,
        text_size=15,
        content_padding=14,
        border_color=ft.Colors.OUTLINE,
    )


def error_banner(error: AppError, *, on_retry=None, key: str | None = None) -> ft.Control:
    request_line = (
        ft.Text(
            f"request_id: {error.request_id}",
            size=11,
            selectable=True,
            color=ft.Colors.ON_ERROR_CONTAINER,
        )
        if error.request_id
        else None
    )
    icon = ft.Icons.WIFI_OFF if isinstance(error, NetworkError) else ft.Icons.ERROR_OUTLINE
    controls: list[ft.Control] = [
        ft.Row(
            [
                ft.Icon(icon, color=ft.Colors.ON_ERROR_CONTAINER, size=20),
                ft.Text(
                    str(error),
                    color=ft.Colors.ON_ERROR_CONTAINER,
                    expand=True,
                    size=14,
                ),
            ],
            spacing=8,
        )
    ]
    if request_line is not None:
        controls.append(request_line)
    if isinstance(error, TlsError):
        controls.append(
            ft.Text(
                "Проверьте, что установлен локальный CA проекта и адрес совпадает с сертификатом.",
                size=12,
                color=ft.Colors.ON_ERROR_CONTAINER,
            )
        )
    if isinstance(error, RateLimited) and error.retry_after:
        controls.append(
            ft.Text(
                f"Повторите через {error.retry_after} с.",
                size=12,
                color=ft.Colors.ON_ERROR_CONTAINER,
            )
        )
    if on_retry is not None:
        controls.append(
            ft.TextButton(
                "Повторить",
                icon=ft.Icons.REFRESH,
                on_click=on_retry,
                style=ft.ButtonStyle(color=ft.Colors.ON_ERROR_CONTAINER),
            )
        )
    return ft.Container(
        key=key,
        content=ft.Column(controls, spacing=6),
        padding=14,
        border_radius=CARD_RADIUS,
        bgcolor=ft.Colors.ERROR_CONTAINER,
    )


def offline_banner(on_refresh=None) -> ft.Container:
    return ft.Container(
        key="offline_banner",
        content=ft.Row(
            [
                ft.Icon(ft.Icons.WIFI_OFF, size=20, color=ft.Colors.ON_TERTIARY_CONTAINER),
                ft.Text(
                    "Нет соединения с сервером. Черновик сохранён локально.",
                    size=13,
                    color=ft.Colors.ON_TERTIARY_CONTAINER,
                    expand=True,
                ),
                ft.TextButton(
                    "Проверить",
                    key="offline_retry",
                    on_click=on_refresh,
                    style=ft.ButtonStyle(color=ft.Colors.ON_TERTIARY_CONTAINER),
                ),
            ],
            spacing=8,
        ),
        padding=ft.padding.Padding(left=14, right=6, top=6, bottom=6),
        bgcolor=ft.Colors.TERTIARY_CONTAINER,
    )


def empty_state(
    icon,
    title: str,
    subtitle: str,
    *,
    action=None,
    key: str | None = None,
) -> ft.Container:
    controls: list[ft.Control] = [
        ft.Icon(icon, size=44, color=ft.Colors.ON_SURFACE_VARIANT),
        ft.Text(title, size=18, weight=ft.FontWeight.BOLD, text_align=ft.TextAlign.CENTER),
        ft.Text(
            subtitle,
            size=14,
            color=ft.Colors.ON_SURFACE_VARIANT,
            text_align=ft.TextAlign.CENTER,
        ),
    ]
    if action is not None:
        controls.append(action)
    return ft.Container(
        key=key,
        content=ft.Column(controls, spacing=10, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
        padding=32,
        alignment=ft.Alignment.CENTER,
    )


def loading_view(message: str = "Загрузка…", *, key: str | None = None) -> ft.Container:
    return ft.Container(
        key=key,
        content=ft.Column(
            [
                ft.ProgressRing(width=36, height=36, stroke_width=3),
                ft.Text(message, size=14, color=ft.Colors.ON_SURFACE_VARIANT),
            ],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=14,
        ),
        alignment=ft.Alignment.CENTER,
        padding=40,
    )


def score_badge(score: int, max_score: int = 100, *, key: str | None = None) -> ft.Container:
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


def progress_header(interview: Interview, topic_title: str, *, question_number: int | None = None) -> ft.Control:
    done = sum(
        1 for item in interview.items if item.state in ("evaluated", "skipped")
    )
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


def evaluation_view(evaluation: Evaluation, *, show_reference: bool = True) -> ft.Control:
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
                    ft.Icon(ft.Icons.LIGHTBULB_OUTLINE, size=16, color=ft.Colors.ORANGE),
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
        controls.append(score_badge(summary.score, summary.max_score, key="summary_score"))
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
        ft.Text(item.question, size=13, color=ft.Colors.ON_SURFACE_VARIANT, max_lines=3),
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


def nav_bar(selected_index: int, on_change) -> ft.NavigationBar:
    return ft.NavigationBar(
        selected_index=selected_index,
        on_change=on_change,
        destinations=[
            ft.NavigationBarDestination(icon=ft.Icons.HOME, label="Главная"),
            ft.NavigationBarDestination(icon=ft.Icons.HISTORY, label="История"),
            ft.NavigationBarDestination(icon=ft.Icons.INSIGHTS, label="Статистика"),
            ft.NavigationBarDestination(icon=ft.Icons.PERSON, label="Профиль"),
        ],
    )


def app_bar(title: str, *, on_back=None, actions=None) -> ft.AppBar:
    return ft.AppBar(
        title=ft.Text(title, size=18, weight=ft.FontWeight.W_600),
        center_title=False,
        bgcolor=ft.Colors.SURFACE,
        leading=(
            ft.IconButton(
                ft.Icons.ARROW_BACK,
                key="appbar_back",
                tooltip="Назад",
                on_click=on_back,
            )
            if on_back is not None
            else None
        ),
        actions=actions or [],
    )


def statistics_empty(statistics: Statistics) -> bool:
    return statistics.completed_interviews == 0 and not statistics.topics
