"""Small made-up tables with the columns of the R packages, so no download is needed."""

from datetime import date

import duckdb
import pytest

from batchwatch import other_years as oy
from batchwatch.detect import MIN_CHANGE, FixedDetector, HistoryDetector
from batchwatch.evaluate import days
from batchwatch.profile import METRICS, profile

DAY = date(2013, 3, 1)
CALIBRATION = days(date(2013, 2, 26), date(2013, 4, 22))


def flights(timestamps, *rows):
    """Each row is hour, minute, dep_time, dep_delay, arr_delay."""
    con = duckdb.connect()
    con.execute(
        """
        CREATE TABLE raw_flights (year INT, month INT, day INT, hour DOUBLE, minute DOUBLE,
            dep_time INT, dep_delay DOUBLE, arr_delay DOUBLE, distance DOUBLE, origin VARCHAR,
            dest VARCHAR)
        """
    )
    for row in rows:
        con.execute(
            "INSERT INTO raw_flights VALUES (2013, 3, 1, ?, ?, ?, ?, ?, 500, 'JFK', 'BOS')", row
        )
    oy.build_flights(con, timestamps)
    return con


def test_flight_after_midnight():
    rows = [(23, 30, 45, 75, 60), (23, 0, 2400, 60, 50), (22, 0, 2155, -5, -9)]
    for timestamps, expected in {
        "real": ["2013-03-02 00:45:00", "2013-03-02 00:00:00", "2013-03-01 21:55:00"],
        "as_2001": ["2013-03-01 00:45:00", "2013-03-01 00:00:00", "2013-03-01 21:55:00"],
    }.items():
        con = flights(timestamps, *rows)
        got = con.execute("SELECT ts::VARCHAR, day, delay FROM flights ORDER BY id").fetchall()
        assert got == [(ts, DAY, delay) for ts, delay in zip(expected, [60, 50, -9])]


def test_clock_change_keeps_the_recorded_time():
    # 10 hours late across the night the clocks go forward: 21:30 + 600 minutes reads 08:30.
    con = flights("real", (21, 30, 830, 600, 590))
    assert con.execute("SELECT ts::VARCHAR FROM flights").fetchone() == ("2013-03-02 08:30:00",)


def test_only_finished_flights_are_kept():
    cancelled, diverted = (9, 0, None, None, None), (9, 0, 905, 5, None)
    con = flights("real", (8, 0, 800, 0, 1), cancelled, diverted, (10, 0, 1000, 0, 2))
    assert con.execute("SELECT delay FROM flights ORDER BY id").fetchall() == [(1,), (2,)]
    assert profile(con, "2013-03-01")["null_delay_rate"] == 0


def test_share_of_cancelled_flights():
    cancelled = (9, 0, None, None, None)
    assert oy.many_cancelled(flights("real", *[(8, 0, 800, 0, 1)] * 9, cancelled)) == {DAY: 0.1}
    assert oy.many_cancelled(flights("real", *[(8, 0, 800, 0, 1)] * 10, cancelled)) == {}


def weather(*rows):
    """Each row is airport, UTC time, rain, gust, visibility."""
    con = duckdb.connect()
    # `day` is filled with a wrong value: only time_hour can be trusted in both years.
    con.execute(
        "CREATE TABLE raw_weather (origin VARCHAR, day INT, time_hour DOUBLE, precip DOUBLE,"
        " wind_gust DOUBLE, visib DOUBLE)"
    )
    for origin, utc, *values in rows:
        con.execute(
            "INSERT INTO raw_weather VALUES (?, 99, epoch(?::TIMESTAMP), ?, ?, ?)",
            [origin, utc, *values],
        )
    return oy.daily_weather(con)


