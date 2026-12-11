"""Операции аккаунта, разделяемые API и конкурентными тестами."""

from __future__ import annotations

from apps.accounts.models import AccountDeletion, User
from apps.interviews.services import cancel_pending_work_for_user


def deactivate_account(user: User, now) -> AccountDeletion:
    """Атомарно начинает удаление уже заблокированного пользователя.

    Вызывающий код обязан держать ``SELECT ... FOR UPDATE`` на User. Порядок
    дальнейших блокировок задаёт ``cancel_pending_work_for_user``.
    """
    deletion, _created = AccountDeletion.objects.get_or_create(user=user)
    cancel_pending_work_for_user(user, now)
    user.is_active = False
    user.save(update_fields=["is_active"])
    return deletion
