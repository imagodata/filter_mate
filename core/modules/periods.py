# -*- coding: utf-8 -*-
"""The dates of a field on a short row of bars, and the periods one click chooses; independent of QGIS and Qt.

A date is its ISO text, « 2026-12-17 », that of a date and time cut to its day: what the layers read give, and what
their filters compare.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

DAYS, MONTHS, YEAR = "30d", "12m", "year"
PRESETS = (DAYS, MONTHS, YEAR)
DAY, MONTH, YEARS = "day", "month", "year"
MOST_BARS = 24


def day_of(value: Any) -> Optional[str]:
    """The day of a date or of a date and time as a layer gives it; None for anything else."""
    if not isinstance(value, str) or len(value) < 10:
        return None
    text = value[:10].replace("/", "-")
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def after(day: str) -> str:
    """The day after: what a date and time of ``day`` is before."""
    try:
        return (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    except OverflowError:
        return day


def _shifted(day: date, months: int) -> date:
    """The same day ``months`` later, or the last of a shorter month."""
    number = day.year * 12 + day.month - 1 + months
    year, month = divmod(number, 12)
    for last in (day.day, 30, 29, 28):
        try:
            return date(year, month + 1, last)
        except ValueError:
            continue
    return date(year, month + 1, 28)


def today() -> date:
    return date.today()


def bounds(preset: str, day: date) -> Tuple[Optional[str], Optional[str]]:
    """The first and the last day of a period that ends on ``day``: 30 days with that one, twelve months from the day
    after the same day of last year. None for the whole field."""
    if preset == DAYS:
        return (day - timedelta(days=29)).isoformat(), day.isoformat()
    if preset == MONTHS:
        return (_shifted(day, -12) + timedelta(days=1)).isoformat(), day.isoformat()
    if preset == YEAR:
        return date(day.year, 1, 1).isoformat(), date(day.year, 12, 31).isoformat()
    return None, None


class Spans(NamedTuple):
    """The bars of a field of dates.

    Attributes:
        unit: What a bar holds: a day, a month, a year.
        starts: The first day of each bar.
        first, last: The first and the last day of the field.
    """

    unit: str
    starts: Tuple[str, ...]
    first: str
    last: str


def _start(day: date, unit: str) -> date:
    return day if unit == DAY else day.replace(day=1) if unit == MONTH else date(day.year, 1, 1)


def _before(day: date, unit: str, count: int) -> date:
    if unit == DAY:
        return day - timedelta(days=count)
    return _shifted(day, -count * (12 if unit == YEARS else 1))


def _between(first: date, last: date, unit: str) -> int:
    if unit == DAY:
        return (last - first).days + 1
    years = last.year - first.year
    return (years if unit == YEARS else years * 12 + last.month - first.month) + 1


def spans(values: Sequence[Any]) -> Optional[Spans]:
    """The bars of these dates, ``MOST_BARS`` at most, up to the last one: days, months or years. What is older than
    the first bar is told beside them (``count``); years stand for months when most of the dates are older."""
    days = [day for day in map(day_of, values) if day is not None]
    if not days:
        return None
    first, last = date.fromisoformat(min(days)), date.fromisoformat(max(days))
    unit = next((unit for unit in (DAY, MONTH) if _between(first, last, unit) <= MOST_BARS), "")
    if not unit:
        oldest = _before(_start(last, MONTH), MONTH, MOST_BARS - 1).isoformat()
        unit = MONTH if sum(day >= oldest for day in days) * 2 >= len(days) else YEARS
    count = min(MOST_BARS, _between(_start(first, unit), _start(last, unit), unit))
    end = _start(last, unit)
    return Spans(unit, tuple(_before(end, unit, back).isoformat() for back in range(count - 1, -1, -1)),
                 first.isoformat(), last.isoformat())


def count(found: Spans, values: Sequence[Any]) -> Tuple[List[int], int]:
    """How many of ``values`` each bar holds, and how many are older than the first one."""
    cut = 10 if found.unit == DAY else 7 if found.unit == MONTH else 4
    places = {start[:cut]: index for index, start in enumerate(found.starts)}
    counts, older = [0] * len(found.starts), 0
    for day in map(day_of, values):
        if day is None:
            continue
        index = places.get(day[:cut])
        if index is not None:
            counts[index] += 1
        elif day < found.starts[0]:
            older += 1
    return counts, older


def last_day(found: Spans, index: int) -> str:
    """The last day of a bar."""
    if index + 1 < len(found.starts):
        return (date.fromisoformat(found.starts[index + 1]) - timedelta(days=1)).isoformat()
    start = date.fromisoformat(found.starts[index])
    following = start + timedelta(days=1) if found.unit == DAY else _shifted(
        start, 12 if found.unit == YEARS else 1)
    return (following - timedelta(days=1)).isoformat()


def holds(row: Dict[str, Any], value: Any) -> bool:
    """Whether a date is in the period a widget chose."""
    day = day_of(value)
    return day is not None and (not row.get("low") or day >= row["low"]) and (
        not row.get("high") or day <= row["high"])
