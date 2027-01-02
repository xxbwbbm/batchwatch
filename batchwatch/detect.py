"""Decide whether a batch is unusual.

HistoryDetector compares each metric with the same weekday in recent weeks.
FixedDetector is the baseline: one lower and one upper limit per metric, the way rules are
often written by hand. Both learn their limits on the same calibration days.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median

from .profile import METRICS

WEEKS = 6  # same weekdays to look back on
WINDOW = 28  # days used to measure normal day-to-day movement
EMPTY = 100.0  # score of a batch with no rows, which is wrong whatever the history looks like
MIN_CHANGE = {m: change for m, (_, change) in METRICS.items()}


@dataclass
class Alert:
    metric: str
    value: float
    expected: float
    score: float  # how far past the limit; 1.0 is exactly on it


class HistoryDetector:
    def __init__(
        self, history: dict[date, dict[str, float]], min_change: dict[str, float] = MIN_CHANGE
    ):
        # A day without rows says nothing about a normal day. Kept, it would make zero look normal.
        self.history = {d: values for d, values in history.items() if values["rows"]}
        self.min_change = min_change
        self.limits = {m: 4.0 for m in METRICS}
        self._residuals: dict[tuple[date, str], float | None] = {}

    def expected(self, day: date, metric: str) -> float | None:
        past = [day - timedelta(weeks=w) for w in range(1, WEEKS + 1)]
        values = [self.history[d][metric] for d in past if d in self.history]
        return median(values) if len(values) >= 2 else None

    def _residual(self, day: date, metric: str) -> float | None:
        key = (day, metric)
        if key not in self._residuals:
            exp = self.expected(day, metric)
            self._residuals[key] = None if exp is None else self.history[day][metric] - exp
        return self._residuals[key]

    def scale(self, day: date, metric: str) -> float:
        """Typical size of a normal surprise, never below the smallest change worth an alert."""
        past = [day - timedelta(days=i) for i in range(1, WINDOW + 1)]
        res = [self._residual(d, metric) for d in past if d in self.history]
        res = [abs(r) for r in res if r is not None]
        floor = self.min_change[metric] / 4  # with the minimum limit of 4, floor * 4 = that change
        return max(1.4826 * median(res), floor) if res else floor

    def distance(self, day: date, metric: str, value: float) -> float | None:
        exp = self.expected(day, metric)
        return None if exp is None else abs(value - exp) / self.scale(day, metric)

    def calibrate(self, days: list[date]) -> None:
        """Raise each limit just enough that no calibration day triggers an alert."""
        for m in METRICS:
            seen = [self.distance(d, m, self.history[d][m]) for d in days if d in self.history]
            self.limits[m] = max([4.0] + [s * 1.001 for s in seen if s is not None])

    def check(self, day: date, values: dict[str, float]) -> list[Alert]:
        # With no rows every other metric is meaningless, so report only the missing rows.
        if not values["rows"]:
            return [Alert("rows", 0.0, self.expected(day, "rows") or 0.0, EMPTY)]
        alerts = []
        for m in METRICS:
            dist = self.distance(day, m, values[m])
            if dist is None:  # passing it would mean that nothing was compared
                raise ValueError(f"Cannot check {day}: too few of the last {WEEKS} same weekdays")
            if dist > self.limits[m]:
                alerts.append(Alert(m, values[m], self.expected(day, m), dist / self.limits[m]))
        return sorted(alerts, key=lambda a: -a.score)


class FixedDetector:
    def __init__(
        self, history: dict[date, dict[str, float]], min_change: dict[str, float] = MIN_CHANGE
    ):
        self.history = history
        self.min_change = min_change
        self.bounds: dict[str, tuple[float, float]] = {}

    def calibrate(self, days: list[date]) -> None:
        for m, tolerance in self.min_change.items():
            values = [self.history[d][m] for d in days if self.history[d]["rows"]]
            # Same tolerance as the history detector, applied around the range that was seen.
            mid = median(values)
            self.bounds[m] = (min(min(values), mid - tolerance), max(max(values), mid + tolerance))

    def widened(self, share: float) -> "FixedDetector":
        """The same limits with every range made wider, half on each side."""
        other = FixedDetector(self.history, self.min_change)
        for m, (low, high) in self.bounds.items():
            room = (high - low) * share / 2
            other.bounds[m] = (low - room, high + room)
        return other

    def check(self, day: date, values: dict[str, float]) -> list[Alert]:
        alerts = []
        for m, (low, high) in self.bounds.items():
            v = values[m]
            if v < low or v > high:
                edge = low if v < low else high
                alerts.append(Alert(m, v, edge, 1 + abs(v - edge) / max(self.min_change[m], 1e-9)))
        return sorted(alerts, key=lambda a: -a.score)
