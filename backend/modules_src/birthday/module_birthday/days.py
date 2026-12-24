"""Birthday dates: when one is celebrated, how far away it is."""
from __future__ import annotations

import calendar
from datetime import date
from typing import Any


class DayError(ValueError):
    pass


def celebrated_on(month: int, day: int, year: int) -> date:
    """The day a birthday is celebrated in ``year`` (29 February → 28 February
    when the year has none)."""
    if month == 2 and day == 29 and not calendar.isleap(year):
        return date(year, 2, 28)
    return date(year, month, day)


def days_until(month: int, day: int, today: date) -> int:
    next_day = celebrated_on(month, day, today.year)
    if next_day < today:
        next_day = celebrated_on(month, day, today.year + 1)
    return (next_day - today).days


def days_since(month: int, day: int, today: date) -> int:
    """How many days ago the last birthday was (0 = today)."""
    last = celebrated_on(month, day, today.year)
    if last > today:
        last = celebrated_on(month, day, today.year - 1)
    return (today - last).days


def relative_day(month: int, day: int, today: date, past_days: int) -> int:
    """Days to the birthday (0 = today), or minus the days since it when that was at most
    ``past_days`` ago, so lists show "3 天前" instead of "362 天后"."""
    ago = days_since(month, day, today)
    return -ago if 0 < ago <= past_days else days_until(month, day, today)


def valid_day(month: Any, day: Any) -> tuple[int, int]:
    if not isinstance(month, int) or not isinstance(day, int) or isinstance(month, bool) or isinstance(day, bool):
        raise DayError("请选择月份和日期")
    if not 1 <= month <= 12 or not 1 <= day <= calendar.monthrange(2024, month)[1]:  # 2024: 29 February is valid
        raise DayError("日期无效")
    return month, day
