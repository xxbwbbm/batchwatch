"""Break a clean batch in a controlled way, so detection can be measured.

Every fault takes the share of rows to affect. Rows are picked by hashing their id, so the
same day, fault and share always give the same broken batch.
"""

FAULTS = {
    "truncated": "The file is cut off, so the last part of the day is missing",
    "duplicated": "Some rows are loaded twice",
    "null_delay": "Delay is empty for some rows",
    "km_units": "Distance arrives in kilometres instead of miles",
    "seconds": "Delay arrives in seconds instead of minutes",
    "renamed_codes": "Origin airport codes arrive in a new format",
    "utc_shift": "Departure times arrive 7 hours late, as if converted to another time zone",
    "stale_rows": "Rows from the previous day replace part of the batch",
}
SHARES = [0.01, 0.02, 0.05, 0.10, 0.25, 0.50]


def broken_batch_sql(day: str, fault: str | None, share: float) -> str:
    base = f"SELECT * FROM flights WHERE day = DATE '{day}'"
    if fault is None:
        return base
    hit = f"hash(id, '{fault}') % 10000 < {round(share * 10000)}"
    if fault == "truncated":
        return (
            f"SELECT * EXCLUDE (pos) FROM (SELECT *, percent_rank() OVER (ORDER BY ts, id) AS pos "
            f"FROM ({base})) WHERE pos < {1 - share}"
        )
    if fault == "duplicated":
        return f"{base} UNION ALL ({base} AND {hit})"
    if fault == "stale_rows":
        yesterday = f"SELECT * FROM flights WHERE day = DATE '{day}' - 1"
        return f"({base} AND NOT ({hit})) UNION ALL ({yesterday} AND {hit})"
    changes = {
        "null_delay": f"CASE WHEN {hit} THEN NULL ELSE delay END AS delay",
        "km_units": f"CASE WHEN {hit} THEN round(distance * 1.609344) ELSE distance END AS distance",
        "seconds": f"CASE WHEN {hit} THEN delay * 60 ELSE delay END AS delay",
        "renamed_codes": f"CASE WHEN {hit} THEN 'K' || origin ELSE origin END AS origin",
        # The clock wraps around, so the batch still looks like one calendar day.
        "utc_shift": f"CASE WHEN {hit} THEN day + ((ts - day) + INTERVAL 7 HOUR) "
        f"- CASE WHEN hour(ts) >= 17 THEN INTERVAL 1 DAY ELSE INTERVAL 0 DAY END "
        f"ELSE ts END AS ts",
    }
    return f"SELECT * REPLACE ({changes[fault]}) FROM ({base})"
