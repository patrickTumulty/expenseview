import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

Frequency = Literal["monthly", "biweekly", "weekly", "yearly", "once"]

MONTHLY_EQUIVALENT_FACTOR: dict[str, float] = {
    "monthly": 1.0,
    "biweekly": 26 / 12,
    "weekly": 52 / 12,
    "yearly": 1 / 12,
    "once": 0.0,
}


@dataclass(frozen=True)
class Schedule:
    frequency: Frequency
    due_day: int | None = None
    anchor_date: date | None = None


def clamped_date(year: int, month: int, day: int) -> date:
    """A bill due on the 31st falls on the last day of shorter months."""
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day, last_day))


def _months_between(start: date, end: date):
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        yield year, month
        month += 1
        if month > 12:
            year, month = year + 1, 1


def _fixed_interval_dates(anchor: date, step_days: int, start: date, end: date) -> list[date]:
    # The anchor is treated as the first occurrence, so nothing is generated before it.
    days_from_anchor = (start - anchor).days
    steps_to_first = max(0, -(-days_from_anchor // step_days))
    current = anchor + timedelta(days=steps_to_first * step_days)
    dates = []
    while current <= end:
        dates.append(current)
        current += timedelta(days=step_days)
    return dates


def occurrence_dates(schedule: Schedule, start: date, end: date) -> list[date]:
    """All dates in [start, end] (inclusive) on which the item is due."""
    if start > end:
        return []

    if schedule.frequency == "monthly":
        candidates = (
            clamped_date(year, month, schedule.due_day)
            for year, month in _months_between(start, end)
        )
        return [d for d in candidates if start <= d <= end]

    anchor = schedule.anchor_date
    if schedule.frequency == "yearly":
        candidates = (
            clamped_date(year, anchor.month, anchor.day)
            for year in range(start.year, end.year + 1)
        )
        return [d for d in candidates if start <= d <= end]

    if schedule.frequency == "weekly":
        return _fixed_interval_dates(anchor, 7, start, end)

    if schedule.frequency == "biweekly":
        return _fixed_interval_dates(anchor, 14, start, end)

    if schedule.frequency == "once":
        return [anchor] if start <= anchor <= end else []

    raise ValueError(f"Unknown frequency: {schedule.frequency}")
