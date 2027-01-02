"""Fast tests on a small made-up dataset, so CI needs no download."""

import hashlib
from datetime import date, timedelta

import duckdb
import pytest

from batchwatch.data import connect, download, fetch, prepare
from batchwatch.detect import FixedDetector, HistoryDetector
from batchwatch.evaluate import CALIBRATION, TEST
from batchwatch.faults import FAULTS, broken_batch_sql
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


EMPTY = {m: 0.0 for m in METRICS}


def test_empty_batch_is_held(detector):
    assert [a.metric for a in detector.check(LAST, EMPTY)] == ["rows"]


@pytest.mark.parametrize(
    "missing",
    [
        pytest.param([], id="full history"),
        pytest.param([DAYS[45]], id="a learning day is missing"),
        pytest.param([LAST - timedelta(days=i) for i in range(1, 22)], id="three weeks missing"),
        pytest.param(DAYS[:-1], id="no history at all"),
    ],
)
def test_empty_batch_is_held_whatever_is_missing_before_it(history, missing):
    det = HistoryDetector({d: EMPTY if d in missing else v for d, v in history.items()})
    det.calibrate(DAYS[35:56])
    assert [a.metric for a in det.check(LAST, EMPTY)] == ["rows"]


def test_missing_learning_day_does_not_loosen_the_limits(history, detector):
    gone = HistoryDetector(history | {DAYS[45]: EMPTY})
    gone.calibrate(DAYS[35:56])
    assert gone.limits["rows"] == pytest.approx(detector.limits["rows"], rel=0.5)
    half = history[LAST] | {"rows": history[LAST]["rows"] / 2}
    assert "rows" in [a.metric for a in gone.check(LAST, half)]
    fixed = FixedDetector(history | {DAYS[45]: EMPTY})
    fixed.calibrate(DAYS[35:56])
    assert fixed.check(LAST, EMPTY)


def test_too_little_history_is_an_error_not_an_accept(history):
    with pytest.raises(ValueError, match="Cannot check 2024-03-10"):
        HistoryDetector({LAST: history[LAST]}).check(LAST, history[LAST])


@pytest.mark.parametrize(
    ("change", "metric"),
    [
        ("destination = NULL", "unknown_airport_rate"),
        ("destination = 'XXX'", "unknown_airport_rate"),
        ("origin = NULL", "unknown_airport_rate"),
        ("distance = NULL", "route_mismatch_rate"),
        ("distance = 'NaN'", "route_mismatch_rate"),
        ("delay = NULL", "null_delay_rate"),
    ],
)
def test_empty_or_unknown_values_are_held(con, detector, change, metric):
    con.execute("BEGIN")
    con.execute(f"UPDATE flights SET {change} WHERE day = '{LAST}' AND id % 20 = 0")
    values = profile(con, LAST.isoformat())
    con.execute("ROLLBACK")
    assert values[metric] == pytest.approx(0.05, abs=0.01)
    assert metric in [a.metric for a in detector.check(LAST, values)]


def test_rows_without_a_date_are_refused(tmp_path):
    path = tmp_path / "flights.parquet"
    duckdb.sql(
        "SELECT CASE WHEN i > 1 THEN TIMESTAMP '2024-01-01' END AS date, 1 AS delay, "
        "100 AS distance, 'A' AS origin, 'B' AS destination FROM range(5) t(i)"
    ).write_parquet(str(path))
    with pytest.raises(ValueError, match="2 rows have no date"):
        connect(str(path))


def test_changed_file_is_refused(tmp_path, monkeypatch):
    path = tmp_path / "flights.parquet"
    monkeypatch.setattr("urllib.request.urlretrieve", lambda url, to: to.write_bytes(b"other"))
    with pytest.raises(RuntimeError, match="changed upstream"):
        download(path)
    assert not path.exists()
    path.write_bytes(b"cut off")
    with pytest.raises(RuntimeError, match="not the expected dataset"):
        download(path)
    assert fetch("unused", hashlib.sha256(b"cut off").hexdigest(), path) == path


def test_expected_is_the_median_of_six_same_weekdays(history):
    rows = {LAST - timedelta(weeks=w): w * 100.0 for w in range(10)}
    det = HistoryDetector({d: v | {"rows": rows.get(d, 1.0)} for d, v in history.items()})
    assert det.expected(LAST, "rows") == 350


