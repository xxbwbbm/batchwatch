# The test on 2013 and 2023, in detail

The README has the main table. Everything here comes from `other_years.json`, written by
`python -m batchwatch.other_years`.

## Set-ups

Fixed before the first run:

- **A**: settings and limits exactly as learned in 2001.
- **B**: same settings, limits learned on 26 February to 22 April of that year. This is "limits learned
  again" in the README.
- **C**: like B, but the smallest change in rows worth an alert is 1% of a normal day (9 and 13 rows)
  instead of 150 rows, which is about 1% of a day in 2001.

| | Days held, nothing broken | Last 5% of the file missing | 5% of delays in seconds | 5% of rows with a shifted clock |
|---|---|---|---|---|
| 2013 B | 20 of 253 (8%) | 11% (4%) | 64% (61%) | 19% (12%) |
| 2013 C | 30 of 253 (12%) | 27% (19%) | 65% (60%) | 21% (11%) |
| 2023 B | 25 of 253 (10%) | 11% (3%) | 17% (8%) | 10% (0%) |
| 2023 C | 27 of 253 (11%) | 17% (10%) | 18% (8%) | 11% (0%) |

C finds a little more missing rows and still misses most of them. After the cancellations of summer 2023
it is worse: half of the file could be missing without an alert on 19 days, against 9 for B. Limits from
2001 and fixed limits caught all of those.

## The days it held

Two rules were fixed before the run: a holiday within 3 days, and bad weather at one of the three
airports (an inch of rain, a gust of 45 mph, or 3 hours with visibility under a mile).

| | Held days that fit a rule | Days that passed and fit a rule |
|---|---|---|
| 2013 B | 9 of 20 | 71 of 233 (30%) |
| 2023 B | 13 of 25 | 50 of 228 (22%) |
| 2013 A | 14 of 47 (30%) | 66 of 206 (32%) |

For A in 2013 the rules explain nothing: they fit held and passed days equally often.

B holds 23 days that neither rule fits. None of them looks like broken data.

- On 9 only the median distance moved, all in late October and early November 2013. Only 3% of New York
  flights are between 764 and 900 miles long, so a few changed flights move the median by 60 miles or
  more. The median distance is a poor metric for this feed.
- On 9 at least 10% of the flights were cancelled. This check was added after seeing the results.
- On 3 a seasonal or new destination appeared.
- 24 June 2023 had long delays, and on 13 May 2023 the mix of routes changed a little.

## Two corrections to the plan

Both results are in `other_years.json`.

- **Dates.** In 2001 a flight that left after midnight keeps the date it was scheduled for. The plan
  asked for the real date. With real dates the days held are the same (one more for A in 2013), but
  "rows from another day" becomes normal, and B catches 5% of old rows on only 46% and 34% of the days
  instead of 100%. The tables use the dates as in 2001.
- **Weather in 2023.** Gusts and rain are wrong in that table, so the rule almost never fits. Using the
  16 wettest and 12 windiest days instead (in 2013 the rule fits 16 and 10, and there is a tie) still
  gives 13 of 25.

The check for unknown destinations was added to the program after the first run of this test, because of
a fault found elsewhere. It added 1 held day in 2013 and 3 in 2023.

## Errors in the nycflights23 weather table

Seen at commit `ea09faf`:

- `wind_gust` is not the gust. In every row it is `wind_speed` times 1.15078, the factor from knots to
  miles per hour applied a second time.
- `precip` adds up to 11 to 13 inches for the whole year, against 35 to 44 in nycflights13. The script
  that made the table keeps only the first reading of each hour.
- `time_hour` is UTC in the weather table but New York time in the flights table, so joining the two on
  it, as the help page suggests, gives weather that is 4 or 5 hours off.
