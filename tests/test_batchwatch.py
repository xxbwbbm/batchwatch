"""Fast tests on a small made-up dataset, so CI needs no download."""

from datetime import date, timedelta

import duckdb
import pytest

from batchwatch.data import prepare
from batchwatch.detect import FixedDetector, HistoryDetector
from batchwatch.faults import FAULTS
from batchwatch.profile import METRICS, profile

START = date(2024, 1, 1)
DAYS = [START + timedelta(days=i) for i in range(70)]
LAST = DAYS[-1]


@pytest.fixture(scope="module")
def con():
    con = duckdb.connect()
    # 2,000 rows a day, 1,400 on Sundays, spread over 24 hours and 40 routes.
    con.execute(
        """
        CREATE TABLE flights AS
        SELECT row_number() OVER () AS id, d + to_seconds(i * 86400 // n) AS ts, d::DATE AS day,
               (hash(i, d) % 41)::DOUBLE - 10 AS delay, (200 + (i % 40) * 25)::DOUBLE AS distance,
               'A' || (i % 40) AS origin, 'B' || (i % 40) AS destination
        FROM (SELECT d, CASE WHEN dayofweek(d) = 0 THEN 1400 ELSE 2000 END AS n
              FROM range(TIMESTAMP '2024-01-01', TIMESTAMP '2024-03-11', INTERVAL 1 DAY) t(d)),
             range(2000) r(i)
        WHERE i < n
        """
    )
    prepare(con)
    return con


@pytest.fixture(scope="module")
def history(con):
    return {d: profile(con, d.isoformat()) for d in DAYS}


@pytest.fixture(scope="module")
def detector(history):
    det = HistoryDetector(history)
    det.calibrate(DAYS[35:56])
    return det


def test_clean_days_pass(detector, history):
    assert [d for d in DAYS[56:] if detector.check(d, history[d])] == []


@pytest.mark.parametrize("fault", FAULTS)
def test_large_faults_are_caught(con, detector, fault):
    assert detector.check(LAST, profile(con, LAST.isoformat(), fault, 0.5))


@pytest.mark.parametrize("fault", FAULTS)
def test_faults_are_repeatable(con, fault):
    day = LAST.isoformat()
    assert profile(con, day, fault, 0.1) == profile(con, day, fault, 0.1)


def test_faults_touch_the_right_metric(con):
    day = LAST.isoformat()
    assert profile(con, day, "null_delay", 0.25)["null_delay_rate"] == pytest.approx(0.25, abs=0.04)
    assert profile(con, day, "duplicated", 1.0)["duplicate_rate"] == pytest.approx(0.5)
    assert profile(con, day, "stale_rows", 1.0)["wrong_day_rate"] == 1.0
    assert profile(con, day, "renamed_codes", 1.0)["unknown_airport_rate"] == 1.0
    assert profile(con, day, "km_units", 1.0)["route_mismatch_rate"] == 1.0
    assert profile(con, day, "utc_shift", 1.0)["wrong_day_rate"] == 0.0


def test_expected_uses_only_the_past(con, history):
    day = DAYS[40]
    before = HistoryDetector(history).expected(day, "rows")
    changed = {d: (v if d < day else v | {"rows": 0.0}) for d, v in history.items()}
    assert HistoryDetector(changed).expected(day, "rows") == before


def test_weekday_pattern_needs_history(con, detector, history):
    """A weekday with a Sunday-sized load is wrong, but fixed limits have seen that size."""
    monday = LAST - timedelta(days=LAST.weekday())
    values = history[monday] | {"rows": 1400.0}
    fixed = FixedDetector(history)
    fixed.calibrate(DAYS[35:56])
    assert "rows" in [a.metric for a in detector.check(monday, values)]
    assert "rows" not in [a.metric for a in fixed.check(monday, values)]


def test_empty_batch_is_held(detector):
    empty = {m: 0.0 for m in METRICS}
    assert [a.metric for a in detector.check(LAST, empty)] == ["rows"]
