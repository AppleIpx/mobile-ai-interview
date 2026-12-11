"""Pure STT retry scheduling policy; persistence and fencing belong to the job layer."""

from datetime import datetime, timedelta


def next_retry(
    *,
    now: datetime,
    deadline: datetime,
    attempts: int,
    retry_after: int | None,
    jitter: float,
    max_attempts: int,
) -> datetime | None:
    """Return the earliest next attempt, or None when its budget is exhausted.

    ``attempts`` counts all physical requests already reserved, including the
    failed request. ``max_attempts`` is the single configured physical budget,
    shared with reservation and recovery; a hard-coded value would diverge from
    ``JOB_MAX_PHYSICAL_ATTEMPTS``. The caller must persist the result under the
    active claim.
    """
    if attempts < 1 or attempts >= max_attempts:
        return None
    if not 0 <= jitter <= 1:
        raise ValueError("jitter must be between 0 and 1")
    if retry_after is not None and (
        isinstance(retry_after, bool)
        or not isinstance(retry_after, int)
        or retry_after < 0
    ):
        raise ValueError("retry_after must be non-negative seconds")
    delay = max((2 ** (attempts - 1)) + jitter, retry_after or 0)
    when = now + timedelta(seconds=delay)
    return when if when < deadline else None
