"""Turns items + the bank balance into a dated running total.

The model mirrors doing it by hand: start from what the bank says right now,
then walk forward through every bill and paycheck that hasn't hit the account
yet. Anything marked cleared (paid / received) is assumed to already be
reflected in the bank balance, so it no longer moves the running total.
"""

from dataclasses import dataclass
from datetime import date, timedelta

from .schedule import MONTHLY_EQUIVALENT_FACTOR, Schedule, occurrence_dates


@dataclass(frozen=True)
class Item:
    id: int
    name: str
    kind: str
    amount_cents: int
    schedule: Schedule


@dataclass(frozen=True)
class OccurrenceStatus:
    cleared: bool = False
    amount_cents: int | None = None


@dataclass
class Entry:
    item_id: int
    name: str
    kind: str
    due_date: date
    amount_cents: int
    cleared: bool
    overdue: bool
    counted: bool
    running_balance_cents: int | None

    @property
    def signed_cents(self) -> int:
        return self.amount_cents if self.kind == "income" else -self.amount_cents


def counting_start(today: date) -> date:
    """Unpaid items from earlier in the current month still count against the
    balance; older months are ignored so a forgotten checkbox from last spring
    doesn't haunt every projection."""
    return today.replace(day=1)


def build_entries(
    items: list[Item],
    statuses: dict[tuple[int, date], OccurrenceStatus],
    start: date,
    end: date,
    today: date,
) -> list[Entry]:
    entries = []
    for item in items:
        for due in occurrence_dates(item.schedule, start, end):
            status = statuses.get((item.id, due), OccurrenceStatus())
            amount = status.amount_cents if status.amount_cents is not None else item.amount_cents
            entries.append(
                Entry(
                    item_id=item.id,
                    name=item.name,
                    kind=item.kind,
                    due_date=due,
                    amount_cents=amount,
                    cleared=status.cleared,
                    overdue=not status.cleared and due < today,
                    counted=False,
                    running_balance_cents=None,
                )
            )
    # Income sorts first on a shared date: payday money is usually there before the bill pulls.
    entries.sort(key=lambda e: (e.due_date, e.kind != "income", e.name.lower()))
    return entries


def timeline(
    items: list[Item],
    statuses: dict[tuple[int, date], OccurrenceStatus],
    balance_cents: int,
    today: date,
    view_start: date,
    view_end: date,
) -> list[Entry]:
    """Entries within [view_start, view_end] with a running balance.

    The walk always begins at counting_start(today) so a future month's
    running total includes everything due between now and then.
    """
    walk_start = min(counting_start(today), view_start)
    walk_end = max(view_end, today)
    running = balance_cents
    visible = []
    for entry in build_entries(items, statuses, walk_start, walk_end, today):
        if entry.due_date >= counting_start(today):
            if not entry.cleared:
                running += entry.signed_cents
                entry.counted = True
            entry.running_balance_cents = running
        if view_start <= entry.due_date <= view_end:
            visible.append(entry)
    return visible


@dataclass
class Summary:
    balance_cents: int
    next_payday: date | None
    next_payday_name: str | None
    available_until_payday_cents: int
    low_point_cents: int
    low_point_date: date | None
    horizon_days: int


def summarize(
    items: list[Item],
    statuses: dict[tuple[int, date], OccurrenceStatus],
    balance_cents: int,
    today: date,
    horizon_days: int = 60,
) -> Summary:
    horizon_end = today + timedelta(days=horizon_days)
    entries = timeline(items, statuses, balance_cents, today, counting_start(today), horizon_end)

    next_paycheck = next(
        (e for e in entries if e.kind == "income" and not e.cleared and e.due_date >= today),
        None,
    )

    # "Until payday" means everything due strictly before the paycheck lands.
    # With no paycheck on the calendar, fall back to the rest of this month.
    cutoff = next_paycheck.due_date if next_paycheck else first_of_next_month(today)
    available = balance_cents
    for entry in entries:
        if entry.due_date >= cutoff:
            break
        if entry.counted:
            available += entry.signed_cents

    low_point, low_point_date = balance_cents, None
    for entry in entries:
        if entry.counted and entry.running_balance_cents < low_point:
            low_point, low_point_date = entry.running_balance_cents, entry.due_date

    return Summary(
        balance_cents=balance_cents,
        next_payday=next_paycheck.due_date if next_paycheck else None,
        next_payday_name=next_paycheck.name if next_paycheck else None,
        available_until_payday_cents=available,
        low_point_cents=low_point,
        low_point_date=low_point_date,
        horizon_days=horizon_days,
    )


@dataclass
class SinkingFund:
    item_id: int
    name: str
    amount_cents: int
    next_due: date
    months_until_due: int
    monthly_set_aside_cents: int


def first_of_next_month(day: date) -> date:
    return (day.replace(day=1) + timedelta(days=32)).replace(day=1)


def months_until(today: date, due: date) -> int:
    return (due.year - today.year) * 12 + (due.month - today.month)


def sinking_funds(items: list[Item], today: date) -> list[SinkingFund]:
    """Yearly bills, spread evenly over twelve months."""
    funds = []
    for item in items:
        if item.kind != "bill" or item.schedule.frequency != "yearly":
            continue
        next_due = occurrence_dates(item.schedule, today, today + timedelta(days=366))[0]
        funds.append(
            SinkingFund(
                item_id=item.id,
                name=item.name,
                amount_cents=item.amount_cents,
                next_due=next_due,
                months_until_due=months_until(today, next_due),
                monthly_set_aside_cents=round(item.amount_cents / 12),
            )
        )
    funds.sort(key=lambda f: f.next_due)
    return funds


def monthly_equivalent_cents(items: list[Item], kind: str) -> int:
    return round(
        sum(
            item.amount_cents * MONTHLY_EQUIVALENT_FACTOR[item.schedule.frequency]
            for item in items
            if item.kind == kind
        )
    )
