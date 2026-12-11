"""Deadline of the current job: every network call and every long step of the engine ends before it.

Odoo restarts the whole server (threaded mode) or kills the cron worker (multiprocess mode) when a scheduled action
exceeds its time limit. The Odoo layer binds a deadline below that limit; each call waits at most the time left, and
no call starts without a useful time left.

DeadlineReached derives from BaseException, like the cancellations of asyncio: the generic `except Exception` of a
node (which turns an error into an answer) must not swallow it, so that the job reports the question as too slow.
"""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar


class DeadlineReached(BaseException):
    """The time of the job is spent: stop now, the caller reports it."""


_deadline: ContextVar[float | None] = ContextVar('deadline', default=None)


@contextmanager
def bound_deadline(deadline: float | None) -> Iterator[None]:
    """Bind a time.time() deadline for the duration of a job; None keeps the calls unbounded."""
    token = _deadline.set(deadline)
    try:
        yield
    finally:
        _deadline.reset(token)


def time_left() -> float | None:
    """Seconds left before the deadline, None without a deadline."""
    deadline = _deadline.get()
    return None if deadline is None else deadline - time.time()


def call_timeout(default: float, minimum: float, attempts: int = 1) -> float:
    """Timeout of one attempt of a call made `attempts` times at most: the default, cut to share the time left.

    Raises DeadlineReached when less than `minimum` seconds are left: such a call could not end in time.
    """
    left = time_left()
    if left is None:
        return default
    if left < minimum:
        raise DeadlineReached
    return min(default, left / attempts)


def ensure_time_left(minimum: float = 0.0) -> None:
    left = time_left()
    if left is not None and left < minimum:
        raise DeadlineReached
