# IPL walk-forward, 2015 to 2022: declaration

December 21, 2026, 22:06 UTC. Written after the first run (2023 to 2026) was scored and before any season below was
fitted or forecast. The first run's rules are in `reports/cricket-ipl-walkforward-declaration-2026-12-21.md`; whatever
is not changed here stands.

## Why

The first run left two things open.

* The model scored level with the closing odds, but on 197 matches the 95% interval is 0.027 either side of zero.
* Its chances are too far from a half. The calibration slope is 0.33 [-0.21, 0.91] with the toss known and
  -0.01 [-0.71, 0.70] before the team news. Neither interval reaches 1.

The first run began in 2023 only because the lineup projection assumed twelve a side. With eleven a side before that
season, the closing-odds file reaches back much further.

## Seasons

* **2015 to 2022**: 468 full-length matches with a winner, 381 of them with a usable closing price (50, 44, 43, 49, 49,
  48, 44 and 54 by season). Earlier seasons would be fitted on fewer than 300,000 deliveries, so the run stops there.
* A match where one side has no earlier match this season or last (new or returning franchises) has no projected
  lineup and is left out, in both states. The number is reported.

## Forecasts

As in the first run, with these differences:

* a side is eleven, and nobody is added to the list of players who took part;
* Elo's settings are tuned on 2012 to 2014 and frozen for the whole block;
* the first fit (2015) starts cold, and each later one from the season before.

**Two fixes for the spread**, both fixed here:

* **Shrink.** The model's log odds times a constant. The constant is the calibration slope of the first run's 279
  matches, both states stacked (one number for both states). It is not refitted on the new seasons.
* **Held-out shocks.** The match and innings shocks are now sized on how far innings landed from a model that had been
  fitted on them. Here they are sized on held-out innings: for each season, the innings of the other eleven seasons
  (2015 to 2026), each predicted by its own fold, with the season's mean miss taken out. The recipe is otherwise the
  published one and the direction stays the fold's own. This reads scores, not results.

## Tests and pass rules

Paired by match, 95% percentile intervals, 10,000 resamples of matches, seed 0. A difference is better or worse only if
its interval excludes zero.

| # | Quantity | Matches | Reading |
|---|---|---|---|
| X1 (primary) | model, toss known, minus closing odds | new seasons with a price | the first run's T1 on fresh matches. Pooled with the first run beside it, as an estimate: 197 of those matches have been seen |
| X2 | calibration slope, each state | new seasons | the overconfidence repeats if the interval lies wholly below 1 |
| X3 | shrunk minus model, toss known (before the news beside it) | new seasons | the fix passes if the interval lies wholly below zero |
| X4 | held-out shocks minus model, toss known (before the news beside it) | new seasons | as X3 |
| X5 | the first run's T2, T3 and T4 | new seasons, and pooled | context |

Two fixes are tried, so X3 and X4 also carry 97.5% intervals. For context only: the constant fitted on the new seasons
applied to the first run, and held-out shocks on the first run.

**What follows.** A fix that passes becomes an option in `models/ipl/process.py`, off unless asked for. If neither
passes, nothing changes, whatever X2 says. No other fix is tried on these matches in this run.

**What it can show.** The first run's difference from the closing odds varies by 0.197 a match. With 381 matches the
interval for X1 should be about 0.020 either side, and 0.016 pooled.

## What is not walk-forward

As in the first run: the design, the settings in `hyper.json` (chosen on deliveries after 1 June 2025) and the
simulator were settled long after these seasons. Bowling types come from a classifier trained on deliveries to 2026.
Held-out shock sizes for a season use later seasons' scores too.

## Already seen

* All of the first run's results.
* The closing odds against a coin in 2015 to 2019 (+0.0020 on 244 matches) and 2020 to 2022 (+0.0025 on 146), from
  `reports/cricket-odds-sources-2026-12-20.md`.
* The number of priced matches by season.
* No forecast of a season before 2023 has been made with this model.
