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

## On data it has never seen

Everything above comes from one dataset. This test uses two others: all flights that left New York in
2013 and in 2023, about 900 and 1,160 rows a day instead of 16,600. The plan was fixed before the
first run. Limits are learned on the same calendar dates as in 2001, then 23 April to 31 December
(253 days) is checked. Nobody knows which of these days had broken data, so they are "held", not
"false alarms".

Shares are of all days. In brackets: only days that are not held when nothing is broken, which is the
fairer number.

| | Days held, nothing broken | Last 5% of the file missing | 5% of delays in seconds | 5% of rows with a shifted clock |
|---|---|---|---|---|
| 2001, history | 8 of 69 (12%) | 71% (67%) | 100% (100%) | 100% (100%) |
| 2013, limits from 2001 | 47 of 253 (19%) | 25% (10%) | 100% (100%) | 60% (50%) |
| 2013, limits learned again | 20 of 253 (8%) | 11% (4%) | 64% (61%) | 19% (12%) |
| 2013, fixed limits | 132 of 253 (52%) | 43% (11%) | 99% (98%) | 55% (5%) |
| 2023, limits from 2001 | 85 of 253 (34%) | 70% (57%) | 92% (89%) | 62% (43%) |
| 2023, limits learned again | 25 of 253 (10%) | 11% (3%) | 17% (8%) | 10% (0%) |
| 2023, fixed limits | 46 of 253 (18%) | 21% (3%) | 22% (5%) | 11% (1%) |

- **What held up:** after learning its limits again it holds 8 to 10% of days, far fewer than fixed
  limits. The other five faults are caught on every day from 2% of rows upwards, in both years.
- **Limits do not travel.** With the limits from 2001 it holds 19% and 34% of days.
- **Small feeds hide small faults.** With 5% of the file gone it holds hardly more days than it holds
  anyway.
- **A bad period blinds it.** In June and July 2023 so many flights were cancelled that large drops
  began to look normal. Later that summer a file with half its rows missing would have passed on 9 days.

[More on this test](docs/other-years.md): a second set-up, every held day looked at, two corrections to
the plan, and three errors found in the weather table of nycflights23.

```bash
pip install -e ".[years]"            # adds rdata, which reads R files (Python 3.11 or newer)
python -m batchwatch.other_years     # 7 to 14 minutes, downloads 11 MB, writes docs/other_years.json
```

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

- The faults are invented, and all three datasets are US flights. Results on another pipeline will
  differ.
- The limits and the smallest changes fit one feed. A new feed needs its own, and on a feed of about
  1,000 rows a day small faults go unnoticed.
- A run of bad days widens what counts as normal for the next four weeks.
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

Flights from New York in 2013 and 2023 and the weather at the three airports, from the R packages
[nycflights13](https://github.com/tidyverse/nycflights13) and
[nycflights23](https://github.com/moderndive/nycflights23), both CC0. Their sources are the same
Bureau of Transportation Statistics and the Iowa Environmental Mesonet. Cancelled and diverted
flights are left out, because the 2001 data has none. Both packages are read at a fixed commit and
checked against a checksum.
