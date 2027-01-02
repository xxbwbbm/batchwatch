"""Test the checker on years it has never seen: all flights out of New York in 2013 and 2023.

Run `python -m batchwatch.other_years`. It writes docs/other_years.json. The set-ups are
A (settings and limits frozen from 2001), B (limits learned again on each year), C (like B, but
the smallest change in rows is 1% of a normal day) and the fixed limits with the settings of B and C.
"""

import json
import warnings
from datetime import date
from pathlib import Path
from statistics import median

import duckdb

from .data import fetch, prepare
from .detect import MIN_CHANGE, FixedDetector, HistoryDetector
from .evaluate import days
from .faults import FAULTS, SHARES
from .holidays import nearby_holiday
from .profile import METRICS, profile

SOURCES = {  # year -> repository, commit, and the checksum of each file
    2013: (
        "tidyverse/nycflights13",
        "df98ef215aa8216fe0838a0b8ac5bada646d814c",
        {
            "flights": "30252b3d787e832c1f7c9cb5adf270ea595f54e5dcb1d96778463a58ff79e714",
            "weather": "898f2fe9d78cf22dfb16e8275d5fdb59468a4a5b5ec3917fc47e52054c29397b",
        },
    ),
    2023: (
        "moderndive/nycflights23",
        "ea09faf26385070c90d49c30fb016e3f2e87719f",
        {
            "flights": "cc74170e67f453c58e10c3929eb0dae3e589f8699ff624ccc2b0161e32be8886",
            "weather": "80b8207c2bfa9152588d0ffd9992c3b97ccd2248579213300b0914203bc4e4e8",
        },
    ),
}
# "real" gives a flight that left after midnight the next day's date. "as_2001" keeps the clock
# time on the scheduled day, because that is how the 2001 table has it.
TIMESTAMPS = ("real", "as_2001")
# Bad weather at one airport in one day: inches of rain, mph, hours with visibility under a mile.
BAD_WEATHER = {"rain": 1.0, "gust": 45.0, "fog_hours": 3}
MANY_CANCELLED = 0.1  # chosen after seeing the results, unlike the other explanations


def read_rda(path: Path):
    import rdata  # only needed here, so it is an optional dependency

    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", "Missing constructor")  # dates stay plain numbers
        [table] = rdata.read_rda(path).values()
    return table


def load(year: int) -> dict:
    repo, commit, checksums = SOURCES[year]
    url = f"https://raw.githubusercontent.com/{repo}/{commit}/data"
    package = repo.split("/")[1]
    return {
        f"raw_{name}": read_rda(fetch(f"{url}/{name}.rda", sha, Path(f"data/{package}-{name}.rda")))
        for name, sha in checksums.items()
    }


def build_flights(con: duckdb.DuckDBPyConnection, timestamps: str) -> None:
    """Make the same columns as the 2001 table from `raw_flights`.

    2001 has the arrival delay and no row without one, so cancelled and diverted flights are out.
    """
    next_day = "to_days(floor((hour * 60 + minute + dep_delay) / 1440)::INT)"
    con.execute(
        f"""
        CREATE TABLE flights AS
        WITH raw AS (SELECT *, make_date(year, month, day) AS scheduled FROM raw_flights)
        SELECT row_number() OVER () AS id,
               scheduled + to_minutes(dep_time // 100 * 60 % 1440 + dep_time % 100)
                   {"+ " + next_day if timestamps == "real" else ""} AS ts,
               scheduled AS day, arr_delay::DOUBLE AS delay, distance::DOUBLE AS distance,
               origin, dest AS destination
        FROM raw WHERE arr_delay IS NOT NULL
        """
    )
    prepare(con)


