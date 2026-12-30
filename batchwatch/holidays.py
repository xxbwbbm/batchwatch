"""US federal holidays, to explain an unusual day. They never silence an alert."""

from datetime import date, timedelta


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def holidays(year: int) -> dict[date, str]:
    """The actual dates, not the weekday on which offices close instead."""
    days = {
        date(year, 1, 1): "New Year's Day",
        _nth_weekday(year, 1, 0, 3): "Martin Luther King Jr. Day",
        _nth_weekday(year, 2, 0, 3): "Presidents' Day",
        _nth_weekday(year, 6, 0, 1) - timedelta(days=7): "Memorial Day",
        date(year, 7, 4): "Independence Day",
        _nth_weekday(year, 9, 0, 1): "Labor Day",
        _nth_weekday(year, 10, 0, 2): "Columbus Day",
        date(year, 11, 11): "Veterans Day",
        _nth_weekday(year, 11, 3, 4): "Thanksgiving",
        date(year, 12, 25): "Christmas Day",
    }
    if year >= 2021:
        days[date(year, 6, 19)] = "Juneteenth"
    return days


def nearby_holiday(day: date, within: int = 3) -> str | None:
    """The closest holiday at most `within` days away, which covers a long weekend."""
    known = {d: n for y in (day.year - 1, day.year, day.year + 1) for d, n in holidays(y).items()}
    closest = min(known, key=lambda d: abs((d - day).days))
    return known[closest] if abs((closest - day).days) <= within else None
