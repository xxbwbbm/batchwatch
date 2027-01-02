"""What if a fault never stops? Compare three ways to treat the batches that were held.

Run `python -m batchwatch.lasting`. It writes docs/lasting.json. Today every batch joins the history
and the tables of known airports and routes, so a fault that stays becomes normal. The policies:

- keep: every batch joins, as in the program today.
- leave_out: a held batch never joins, and nobody ever accepts one.
- reviewed: a person who is always right looks at each held batch before the next day is checked.
  It joins if nothing was broken.

A batch that is not held joins under every policy, broken or not, because nobody looks at it.
"""

import json
from datetime import date, timedelta
from pathlib import Path

import duckdb

from . import other_years
from .data import connect, download
from .detect import HistoryDetector
from .evaluate import CALIBRATION, TEST, days
from .faults import FAULTS, broken_batch_sql
from .profile import profile

# Does a held batch join the history: when nothing was broken, and when something was.
POLICIES = {"keep": (True, True), "leave_out": (False, False), "reviewed": (True, False)}
LENGTH = 42
PERIODS = {"1-7": (0, 7), "8-14": (7, 14), "15-28": (14, 28), "29-42": (28, 42)}
# A file without any rows is always held, so losing 100% of the file needs no test.
LASTING = [(f, s) for s in (0.1, 1.0) for f in FAULTS if (f, s) != ("truncated", 1.0)]
WHOLE_EVERY = 2  # faults of 100% use every second start day, to stay under 10 minutes
SINGLE = [("truncated", 0.05), ("truncated", 0.5)]
STARTS = 7  # one on each weekday, because 4 and 34 days are not whole weeks
GAPS = {2001: 4, 2013: 34, 2023: 34}  # days between two starts, so that the last run still fits

ACCEPTED, HELD, STOPPED = ".", "H", "E"  # one letter a day, so a run of days is a string


def decide(det: HistoryDetector, day: date, values: dict[str, float]) -> str:
    try:
        return HELD if det.check(day, values) else ACCEPTED
    except ValueError:  # too few same weekdays left to compare with, so the program stops
        return STOPPED


def learn(con: duckdb.DuckDBPyConnection, day: date, fault: str | None, share: float) -> None:
    """Add the airports and routes that a batch is the first to have, as `data.prepare` does."""
    con.execute(
        f"""
        INSERT INTO routes
        SELECT origin, destination, DATE '{day}', arg_min(distance, ts)
        FROM ({broken_batch_sql(day.isoformat(), fault, share)})
        ANTI JOIN routes USING (origin, destination) GROUP BY 1, 2
        """
    )
    con.execute(  # an airport that is new is always part of a route that is new
        f"""
        INSERT INTO airports
        SELECT DISTINCT code, first_day
        FROM (SELECT unnest([origin, destination]) AS code, first_day FROM routes)
        WHERE first_day = DATE '{day}' AND code IS NOT NULL
              AND code NOT IN (SELECT code FROM airports)
        """
    )


def forget(con: duckdb.DuckDBPyConnection, since: date) -> None:
    """Drop every airport and route that was learned on `since` or later."""
    for table in ("airports", "routes"):
        con.execute(f"DELETE FROM {table} WHERE first_day >= DATE '{since}'")


def copy(det: HistoryDetector) -> HistoryDetector:
    other = HistoryDetector(det.history, det.min_change)
    other.limits = det.limits
    return other


def step(con, det, policy: str, day: date, fault: str | None = None, share: float = 0.0) -> str:
    """Check one day. Then its batch joins what later days are compared with, or stays out."""
    values = profile(con, day.isoformat(), fault, share)
    decision = decide(det, day, values)
    joins = decision == ACCEPTED or POLICIES[policy][fault is not None]
    if joins and values["rows"]:  # a day without rows never joins, see HistoryDetector
        det.history[day] = values
        learn(con, day, fault, share)
    return decision


def lasting(con, det, policy: str, start: date, fault: str, share: float) -> str:
    """The decisions when every batch from `start` on is broken. Leaves `det` and `con` as before."""
    own = copy(det)
    span = days(start, start + timedelta(days=LENGTH - 1))
    decisions = "".join(step(con, own, policy, d, fault, share) for d in span)
    forget(con, start)
    return decisions


def replay(con, learned: HistoryDetector, policy: str, test: list[date], starts: list[date]):
    """Go through the test days in order with nothing broken. Try the faults on the way, each on
    the history as the policy left it on that day."""
    forget(con, test[0])
    det = copy(learned)
    clean = ""
    single = {case: "" for case in SINGLE}
    runs = {case: [] for case in LASTING}
    for d in test:
        for case in SINGLE:
            single[case] += decide(det, d, profile(con, d.isoformat(), *case))
        for case in LASTING:
            if d in (starts if case[1] < 1 else starts[::WHOLE_EVERY]):
                runs[case].append(lasting(con, det, policy, d, *case))
        clean += step(con, det, policy, d)
    return clean, single, runs