def daily_weather(con: duckdb.DuckDBPyConnection) -> dict[date, dict[str, float]]:
    """The worst airport of each New York day. The 2023 table has its own day column in UTC."""
    rows = con.execute(
        """
        SELECT ny_day, max(rain), max(gust), max(fog_hours)
        FROM (SELECT timezone('America/New_York', to_timestamp(time_hour))::DATE AS ny_day,
                     round(sum(precip), 4) AS rain, coalesce(max(wind_gust), 0) AS gust,
                     count(*) FILTER (visib < 1) AS fog_hours
              FROM raw_weather GROUP BY ny_day, origin)
        GROUP BY ny_day
        """
    ).fetchall()
    return {row[0]: dict(zip(BAD_WEATHER, row[1:])) for row in rows}


def many_cancelled(con: duckdb.DuckDBPyConnection) -> dict[date, float]:
    """Share of flights cancelled, for the days where that is at least MANY_CANCELLED."""
    rows = con.execute(
        """
        SELECT make_date(year, month, day) AS scheduled, avg((dep_time IS NULL)::INT) AS cancelled
        FROM raw_flights GROUP BY scheduled HAVING cancelled >= ?
        """,
        [MANY_CANCELLED],
    ).fetchall()
    return {day: round(share, 3) for day, share in rows}


def same_count_limits(weather: dict, reference: dict) -> dict[str, float]:
    """Rain and gust limits that as many days of `weather` pass as BAD_WEATHER in `reference`.

    The 2023 table needs this. Its gust is the wind speed converted to mph twice, and it keeps
    only the first rain reading of each hour, so the plain limits are almost never reached.
    """
    limits = dict(BAD_WEATHER)
    for name in ("rain", "gust"):
        count = sum(w[name] >= BAD_WEATHER[name] for w in reference.values())
        limits[name] = sorted((w[name] for w in weather.values()), reverse=True)[count - 1]
    return limits


def bad_weather(day: date, weather: dict, limits: dict[str, float]) -> list[str]:
    """The limits that were reached. A day without weather data counts as fine."""
    return [name for name in limits if day in weather and weather[day][name] >= limits[name]]


def one_percent_of_rows(history: dict, calibration: list[date]) -> dict[str, float]:
    return MIN_CHANGE | {"rows": 0.01 * median(history[d]["rows"] for d in calibration)}


def make_detectors(history: dict, calibration: list[date], limits_2001: dict) -> dict:
    frozen = HistoryDetector(history)
    frozen.limits = limits_2001
    scaled = one_percent_of_rows(history, calibration)
    learned = {
        "B": HistoryDetector(history),
        "C": HistoryDetector(history, scaled),
        "fixed_B": FixedDetector(history),
        "fixed_C": FixedDetector(history, scaled),
    }
    for det in learned.values():
        det.calibrate(calibration)
    return {"A": frozen} | learned


def matches(test: list[date], held: dict, reasons: dict[date, object]) -> dict[str, int]:
    """How many held days have a reason, and how many days that passed have one too."""
    return {
        "held": sum(bool(reasons[d]) for d in test if d in held),
        "passed": sum(bool(reasons[d]) for d in test if d not in held),
    }


def run(con, test: list[date], limits_2001: dict, reasons: dict[str, dict]) -> dict:
    year = test[0].year
    calibration = days(date(year, 2, 26), date(year, 4, 22))
    history = {d: profile(con, d.isoformat()) for d in days(date(year, 1, 1), test[-1])}
    detectors = make_detectors(history, calibration, limits_2001)
    held = {
        name: {d: alerts for d in test if (alerts := det.check(d, history[d]))}
        for name, det in detectors.items()
    }
    caught = {name: {f: [0] * len(SHARES) for f in FAULTS} for name in detectors}
    caught_passed = {name: {f: [0] * len(SHARES) for f in FAULTS} for name in detectors}
    for d in test:
        for f in FAULTS:
            for i, share in enumerate(SHARES):
                values = profile(con, d.isoformat(), f, share)
                for name, det in detectors.items():
                    if det.check(d, values):
                        caught[name][f][i] += 1
                        caught_passed[name][f][i] += d not in held[name]
    return {
        name: {
            "min_change_rows": det.min_change["rows"],
            "limits": getattr(det, "limits", None) or det.bounds,
            "held_count": len(held[name]),
            "passed_count": len(test) - len(held[name]),
            "held": {
                d.isoformat(): {
                    "alerts": [
                        {
                            "metric": a.metric,
                            "value": round(a.value, 5),
                            "expected": round(a.expected, 5),
                            "score": round(a.score, 2),
                        }
                        for a in alerts
                    ]
                }
                | {rule: reasons[rule][d] for rule in reasons}
                for d, alerts in held[name].items()
            },
            "matches": {rule: matches(test, held[name], reasons[rule]) for rule in reasons},
            "caught": caught[name],
            "caught_on_days_that_pass": caught_passed[name],
        }
        for name, det in detectors.items()
    }


