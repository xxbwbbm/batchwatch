"""Turn one batch into a small set of numbers that describe its health."""

import duckdb

from .faults import broken_batch_sql

# metric -> (label, smallest change that is worth an alert)
METRICS = {
    "rows": ("Rows received", 150),
    "duplicate_rate": ("Duplicate rows", 0.002),
    "null_delay_rate": ("Empty delay", 0.002),
    "wrong_day_rate": ("Rows from another day", 0.002),
    "unknown_airport_rate": ("Unknown airport codes", 0.002),
    "route_mismatch_rate": ("Distance missing or not that of the route", 0.002),
    "delay_median": ("Median delay, minutes", 1.0),
    "delay_extreme_rate": ("Delays over 5 hours", 0.002),
    "distance_median": ("Median distance, miles", 5.0),
    "night_rate": ("Departures from midnight to 5 a.m.", 0.002),
    "evening_rate": ("Departures after 6 p.m.", 0.004),
}

# What usually causes each alert, shown next to it as a first place to look.
HINTS = {
    "rows": "Partial load, or a repeated one",
    "duplicate_rate": "The same rows were loaded twice",
    "null_delay_rate": "A source column stopped arriving",
    "wrong_day_rate": "Old rows were sent again",
    "unknown_airport_rate": "The code format changed upstream",
    "route_mismatch_rate": "The unit of distance changed",
    "delay_median": "The unit of delay changed, or a hard day for flights",
    "delay_extreme_rate": "The unit of delay changed, or a hard day for flights",
    "distance_median": "The unit of distance changed, or a different mix of routes",
    "night_rate": "Time zone problem, or late flights running past midnight",
    "evening_rate": "Time zone problem, or the end of the file is missing",
}


def profile(
    con: duckdb.DuckDBPyConnection, day: str, fault: str | None = None, share: float = 0.0
) -> dict[str, float]:
    row = con.execute(
        f"""
        WITH batch AS ({broken_batch_sql(day, fault, share)}),
        joined AS (
            SELECT b.*, o.code IS NULL OR d.code IS NULL AS unknown_airport,
                   r.distance IS NOT NULL
                   AND coalesce(abs(b.distance - r.distance) > 1, true) AS route_mismatch
            FROM batch b
            LEFT JOIN airports o ON o.code = b.origin AND o.first_day < DATE '{day}'
            LEFT JOIN airports d ON d.code = b.destination AND d.first_day < DATE '{day}'
            LEFT JOIN routes r ON r.origin = b.origin AND r.destination = b.destination
                              AND r.first_day < DATE '{day}'
        )
        SELECT count(*),
               1 - count(DISTINCT (ts, delay, distance, origin, destination)) / count(*),
               avg((delay IS NULL)::INT),
               avg((ts::DATE <> DATE '{day}')::INT),
               avg(unknown_airport::INT),
               avg(route_mismatch::INT),
               median(delay),
               coalesce(avg((abs(delay) > 300)::INT), 0),
               median(distance),
               avg((hour(ts) < 5)::INT),
               avg((hour(ts) >= 18)::INT)
        FROM joined
        """
    ).fetchone()
    if not row[0]:
        return {"rows": 0.0} | {m: 0.0 for m in METRICS if m != "rows"}
    return {m: float(v) if v is not None else 0.0 for m, v in zip(METRICS, row)}