def test_weather_is_counted_per_airport_and_new_york_day():
    got = weather(
        ("JFK", "2013-06-02 03:00", 0.6, None, 0.5),  # still 1 June in New York
        ("JFK", "2013-06-01 12:00", 0.4, 44.0, 0.9),
        ("LGA", "2013-06-01 12:00", 0.3, 20.0, 0.1),  # other airport, must not be added
        ("LGA", "2013-06-02 12:00", 0.0, None, 1.0),
    )
    assert got == {
        date(2013, 6, 1): {"rain": 1.0, "gust": 44.0, "fog_hours": 2},
        date(2013, 6, 2): {"rain": 0.0, "gust": 0.0, "fog_hours": 0},
    }


@pytest.mark.parametrize(
    "values, reasons",
    [
        ((0.99, 44.9, 2), []),
        ((1.0, 0, 0), ["rain"]),
        ((0, 45.0, 0), ["gust"]),
        ((0, 0, 3), ["fog_hours"]),
    ],
)
def test_bad_weather_limits(values, reasons):
    table = {DAY: dict(zip(oy.BAD_WEATHER, values))}
    assert oy.bad_weather(DAY, table, oy.BAD_WEATHER) == reasons


def test_day_without_weather_data_is_not_explained():
    assert oy.bad_weather(DAY, {}, oy.BAD_WEATHER) == []


def test_corrected_limits_keep_the_number_of_days():
    test = days(date(2013, 6, 1), date(2013, 6, 10))
    reference = {d: {"rain": i * 0.2, "gust": i * 9.0} for i, d in enumerate(test)}  # 5 and 5 days
    other = {d: {"rain": i * 0.01, "gust": i * 1.0} for i, d in enumerate(test)}
    limits = oy.same_count_limits(other, reference)
    assert limits == {"rain": 0.05, "gust": 5.0, "fog_hours": 3}


def test_explanations_are_counted_for_held_and_passed_days():
    test = days(date(2013, 7, 1), date(2013, 7, 20))  # 1 to 7 July are near Independence Day
    storm = {"rain": 2.0, "gust": 0, "fog_hours": 0}
    wet = {"rain": 0.5, "gust": 0, "fog_hours": 0}
    table = {test[9]: storm, test[10]: wet}
    reasons = oy.explain(test, table, oy.BAD_WEATHER | {"rain": 0.4}, {test[15]: 0.2})
    held = {test[0]: [], test[9]: [], test[10]: [], test[15]: []}
    assert oy.matches(test, held, reasons["holiday"]) == {"held": 1, "passed": 6}
    assert oy.matches(test, held, reasons["weather"]) == {"held": 1, "passed": 0}
    assert oy.matches(test, held, reasons["either"]) == {"held": 2, "passed": 6}
    assert oy.matches(test, held, reasons["either_corrected"]) == {"held": 3, "passed": 6}
    assert oy.matches(test, held, reasons["many_cancelled"]) == {"held": 1, "passed": 0}


def test_scaled_setup_reacts_to_a_smaller_change_in_rows():
    year = days(date(2013, 1, 1), date(2013, 5, 1))
    history = {d: dict.fromkeys(METRICS, 0.0) | {"rows": 1000.0} for d in year}
    detectors = oy.make_detectors(history, CALIBRATION, dict.fromkeys(METRICS, 4.0))
    day = year[-1]
    for rows, caught_by in {
        995: set(),  # 1% of the median is 10 rows
        985: {"C", "fixed_C"},
        845: {"A", "B", "C", "fixed_B", "fixed_C"},
    }.items():
        values = history[day] | {"rows": float(rows)}
        assert {name for name, det in detectors.items() if det.check(day, values)} == caught_by
    assert detectors["C"].min_change == MIN_CHANGE | {"rows": 10.0}


def test_frozen_setup_uses_the_old_limits():
    history = {d: dict.fromkeys(METRICS, 1.0) for d in CALIBRATION}
    limits = dict.fromkeys(METRICS, 7.0)
    assert oy.make_detectors(history, CALIBRATION, limits)["A"].limits == limits


@pytest.mark.parametrize("kind", [HistoryDetector, FixedDetector])
def test_default_smallest_change_is_unchanged(kind):
    assert kind({}).min_change == {m: change for m, (_, change) in METRICS.items()}
