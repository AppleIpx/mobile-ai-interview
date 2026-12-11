"""Настройка новой сессии: режим, специальность, уровень, темы, количество."""

from __future__ import annotations

import flet as ft

from ...errors import ValidationError
from ...flows import level_label
from ...theme import CONTROL_HEIGHT
from .. import components as ui


def _mode_control(app) -> ft.Control:
    def _changed(event) -> None:
        selected = event.control.selected
        if selected:
            app.set_setup_mode(selected[0])

    return ft.SegmentedButton(
        key="setup_mode",
        segments=[
            ft.Segment("training", label="Тренировка", icon=ft.Icons.SCHOOL),
            ft.Segment("interview", label="Собеседование", icon=ft.Icons.WORK),
        ],
        selected=[app.setup.mode],
        on_change=_changed,
    )


def _level_control(app) -> ft.Control:
    def _changed(event) -> None:
        selected = event.control.selected
        if selected:
            app.page.run_task(app.set_setup_level, selected[0])

    return ft.SegmentedButton(
        key="setup_level",
        segments=[
            ft.Segment("junior", label=level_label("junior")),
            ft.Segment("middle", label=level_label("middle")),
            ft.Segment("senior", label=level_label("senior")),
        ],
        selected=[app.setup.level],
        on_change=_changed,
    )


def _specialization_control(app) -> ft.Control:
    catalog = app.setup.catalog
    options = (
        [
            ft.DropdownOption(key=item.id, text=item.name)
            for item in catalog.specializations
        ]
        if catalog is not None
        else []
    )

    def _selected(event) -> None:
        value = event.control.value
        if value:
            app.set_setup_specialization(value)

    return ft.Dropdown(
        key="setup_specialization",
        label="Специальность",
        options=options,
        value=app.setup.specialization_id,
        on_select=_selected,
        filled=True,
        border_radius=14,
    )


def _topics_control(app) -> list[ft.Control]:
    catalog = app.setup.catalog
    if catalog is None or not app.setup.specialization_id:
        return [ui.muted("Сначала выберите специальность.", size=13)]
    specialization = catalog.specialization(app.setup.specialization_id)
    if specialization is None or not specialization.topics:
        return [
            ui.empty_state(ft.Icons.INBOX, "Нет тем", "Для этого уровня пока нет тем.")
        ]

    if app.setup.mode == "training":
        radios = [
            ft.Radio(
                key=f"setup_topic_option_{index + 1}",
                value=topic.id,
                label=f"{topic.name} · {topic.available_count} вопр.",
            )
            for index, topic in enumerate(specialization.topics)
        ]
        return [
            ft.RadioGroup(
                key="setup_topic_radio",
                value=(app.setup.topic_ids[0] if app.setup.topic_ids else None),
                content=ft.Column(radios, spacing=4),
                on_change=lambda e: (
                    app.toggle_setup_topic(e.control.value) if e.control.value else None
                ),
            )
        ]

    return [
        ft.Checkbox(
            key=f"setup_topic_option_{index + 1}",
            value=topic.id in app.setup.topic_ids,
            label=f"{topic.name} · {topic.available_count} вопр.",
            on_change=lambda e, topic_id=topic.id: app.toggle_setup_topic(topic_id),
        )
        for index, topic in enumerate(specialization.topics)
    ]


def _count_control(app) -> ft.Control:
    def _minus(event=None) -> None:
        app.set_setup_count(app.setup.question_count - 1)

    def _plus(event=None) -> None:
        app.set_setup_count(app.setup.question_count + 1)

    return ft.Row(
        [
            ft.IconButton(
                ft.Icons.REMOVE,
                key="setup_count_minus",
                tooltip="Меньше вопросов",
                on_click=_minus,
                disabled=app.setup.question_count <= 1,
            ),
            ft.Container(
                content=ft.Text(
                    str(app.setup.question_count),
                    size=22,
                    weight=ft.FontWeight.BOLD,
                ),
                width=64,
                height=CONTROL_HEIGHT,
                alignment=ft.Alignment.CENTER,
                border_radius=12,
                bgcolor=ft.Colors.with_opacity(0.06, ft.Colors.PRIMARY),
            ),
            ft.IconButton(
                ft.Icons.ADD,
                key="setup_count_plus",
                tooltip="Больше вопросов",
                on_click=_plus,
                disabled=app.setup.question_count >= 20,
            ),
        ],
        alignment=ft.MainAxisAlignment.CENTER,
        spacing=8,
    )


