"""Сверка ответа с сервером после прерванного запроса."""

from __future__ import annotations

from dataclasses import replace

from ..errors import (
    ApiError,
    AppError,
)
from ..flows import (
    decide_item_flow,
)
from ..models import (
    Item,
)


async def recover_submitted_answer(app, answer, item, kind: str) -> bool:
    if not app.actions.peek(f"submit:{answer.id}"):
        return False
    current = await app.api.get_answer(answer.id)
    if current.state == "transcript_ready":
        return False
    if current.state != "submitted" or app.current_interview is None:
        raise ApiError("Не удалось подтвердить состояние отправленного ответа")
    fresh = await app.api.get_interview(app.current_interview.id)
    fresh_item = fresh.item(item.id)
    if fresh_item is None:
        raise ApiError("Не удалось подтвердить состояние вопроса")
    app.current_interview = fresh
    app.actions.clear(f"text:{item.id}:{kind}")
    app.actions.clear(f"patch:{answer.id}")
    app.actions.clear(f"submit:{answer.id}")
    app.clear_draft(item.id, kind)
    await app._enter_flow(decide_item_flow(fresh, fresh_item), fresh, fresh_item)
    return True


def _confirm_legacy_answer(app, action: str, item: Item, kind: str, text: str) -> None:
    async def proceed() -> None:
        app.actions.clear(action)
        if item.answer_for(kind) is None:
            await app.submit_text(item, kind, text)
        else:
            await app.submit_transcript(item, kind, text)

    app.confirm(
        "Продолжить с новым текстом?",
        "Исходный текст предыдущей операции недоступен. Сервер проверен; новый черновик сохранён.",
        proceed,
        confirm_label="Продолжить",
    )


async def resolve_changed_answer(app, item: Item, kind: str, text: str):
    """Разрешить прежнюю операцию, сохранив изменённый черновик."""
    create = f"text:{item.id}:{kind}"
    answer = item.answer_for(kind)
    changed_create = app.actions.peek(create) and not app.actions.matches(
        create, text.encode()
    )
    changed_patch = bool(
        answer
        and app.actions.peek(f"patch:{answer.id}")
        and not app.actions.matches(f"patch:{answer.id}", text.encode())
    )
    changed_submit = bool(
        answer
        and app.actions.peek(f"submit:{answer.id}")
        and not app.actions.matches(f"submit:{answer.id}", text.encode())
    )
    if not (changed_create or changed_patch or changed_submit):
        return item, False
    app.save_text_draft(item.id, kind, text)
    if app.current_interview is None:
        raise ApiError("Не удалось подтвердить предыдущий ответ")
    fresh = await app.api.get_interview(app.current_interview.id)
    fresh_item = fresh.item(item.id)
    if fresh_item is None:
        raise ApiError("Не удалось подтвердить состояние вопроса")
    app.current_interview = fresh
    item = fresh_item
    answer = item.answer_for(kind)
    if changed_create:
        old = app.actions.previous_body(create)
        if answer is None:
            if old is None:
                _confirm_legacy_answer(app, create, item, kind, text)
                return item, True
            answer = await app.api.create_text_answer(
                item.id,
                kind,
                old.decode("utf-8"),
                idempotency_key=app.actions.peek(create),
            )
        if answer.state == "transcript_ready" and not app.actions.matches(
            create, (answer.transcript or "").encode()
        ):
            raise ApiError(
                "Состояние предыдущего ответа изменилось. Черновик сохранён."
            )
        app.actions.clear(create)
        item = replace(
            item,
            **(
                {"main_answer": answer}
                if kind == "main"
                else {"clarification_answer": answer}
            ),
        )
    if answer is None:
        raise ApiError("Не удалось подтвердить предыдущий ответ")
    if answer.state == "submitted" and not app.actions.peek(f"submit:{answer.id}"):
        await app._enter_flow(decide_item_flow(fresh, item), fresh, item)
        app.notify("Предыдущий ответ отправлен. Изменённый текст сохранён в черновике.")
        return item, True
    patch = f"patch:{answer.id}"
    submit = f"submit:{answer.id}"
    if app.actions.peek(submit):
        current = await app.api.get_answer(answer.id)
        if current.state == "transcript_ready":
            app.actions.clear(submit)
            answer = current
            item = replace(
                item,
                **(
                    {"main_answer": current}
                    if kind == "main"
                    else {"clarification_answer": current}
                ),
            )
        elif current.state == "submitted":
            app.actions.get(f"confirmed-submit:{item.id}:{kind}")
            app.actions.clear(submit)
            app.actions.clear(patch)
            app.actions.clear(create)
            confirmed_item = replace(
                item,
                **(
                    {"main_answer": current}
                    if kind == "main"
                    else {"clarification_answer": current}
                ),
            )
            app.current_interview = replace(
                fresh,
                items=tuple(
                    confirmed_item if candidate.id == item.id else candidate
                    for candidate in fresh.items
                ),
            )
            try:
                updated = await app.api.get_interview(fresh.id)
                updated_item = updated.item(item.id)
                if (
                    updated_item
                    and updated_item.answer_for(kind)
                    and updated_item.answer_for(kind).state == "submitted"
                ):
                    app.current_interview = updated
                    await app._enter_flow(
                        decide_item_flow(updated, updated_item),
                        updated,
                        updated_item,
                    )
                else:
                    app._start_after_answer(confirmed_item, kind, "evaluation_pending")
            except AppError:
                app._start_after_answer(confirmed_item, kind, "evaluation_pending")
            app.notify(
                "Предыдущий ответ отправлен. Изменённый текст сохранён в черновике."
            )
            return confirmed_item, True
        else:
            raise ApiError("Не удалось подтвердить отправку. Черновик сохранён.")
    if app.actions.peek(patch) and not app.actions.matches(patch, text.encode()):
        current = await app.api.get_answer(answer.id)
        if current.state != "transcript_ready":
            raise ApiError("Предыдущий ответ уже изменил состояние. Черновик сохранён.")
        if not app.actions.matches(patch, (current.transcript or "").encode()):
            old = app.actions.previous_body(patch)
            if old is None:
                _confirm_legacy_answer(app, patch, item, kind, text)
                return item, True
            current = await app.api.patch_answer(
                answer.id,
                old.decode("utf-8"),
                idempotency_key=app.actions.peek(patch),
            )
        app.actions.clear(patch)
        item = replace(
            item,
            **(
                {"main_answer": current}
                if kind == "main"
                else {"clarification_answer": current}
            ),
        )
    return item, False
