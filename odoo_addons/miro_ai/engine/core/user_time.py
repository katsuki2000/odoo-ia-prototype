"""Time zone of the requester: the datetimes Odoo stores in UTC and the date of the day are given in it."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

logger = logging.getLogger(__name__)

_timezone: ContextVar[str | None] = ContextVar('timezone', default=None)


@contextmanager
def bound_timezone(name: str | None) -> Iterator[None]:
    """Bind the time zone of the requester's Odoo account (Indian/Antananarivo...) for the duration of a question."""
    token = _timezone.set(name)
    try:
        yield
    finally:
        _timezone.reset(token)


def user_timezone() -> str | None:
    return _timezone.get()


def _zone():
    name = _timezone.get()
    if not name:
        return timezone.utc
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        logger.warning("Unknown time zone %r: UTC is used", name)
        return timezone.utc


def user_datetime(value: datetime) -> str:
    """A naive UTC datetime of Odoo, in the requester's time zone with its offset."""
    return value.replace(tzinfo=timezone.utc).astimezone(_zone()).isoformat(sep=' ')


def user_today() -> date:
    return datetime.now(_zone()).date()
