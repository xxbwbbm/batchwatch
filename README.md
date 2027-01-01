# Batchwatch

![status: demo](https://img.shields.io/badge/status-demo-ffd21f) ![next version: coming soon](https://img.shields.io/badge/next%20version-coming%20soon-555)

Status: **demo**. The checker, the measurements and the web demo work today, on a fixed dataset.
**Coming soon:** a live version that checks real feeds every day.

Batchwatch checks each daily data batch before it is used. It compares the batch with the same
weekday in recent weeks and holds it if something looks broken: missing rows, repeated rows, a
changed unit, a shifted clock.

`docs/` holds an interactive demo where you break a day of real flight data and see what is caught.

![Batchwatch demo: a day of flight data with the end of the file missing is held, with the reason](docs/demo.png)

## Results

Measured on 69 days that were not used to set the limits (23 April to 30 June 2001).

| | Compared with history | Fixed limits |
|---|---|---|
| Clean days held by mistake | 8 of 69 | 16 of 69 |
| Caught when the last 5% of the file is missing | 71% | 38% |
| Caught when the last 1% of the file is missing | 12% | 17% |
| Caught for all 8 faults at 10% of rows or more | 100% | 100% |

Both methods learned their limits on the same 56 earlier days. At 1 to 2% of missing rows, neither
does much better than its own false-alarm rate. Six of the eight faults are caught at every size
tested by both methods, because one metric exposes each of them directly. The gain from using history
is mainly fewer false alarms.

## Run it

```bash
pip install -e ".[dev]"
batchwatch check --day 2001-05-14                                # ACCEPT, exit code 0
batchwatch check --day 2001-05-14 --inject km_units --share 0.1  # HOLD, exit code 1
batchwatch check --day 2001-05-14 --json                         # same check, for other tools
batchwatch evaluate                                              # repeat the measurement, about 1 minute
pytest
python -m http.server -d docs                                    # demo at http://localhost:8000
```

The first run downloads the dataset (13 MB) and verifies its checksum.

`--json` prints `day`, `decision` (`accept` or `hold`), `injected`, `alerts` and `nearby_holiday`.
Each alert has its `metric`, `label`, `value`, `expected`, `score` (above 1 is past the limit) and
`hint`. The exit codes stay the same. A crash also exits with code 1 but prints no JSON, so read
`decision` rather than relying on the exit code alone.

## How it works

1. `profile.py` turns a batch into 11 metrics with one DuckDB query. Airports and route distances are
   compared only with earlier days.
2. `detect.py` takes the median of the same weekday over the last 6 weeks as the expected value. The
   allowed movement comes from the median surprise over the last 28 days, so a noisy metric gets more
   room than a stable one.
3. `faults.py` breaks batches in 8 repeatable ways, at 6 sizes.
4. `evaluate.py` runs all 3,312 broken batches and writes the demo data. `tests/demo_matches.cjs`
   confirms the web demo gives the same answers as the Python code.

## Limits

- One dataset, and the faults are invented. Results on another pipeline will differ.
- Memorial Day weekend is held. `batchwatch check` points out the nearby holiday but does not let the
  batch through, because a real fault can happen on a holiday too.
- Real but unusual days, such as those with many long delays, are held too.
- It needs about 8 weeks of history before the first check is useful.

## Coming soon

- Learning what past holidays looked like, measured on data from several years
- Reading batches from a real source on a schedule, with an alert to Telegram
- A page that keeps the decisions people made on held batches

## Data

Flight records from the US Bureau of Transportation Statistics, through
[vega-datasets](https://github.com/vega/vega-datasets) (`flights-3m.parquet`, a sample of 3 million
rows, January to June 2001).
