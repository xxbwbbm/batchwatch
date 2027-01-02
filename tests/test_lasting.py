"""A small made-up feed, so no download is needed."""

from datetime import date, timedelta

import duckdb
import pytest

from batchwatch import lasting as la
from batchwatch.data import prepare
from batchwatch.detect import HistoryDetector
from batchwatch.evaluate import TEST, days
from batchwatch.profile import METRICS, profile

DAYS = days(date(2024, 1, 1), date(2024, 4, 21))
LEARNING = DAYS[35:56]
TESTED = DAYS[56:]  # 56 days
START = TESTED[0]
NEVER_ACCEPTED = "H" * 35 + "E" * 7  # after 5 weeks only one usable same weekday is left


@pytest.fixture
def con():
    """1,000 rows a day on 20 routes, the same every day."""
    con = duckdb.connect()
    con.execute("SET threads = 1")
    con.execute(
        """
        CREATE TABLE flights AS
        SELECT row_number() OVER () AS id, d + to_seconds(i * 86400 // 1000) AS ts, d::DATE AS day,
               (i % 41)::DOUBLE - 10 AS delay, (200 + (i % 20) * 25)::DOUBLE AS distance,
               'A' || (i % 20) AS origin, 'B' || (i % 20) AS destination
        FROM range(TIMESTAMP '2024-01-01', TIMESTAMP '2024-04-22', INTERVAL 1 DAY) t(d),
             range(1000) r(i)
        """
    )
    prepare(con)
    return con


@pytest.fixture
def learned(con):
    det = HistoryDetector({d: profile(con, d.isoformat()) for d in DAYS[:56]})
    det.calibrate(LEARNING)
    return det


def tables(con):
    return [
        con.execute(f"SELECT * FROM {name} WHERE COLUMNS(*) IS NOT NULL ORDER BY ALL").fetchall()
        for name in ("airports", "routes")
    ]


@pytest.mark.parametrize(
    "policy, expected",
    [("keep", "H" + "." * 41), ("leave_out", NEVER_ACCEPTED), ("reviewed", NEVER_ACCEPTED)],
)
def test_new_codes_become_known_only_if_the_batch_joins(con, learned, policy, expected):
    la.forget(con, START)
    assert la.lasting(con, learned, policy, START, "renamed_codes", 1.0) == expected


def test_values_of_a_held_batch_join_only_under_keep(con, learned):
    got = {p: la.lasting(con, learned, p, START, "null_delay", 0.1) for p in la.POLICIES}
    assert got["keep"].startswith("H" * 7) and got["keep"].endswith("." * 14)
    assert got["leave_out"] == got["reviewed"] == NEVER_ACCEPTED


def test_real_change_is_learned_unless_nobody_accepts_it(con, learned, monkeypatch):
    """Half of the flights are gone for good from the fourth day on. Nothing is broken."""
    monkeypatch.setattr(la, "SINGLE", [])
    con.execute(f"DELETE FROM flights WHERE day >= '{TESTED[3]}' AND id % 2 = 0")
    clean = {p: la.replay(con, learned, p, TESTED, [])[0] for p in la.POLICIES}
    assert clean["leave_out"] == "..." + "H" * 35 + "E" * 18
    assert clean["keep"] == clean["reviewed"]
    assert clean["keep"].startswith("...H") and clean["keep"].endswith("." * 14)


def test_broken_batch_that_was_not_held_joins_even_with_a_reviewer(con, learned):
    learned.limits = dict.fromkeys(METRICS, 1e9)
    assert la.step(con, learned, "reviewed", START, "null_delay", 0.5) == la.ACCEPTED
    assert learned.history[START]["null_delay_rate"] == pytest.approx(0.5, abs=0.05)


@pytest.mark.parametrize("policy", la.POLICIES)
def test_day_without_rows_never_joins(con, learned, policy):
    con.execute(f"DELETE FROM flights WHERE day = '{START}'")
    assert la.step(con, learned, policy, START) == la.HELD
    assert START not in learned.history