def test_scale_comes_from_the_28_days_before(history, monkeypatch):
    """Not from the checked day and not from later days."""
    det = HistoryDetector(history)
    ago = {d: (DAYS[40] - d).days for d in DAYS}
    monkeypatch.setattr(det, "_residual", lambda d, m: ago[d] if ago[d] > 0 else 1e6)
    assert det.scale(DAYS[40], "delay_median") == pytest.approx(1.4826 * 14.5)


def test_airports_and_routes_are_known_only_from_the_day_after(con):
    """A batch must not be compared with itself, nor with a later day."""
    con.execute("BEGIN")
    con.execute(f"UPDATE flights SET origin = 'NEW' WHERE day = '{DAYS[30]}' AND id % 2 = 0")
    con.execute("UPDATE flights SET distance = id WHERE origin = 'NEW'")
    con.execute("DROP TABLE airports; DROP TABLE routes")
    prepare(con)
    first, later = (profile(con, DAYS[i].isoformat()) for i in (30, 31))
    before = profile(con, DAYS[0].isoformat())
    con.execute("ROLLBACK")
    assert first["unknown_airport_rate"] == pytest.approx(0.5, abs=0.01)
    assert first["route_mismatch_rate"] == 0
    assert later["unknown_airport_rate"] == 0
    assert before["unknown_airport_rate"] == 1


def test_learning_days_end_before_the_test_days():
    assert max(CALIBRATION) < min(TEST)


def test_learning_raises_the_limit_to_the_worst_learning_day(history):
    odd = history | {DAYS[50]: history[DAYS[50]] | {"rows": 9000.0}}
    det = HistoryDetector(odd)
    det.calibrate(DAYS[35:56])
    worst = det.distance(DAYS[50], "rows", 9000.0)
    assert det.limits["rows"] == pytest.approx(worst * 1.001)


def test_alerts_start_with_the_worst(detector, history):
    worst_last = history[LAST] | {"rows": 1000.0, "null_delay_rate": 1.0}
    scores = [a.score for a in detector.check(LAST, worst_last)]
    assert len(scores) == 2
    assert scores == sorted(scores, reverse=True)


def test_fixed_limits_check_both_sides(history):
    fixed = FixedDetector(history)
    fixed.calibrate(DAYS[35:56])
    for rows in (100.0, 9000.0):
        assert [a.metric for a in fixed.check(LAST, history[LAST] | {"rows": rows})] == ["rows"]
    low, high = fixed.bounds["rows"]
    wide = fixed.widened(0.1).bounds["rows"]
    assert wide == pytest.approx((low - (high - low) * 0.05, high + (high - low) * 0.05))


def test_metrics_on_a_batch_worked_out_by_hand():
    con = duckdb.connect()
    con.execute(
        """
        CREATE TABLE flights AS
        SELECT i AS id, d + INTERVAL (h) HOUR AS ts, d::DATE AS day, delay::DOUBLE AS delay,
               distance::DOUBLE AS distance, 'A' AS origin, 'B' AS destination
        FROM (VALUES (1, TIMESTAMP '2024-01-01', 9, 0, 100),
                     (2, TIMESTAMP '2024-01-02', 4, 5, 100), (3, TIMESTAMP '2024-01-02', 5, 7, 100),
                     (4, TIMESTAMP '2024-01-02', 17, 300, 100),
                     (5, TIMESTAMP '2024-01-02', 18, -301, 100),
                     (6, TIMESTAMP '2024-01-02', 23, 301, 900)) t(i, d, h, delay, distance)
        """
    )
    prepare(con)
    assert profile(con, "2024-01-02") == {
        "rows": 5, "duplicate_rate": 0, "null_delay_rate": 0, "wrong_day_rate": 0,
        "unknown_airport_rate": 0, "route_mismatch_rate": 0.2, "delay_median": 7,
        "delay_extreme_rate": 0.4, "distance_median": 100, "night_rate": 0.2, "evening_rate": 0.4,
    }  # fmt: skip


def test_truncated_loses_the_end_and_seconds_multiplies_by_60(con):
    day = LAST.isoformat()
    cut = con.execute(f"SELECT max(ts) FROM ({broken_batch_sql(day, 'truncated', 0.5)})")
    assert cut.fetchone()[0].hour == 11
    top = con.execute(f"SELECT max(delay) FROM ({broken_batch_sql(day, 'seconds', 1.0)})")
    assert top.fetchone()[0] == 30 * 60
