"""Dates in the time zone of the requester's Odoo account."""

from datetime import datetime

from engine.core.user_time import bound_timezone, user_datetime, user_today
from engine.erp_data.agent.prompts import build_orm_agent_messages


def test_a_utc_datetime_is_shown_in_the_bound_time_zone_with_its_offset():
    with bound_timezone("America/New_York"):
        assert user_datetime(datetime(2026, 7, 1, 12, 0)) == "2026-07-01 08:00:00-04:00"


def test_an_unknown_time_zone_falls_back_on_utc():
    with bound_timezone("Mars/Olympus"):
        assert user_datetime(datetime(2026, 7, 1, 12, 0)) == "2026-07-01 12:00:00+00:00"


def test_the_date_of_the_day_is_the_one_of_the_user():
    with bound_timezone("Pacific/Kiritimati"):
        messages = build_orm_agent_messages("q")
        expected = f"Date of the day (Pacific/Kiritimati): {user_today().isoformat()}."
    assert expected in [message.content for message in messages]