def test_keep_gives_the_answers_of_the_program(con, learned):
    """The program reads the whole dataset first. The replay learns day by day."""
    for change, where in {
        "origin = 'NEW', distance = 77": f"day >= '{TESTED[3]}' AND id % 50 = 0",
        "origin = 'NEW', distance = 99": f"day > '{TESTED[3]}' AND id % 100 = 0",
        "destination = NULL": "id % 999 = 0",
        "distance = 88": f"day = '{TESTED[3]}' AND id % 200 = 0",  # two distances on the first day
        "delay = NULL": f"day >= '{TESTED[20]}' AND id % 10 = 0",
        # Passes only with the limit that was learned from a worse day.
        "distance = 5": f"day = '{LEARNING[9]}' AND id % 20 = 0 OR day = '{START}' AND id % 40 = 0",
    }.items():
        con.execute(f"UPDATE flights SET {change} WHERE {where}")
    con.execute("DROP TABLE airports; DROP TABLE routes")
    prepare(con)
    known = tables(con)
    full = HistoryDetector({d: profile(con, d.isoformat()) for d in DAYS})
    full.calibrate(LEARNING)
    answers = "".join(la.decide(full, d, full.history[d]) for d in TESTED)
    assert answers[0] == "." and answers.count("H") > 3

    clean, single, _ = la.replay(con, copy_until(full, START), "keep", TESTED, [])
    assert clean == answers
    assert tables(con) == known
    assert single[("truncated", 0.5)] == "H" * len(TESTED)


def copy_until(det, day):
    other = HistoryDetector({d: v for d, v in det.history.items() if d < day})
    other.limits = det.limits
    return other


def test_trying_a_fault_leaves_no_trace(con, learned):
    la.forget(con, START)
    known, before = tables(con), dict(learned.history)
    first = la.lasting(con, learned, "keep", START, "renamed_codes", 0.5)
    assert tables(con) == known
    assert learned.history == before
    assert la.lasting(con, learned, "keep", START, "renamed_codes", 0.5) == first


def test_replay_tries_faults_on_the_way_without_changing_it(con, learned, monkeypatch):
    con.execute(f"UPDATE flights SET origin = 'NEW' WHERE day >= '{TESTED[1]}' AND id % 50 = 0")
    monkeypatch.setattr(la, "LENGTH", 2)
    monkeypatch.setattr(la, "LASTING", [("renamed_codes", 0.5), ("renamed_codes", 1.0)])
    test = TESTED[:4]
    clean, single, runs = la.replay(con, learned, "keep", test, test[:3])
    assert clean == ".H.."  # NEW is known on the day after it was first seen
    assert set(single) == {("truncated", 0.05), ("truncated", 0.5)}
    # The first run is held on its second day too, because NEW arrives on that day.
    assert runs[("renamed_codes", 0.5)] == ["HH", "H.", "H."]
    assert runs[("renamed_codes", 1.0)] == ["HH", "H."]  # only every second start day


def test_starts_cover_every_weekday_and_the_last_run_fits():
    for year, gap in la.GAPS.items():
        first = TEST[0].replace(year=year)
        starts = [first + timedelta(days=i * gap) for i in range(la.STARTS)]
        end = TEST[-1] if year == 2001 else date(year, 12, 31)
        assert {d.weekday() for d in starts} == set(range(7))
        assert starts[-1] + timedelta(days=la.LENGTH - 1) <= end


def test_summary_worked_out_by_hand():
    clean = ".HHH.E" + "." * 44
    cut = "HHHHHH" + "H" * 11 + "." * 33
    runs = {
        ("null_delay", 0.1): ["H" * 7 + "." * 35, "H" * 28 + "E" * 14],
        ("null_delay", 1.0): ["." * 42, "H" * 42],
    }
    got = la.summary(clean, {("truncated", 0.5): cut}, runs, [0, 4])
    assert (got["clean_held"], got["clean_stopped"], got["clean_longest_run"]) == (4, 1, 3)
    assert got["clean_same_days"]["held"]["1-7"] == round(5 / 14, 4)
    single = got["single"]["truncated|0.5"]
    assert (single["held"], single["passed_when_clean"], single["held_of_those"]) == (17, 46, 13)
    small = got["lasting"]["null_delay|0.1"]
    assert small["held"] == {"1-7": 1.0, "8-14": 0.5, "15-28": 0.5, "29-42": 0.5}
    assert small["stopped_days"] == {"1-7": 0, "8-14": 0, "15-28": 0, "29-42": 14}
    assert small["first_accepted_day"] == [8, None]
    assert got["lasting"]["null_delay|1.0"]["first_accepted_day"] == [1, None]
    assert got["lasting_all_faults"]["0.1"] == {k: small[k] for k in ("held", "stopped_days")}
