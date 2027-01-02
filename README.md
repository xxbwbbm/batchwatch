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
| Held when the last 5% of the file is missing | 49 of 69 | 26 of 69 |
| The same, without the days held anyway | 41 of 61 | 17 of 53 |
| Held when the last 1% of the file is missing | 8 of 69 | 12 of 69 |
| The same, without the days held anyway | 0 of 61 | 3 of 53 |
| All 8 faults at 10% of rows or more | every day | every day |

Both methods learned their limits on the same 56 earlier days. Six of the eight faults are caught at
every size tested by both methods, because one metric exposes each of them directly. Losing 1 to 2%
of the file goes almost unnoticed.

Fewer false alarms alone would not need history. Fixed limits made 10% wider hold 9 clean days, but
then a file without its last 5% is held on 16 days instead of 49. The gain from history is that it
finds more at about the same number of false alarms. The 10% was chosen after seeing the test days, so
this shows the trade and is not a second baseline. With only 69 days, 8 against 16 is weak evidence by
itself (exact McNemar test, p = 0.08).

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
   confirms that the web demo gives the same answers as the last saved Python results.

A batch with no rows is always held. If there is too little history to compare with, the check stops
with an error instead of accepting the batch. Days without rows are left out of the history.

## Limits

- One dataset, and the faults are invented. Results on another pipeline will differ.
- Memorial Day weekend is held. `batchwatch check` points out the nearby holiday but does not let the
  batch through, because a real fault can happen on a holiday too.
- Real but unusual days, such as those with many long delays, are held too.
- It was measured with 8 weeks of history followed by 8 weeks for learning the limits. Less than that
  was not measured.
- **A fault that stays becomes normal.** Held batches still join the history. In a test with faults
  that never stopped, most were accepted from day 15. New airport codes were accepted on day 2,
  because by then they had been seen before.
- The limits trust the 56 learning days. One broken day among them can hide the same fault later.
- Batches are cut by the date inside the rows. Real late rows and shifted clocks would land in another
  day's batch, so for those two faults the results only hold if each file is checked as it arrives.
- Faults that leave all 11 metrics alone pass. Delays with the wrong sign and swapped origin and
  destination were not noticed even when every row was affected.

## Coming soon

- Learning what past holidays looked like, measured on data from several years
- Reading batches from a real source on a schedule, with an alert to Telegram
- A page that keeps the decisions people made on held batches

## Data

Flight records from the US Bureau of Transportation Statistics, through
[vega-datasets](https://github.com/vega/vega-datasets) (`flights-3m.parquet`, a sample of 3 million
rows, January to June 2001).