def explain(
    test: list[date], weather: dict, corrected: dict[str, float], cancelled: dict[date, float]
) -> dict[str, dict]:
    """What could explain each test day. `either` is a holiday or bad weather."""
    reasons = {
        "holiday": {d: nearby_holiday(d) for d in test},
        "weather": {d: bad_weather(d, weather, BAD_WEATHER) for d in test},
        "weather_corrected": {d: bad_weather(d, weather, corrected) for d in test},
    }
    for name in ("weather", "weather_corrected"):
        either = {d: bool(reasons["holiday"][d] or reasons[name][d]) for d in test}
        reasons[name.replace("weather", "either")] = either
    return reasons | {"many_cancelled": {d: cancelled.get(d) for d in test}}


def measure(limits_2001: dict) -> dict:
    years, weather_2013 = {}, None
    for year, (repo, commit, _) in SOURCES.items():
        raw, tables = load(year), {}
        for timestamps in TIMESTAMPS:
            con = duckdb.connect()
            con.execute("SET threads = 1")
            for name, table in raw.items():
                con.register(name, table)
            build_flights(con, timestamps)
            weather = daily_weather(con)
            weather_2013 = weather_2013 or weather
            corrected = same_count_limits(weather, weather_2013) if year == 2023 else BAD_WEATHER
            test = days(date(year, 4, 23), date(year, 12, 31))
            reasons = explain(test, weather, corrected, many_cancelled(con))
            tables[timestamps] = run(con, test, limits_2001, reasons)
            used = con.execute("SELECT count(*) FROM flights").fetchone()[0]
        years[year] = {
            "source": f"https://github.com/{repo}/tree/{commit}",
            "flights_in_file": len(raw["raw_flights"]),
            "flights_used": used,
            "weather_limits_corrected": corrected,
            "timestamps": tables,
        }
    return {
        "calibration": ["02-26", "04-22", 56],
        "test": ["04-23", "12-31", 253],
        "shares": SHARES,
        "faults": FAULTS,
        "metrics": {m: label for m, (label, _) in METRICS.items()},
        "min_change": MIN_CHANGE,
        "limits_2001": limits_2001,
        "weather_limits": BAD_WEATHER,
        "many_cancelled": MANY_CANCELLED,
        "years": years,
    }


def main() -> None:
    docs = Path("docs")
    # The limits exactly as they were learned in 2001, not learned again here.
    limits_2001 = json.loads((docs / "demo.json").read_text())["limits"]
    report = measure(limits_2001)
    (docs / "other_years.json").write_text(json.dumps(report, separators=(",", ":")))
    at = SHARES.index(0.05)
    for year, result in report["years"].items():
        for timestamps, setups in result["timestamps"].items():
            print(f"\n{year}, timestamps {timestamps}: days held, then days caught at 5% of rows")
            print(" " * 14 + "".join(f"{fault:>14}" for fault in FAULTS))
            for name, r in setups.items():
                total = r["held_count"] + r["passed_count"]
                caught = "".join(f"{counts[at] / total:>14.0%}" for counts in r["caught"].values())
                print(f"{name:8}{r['held_count']:>6}{caught}")


if __name__ == "__main__":
    main()
