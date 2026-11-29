from datetime import date

from expenseview.schedule import Schedule, occurrence_dates


def test_monthly_clamps_to_end_of_short_months():
    schedule = Schedule("monthly", due_day=31)
    assert occurrence_dates(schedule, date(2027, 1, 1), date(2027, 4, 30)) == [
        date(2027, 1, 31),
        date(2027, 2, 28),
        date(2027, 3, 31),
        date(2027, 4, 30),
    ]


def test_monthly_respects_range_edges():
    schedule = Schedule("monthly", due_day=8)
    assert occurrence_dates(schedule, date(2026, 11, 9), date(2027, 1, 7)) == [date(2026, 12, 8)]


def test_biweekly_continues_from_past_anchor():
    schedule = Schedule("biweekly", anchor_date=date(2026, 1, 2))
    assert occurrence_dates(schedule, date(2026, 11, 1), date(2026, 11, 30)) == [
        date(2026, 11, 6),
        date(2026, 11, 20),
    ]


def test_biweekly_does_not_occur_before_anchor():
    schedule = Schedule("biweekly", anchor_date=date(2026, 12, 4))
    assert occurrence_dates(schedule, date(2026, 11, 1), date(2026, 12, 31)) == [
        date(2026, 12, 4),
        date(2026, 12, 18),
    ]


def test_yearly_repeats_every_year_regardless_of_anchor_year():
    schedule = Schedule("yearly", anchor_date=date(2024, 2, 29))
    assert occurrence_dates(schedule, date(2026, 1, 1), date(2028, 12, 31)) == [
        date(2026, 2, 28),
        date(2027, 2, 28),
        date(2028, 2, 29),
    ]


def test_once_only_in_range():
    schedule = Schedule("once", anchor_date=date(2026, 12, 15))
    assert occurrence_dates(schedule, date(2026, 12, 1), date(2026, 12, 31)) == [date(2026, 12, 15)]
    assert occurrence_dates(schedule, date(2027, 1, 1), date(2027, 1, 31)) == []
