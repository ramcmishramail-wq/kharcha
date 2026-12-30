"""Small helpers for months, which are written ``YYYY-MM`` everywhere."""

from __future__ import annotations

import calendar
from collections.abc import Iterator
from datetime import date


def month_of(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def first_day(month: str) -> date:
    year, number = month.split("-")
    return date(int(year), int(number), 1)


def last_day(month: str) -> date:
    first = first_day(month)
    return first.replace(day=calendar.monthrange(first.year, first.month)[1])


def shift(month: str, by: int) -> str:
    first = first_day(month)
    index = first.year * 12 + first.month - 1 + by
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def add_months(day: date, by: int) -> date:
    """The same day in another month, or that month's last day if it is shorter."""
    end = last_day(shift(month_of(day), by))
    return end.replace(day=min(day.day, end.day))


def month_range(start: str, end: str) -> Iterator[str]:
    """Every month from start to end, both included."""
    current = start
    while current <= end:
        yield current
        current = shift(current, 1)
