"""Unit tests for the chart data (GET /calculations/stats/daily): filling in
the days and checking the time zone name. No database needed."""

from datetime import date

import pytest
from pydantic import TypeAdapter, ValidationError

from app.operations.stats import fill_days
from app.schemas import DailyStats, TimeZoneName

pytestmark = pytest.mark.unit


# ----- fill_days ---------------------------------------------------------------


def test_fill_days_lists_every_day_oldest_first():
    daily = fill_days({}, date(2026, 12, 12), 7)

    assert [entry.day for entry in daily] == [date(2026, 12, d) for d in range(6, 13)]
    assert all(entry.count == 0 for entry in daily)


def test_fill_days_puts_counts_on_their_days():
    counts = {date(2026, 12, 10): 3, date(2026, 12, 12): 1}

    daily = fill_days(counts, date(2026, 12, 12), 3)

    assert [(entry.day.day, entry.count) for entry in daily] == [(10, 3), (11, 0), (12, 1)]


def test_fill_days_ignores_days_outside_the_range():
    counts = {date(2026, 12, 1): 9, date(2026, 12, 13): 9, date(2026, 12, 12): 2}

    daily = fill_days(counts, date(2026, 12, 12), 2)

    assert [entry.count for entry in daily] == [0, 2]


def test_fill_days_crosses_month_and_year_ends():
    daily = fill_days({}, date(2027, 1, 2), 4)

    assert [entry.day for entry in daily] == [
        date(2026, 12, 30), date(2026, 12, 31), date(2027, 1, 1), date(2027, 1, 2),
    ]


def test_fill_days_handles_a_leap_day():
    daily = fill_days({date(2028, 2, 29): 1}, date(2028, 3, 1), 2)

    assert [(entry.day, entry.count) for entry in daily] == [
        (date(2028, 2, 29), 1), (date(2028, 3, 1), 0),
    ]


def test_one_day_is_just_today():
    daily = fill_days({date(2026, 12, 12): 4}, date(2026, 12, 12), 1)

    assert [(entry.day, entry.count) for entry in daily] == [(date(2026, 12, 12), 4)]


def test_daily_stats_serializes_days_as_iso_dates():
    stats = DailyStats(days=1, timezone="UTC", total=4,
                       daily=fill_days({date(2026, 12, 12): 4}, date(2026, 12, 12), 1))

    assert stats.model_dump(mode="json")["daily"] == [{"day": "2026-12-12", "count": 4}]


# ----- Time zone names ---------------------------------------------------------

timezone_name = TypeAdapter(TimeZoneName)


@pytest.mark.parametrize(
    "name", ["UTC", "America/New_York", "Asia/Kolkata", "Europe/London", "Etc/GMT+12"]
)
def test_real_time_zones_are_accepted(name):
    assert timezone_name.validate_python(name) == name


@pytest.mark.parametrize(
    "name",
    [
        "",
        "Mars/Olympus_Mons",
        "america/new_york",                 # names are case-sensitive
        "localtime",                        # a file on some systems, not a zone name
        "posixrules",                       # likewise (Debian /usr/share/zoneinfo)
        "../../etc/passwd",
        "UTC'; DROP TABLE users; --",
    ],
)
def test_unknown_time_zones_are_rejected(name):
    with pytest.raises(ValidationError, match="unknown time zone"):
        timezone_name.validate_python(name)