def share_held(decisions: str) -> float:
    return round(1 - decisions.count(ACCEPTED) / len(decisions), 4)


def by_period(runs: list[str]) -> dict:
    parts = {name: "".join(r[low:high] for r in runs) for name, (low, high) in PERIODS.items()}
    return {
        "held": {name: share_held(part) for name, part in parts.items()},
        "stopped_days": {name: part.count(STOPPED) for name, part in parts.items()},
    }


def first_accepted(run: str) -> int | None:
    """1 is the first broken day. None when no day was accepted."""
    return run.find(ACCEPTED) + 1 or None


def summary(clean: str, single: dict, runs: dict, offsets: list[int]) -> dict:
    """`offsets` are the places of the start days among the test days."""
    passed = [i for i, decision in enumerate(clean) if decision == ACCEPTED]
    together = {}  # the runs of all faults, per share of rows
    for (_, share), of_case in runs.items():
        together.setdefault(str(share), []).extend(of_case)
    return {
        "clean": clean,
        "clean_held": len(clean) - len(passed),
        "clean_stopped": clean.count(STOPPED),
        "clean_longest_run": max(len(run) for run in clean.split(ACCEPTED)),
        # What is held anyway on the days of the lasting faults.
        "clean_same_days": by_period([clean[i : i + LENGTH] for i in offsets]),
        "single": {
            f"{fault}|{share}": {
                "decisions": decisions,
                "held": len(decisions) - decisions.count(ACCEPTED),
                "passed_when_clean": len(passed),
                "held_of_those": sum(decisions[i] != ACCEPTED for i in passed),
            }
            for (fault, share), decisions in single.items()
        },
        "lasting_all_faults": {share: by_period(of_share) for share, of_share in together.items()},
        "lasting": {
            f"{fault}|{share}": by_period(of_case)
            | {"first_accepted_day": [first_accepted(r) for r in of_case], "decisions": of_case}
            for (fault, share), of_case in runs.items()
        },
    }


def measure(con, calibration: list[date], test: list[date], gap: int) -> dict:
    before = days(date(test[0].year, 1, 1), calibration[-1])
    learned = HistoryDetector({d: profile(con, d.isoformat()) for d in before})
    learned.calibrate(calibration)
    offsets = [i * gap for i in range(STARTS)]
    starts = [test[i] for i in offsets]
    return {
        "test": [test[0].isoformat(), test[-1].isoformat(), len(test)],
        "starts": [d.isoformat() for d in starts],
        "policies": {
            policy: summary(*replay(con, learned, policy, test, starts), offsets)
            for policy in POLICIES
        },
    }


def open_year(year: int) -> duckdb.DuckDBPyConnection:
    if year == 2001:
        con = connect(str(download()))
    else:
        con = duckdb.connect()
        con.register("raw_flights", other_years.load(year)["raw_flights"])
        other_years.build_flights(con, "as_2001")
    con.execute("SET threads = 1")
    return con


def print_year(year: int, result: dict) -> None:
    print(f"\n{year}: {result['test'][2]} test days, faults start on {', '.join(result['starts'])}")
    print(f"{'':12}{'nothing broken':>24}{'one day cut by':>18}  10% broken, held on days")
    print(f"{'':12}{'held':>8}{'run':>8}{'error':>8}{'5%':>9}{'50%':>9}", end="")
    print("".join(f"{name:>9}" for name in PERIODS))
    for policy, r in result["policies"].items():
        print(f"{policy:12}{r['clean_held']:>8}{r['clean_longest_run']:>8}", end="")
        print(f"{r['clean_stopped']:>8}", end="")
        for s in r["single"].values():
            print(f"{s['held'] / result['test'][2]:>9.0%}", end="")
        held = r["lasting_all_faults"]["0.1"]["held"]
        print("".join(f"{v:>9.0%}" for v in held.values()))


def main() -> None:
    years = {}
    for year, gap in GAPS.items():
        calibration, test = CALIBRATION, TEST
        if year != 2001:
            calibration = [d.replace(year=year) for d in CALIBRATION]
            test = days(date(year, 4, 23), date(year, 12, 31))
        years[year] = measure(open_year(year), calibration, test, gap)
        print_year(year, years[year])
    report = {"length": LENGTH, "policies": POLICIES, "years": years}
    Path("docs/lasting.json").write_text(json.dumps(report, separators=(",", ":")))


if __name__ == "__main__":
    main()