def _availability_block(app) -> list[ft.Control]:
    if not app.setup.topic_ids:
        return []
    available = app.setup.available_count
    selected = app.setup.question_count
    controls: list[ft.Control] = [
        ui.muted(f"Доступно вопросов по выбранным темам: {available}", size=12)
    ]
    if available <= 0:
        controls.append(
            ui.error_banner(
                ValidationError("По выбранным темам нет доступных вопросов."),
                key="setup_no_questions",
            )
        )
    elif selected > available:
        controls.append(
            ft.Container(
                content=ft.Text(
                    f"Недостаточно вопросов: выбрано {selected}, доступно {available}. "
                    "Уменьшите количество или добавьте темы.",
                    size=13,
                    color=ft.Colors.ON_ERROR_CONTAINER,
                ),
                padding=12,
                border_radius=12,
                bgcolor=ft.Colors.ERROR_CONTAINER,
                key="setup_shortage",
            )
        )
    return controls


def setup_screen(app) -> ft.Control:
    state = app.setup
    controls: list[ft.Control] = [
        ui.section_title("Режим", key="setup_mode_title"),
        _mode_control(app),
        ui.muted(
            "Тренировка: одна тема и немедленная оценка. Собеседование: "
            "одна или несколько тем, оценка скрыта до завершения.",
            size=12,
        ),
        ui.section_title("Уровень"),
        _level_control(app),
    ]
    if state.loading:
        controls.append(ui.loading_view("Загружаем каталог…", key="setup_loading"))
        return ft.Column(controls, spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)
    if state.catalog is None:
        controls.append(
            ui.empty_state(
                ft.Icons.CLOUD_OFF,
                "Каталог недоступен",
                state.error or "Проверьте соединение и повторите.",
                action=ui.primary_button(
                    "Повторить",
                    lambda _e: app.page.run_task(app.load_setup_catalog),
                    key="setup_retry",
                ),
            )
        )
        return ft.Column(controls, spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)
    if not state.catalog.specializations:
        controls.append(
            ui.empty_state(
                ft.Icons.INBOX,
                "Каталог пуст",
                "Для этого уровня нет доступных специальностей.",
            )
        )
        return ft.Column(controls, spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)

    controls.extend(
        [
            _specialization_control(app),
            ui.section_title("Темы"),
            *(_topics_control(app)),
        ]
    )

    validation = app.setup_validation_error()
    if state.error and state.error != validation:
        controls.append(
            ft.Container(
                content=ft.Text(state.error, size=13, color=ft.Colors.ERROR),
                padding=12,
                key="setup_error",
            )
        )

    if state.conflict:
        controls.append(
            ui.card(
                ft.Column(
                    [
                        ft.Text(
                            "У вас уже есть активная сессия",
                            size=15,
                            weight=ft.FontWeight.BOLD,
                        ),
                        ui.muted(
                            "Можно продолжить её или вернуться на главную. "
                            "Новая сессия не создаётся.",
                            size=12,
                        ),
                        ft.Column(
                            [
                                ui.primary_button(
                                    "Продолжить активную",
                                    lambda _e: app.continue_active_from_conflict(),
                                    key="setup_continue_active",
                                ),
                                ui.text_button(
                                    "Закрыть",
                                    lambda _e: (
                                        setattr(state, "conflict", False)
                                        or app.refresh()
                                    ),
                                    key="setup_conflict_close",
                                ),
                            ],
                            spacing=6,
                        ),
                    ],
                    spacing=10,
                ),
                key="setup_conflict",
            )
        )

    footer: list[ft.Control] = [
        ui.section_title("Количество вопросов"),
        _count_control(app),
        ui.muted("От 1 до 20. Количество не уменьшается автоматически.", size=11),
        *_availability_block(app),
    ]
    if validation:
        footer.append(ui.muted(validation, key="setup_validation", size=12))
    footer.append(
        ui.primary_button(
            "Начать",
            lambda _e: app.page.run_task(app.create_interview_from_setup),
            key="setup_submit",
            icon=ft.Icons.PLAY_ARROW,
            disabled=validation is not None,
        )
    )
    # Кнопка старта закреплена снизу: длинный список тем не уводит CTA за экран.
    return ft.Column(
        [
            ft.Column(controls, spacing=12, scroll=ft.ScrollMode.AUTO, expand=True),
            ft.Container(
                content=ft.Column(footer, spacing=6),
                padding=ft.padding.Padding(left=0, right=0, top=8, bottom=0),
            ),
        ],
        spacing=0,
        expand=True,
    )
