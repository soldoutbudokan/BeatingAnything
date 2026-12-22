# IPL walk-forward against closing odds, 2015 to 2026

December 22, 2026. For each season the ball model is fitted on T20 deliveries dated before that season's first IPL match, and
every full-length match with a winner is forecast twice: before the team news, and with the toss and the players known. The
2015 to 2022 matches are the test: nobody had scored them when the rules were set
(`reports/cricket-ipl-walkforward-2015-2022-declaration-2026-12-21.md`, second amendment). The 2023 to 2026 matches are where the
faults were found, so they are not evidence for the repairs.

**In short**

* With the toss known the model cannot be told from the closing odds: -0.002 [-0.017, +0.014] on 574 matches, both runs together.
* Neither beats a coin. The closing odds score 0.6934 on those matches, a coin 0.6931: +0.000 [-0.011, +0.011].
* The model's chances are too far from a half. Sides it gave 60% or more before the news won half of the time.
* Correcting the ratings through a season for what they have missed passed its test on deliveries. It does not measurably move
  the match chances.

## Results

| Log loss | 2015-22, before the team news | 2015-22, toss known | 2023-26, before | 2023-26, toss known |
|---|---|---|---|---|
| As first built | 0.7061 | 0.6928 | 0.7075 | 0.7008 |
| Bowling plans and Impact Player repaired | 0.7094 | 0.6924 | 0.7006 | 0.7062 |
| **With the season's corrections too** | 0.7057 | 0.6932 | 0.6893 | 0.6946 |
| The same at half size | 0.6953 | 0.6871 | 0.6889 | 0.6895 |
| Elo on IPL results | 0.7074 | | 0.6958 | |
| Closing odds (377 and 197 matches) | | 0.6954 | | 0.6896 |
| A coin | 0.6931 | 0.6931 | 0.6931 | 0.6931 |

A difference below is better or worse only if its interval excludes zero (95% unless marked, 10,000 resamples of matches).

| # | Quantity | Result | Rule | Verdict |
|---|---|---|---|---|
| N1 (primary) | slope of the misses on the corrections, 114,993 deliveries | 0.65 [0.51, 0.78] | above 0.5 | the corrections stay |
| N2 | corrected minus plans alone, before the news | -0.004 [-0.014, +0.007] | a veto if above zero | no veto |
| N3 | corrected minus closing odds, toss known, 377 matches | -0.004 [-0.024, +0.016] | behind if above zero | not behind |
| | the same before the news | +0.012 [-0.006, +0.030] | | |
| N4 | calibration slope, before the news | 0.12 [-0.37, 0.62] | too confident if below 1 | too confident |
| | the same, toss known | 0.49 [0.08, 0.94] | | too confident |
| N5 | half size minus full, toss known, 97.5% | -0.006 [-0.018, +0.006] | adopted if below zero | not adopted |
| | the same before the news | -0.010 [-0.020, -0.001] | context | |

**What the corrections are made of** (slope on 2015 to 2022; 1 is the right size, below 0.5 a correction does more harm than good):
a batter's own misses since the season began 0.84 [0.63, 1.05]; bowlers with a thin or domestic record
0.55 [0.37, 0.73]; batters with one 0.39 [-0.03, 0.82]. They were tested together, as declared, and stay together.

**Calibration, all 742 matches.**

| Favourite given | Before the news: matches | said | won | Toss known: matches | said | won |
|---|---|---|---|---|---|---|
| 0.50 to 0.55 | 335 | 52% | 48% | 284 | 53% | 55% |
| 0.55 to 0.60 | 249 | 57% | 59% | 217 | 57% | 56% |
| 0.60 to 0.65 | 110 | 62% | 52% | 148 | 62% | 56% |
| 0.65 to 0.70 | 36 | 67% | 44% | 56 | 67% | 62% |
| 0.70 or more | 12 | 73% | 50% | 37 | 75% | 54% |
| **All** | 742 | 56% | 52% | 742 | 58% | 56% |

**Beside Elo and a coin, all 742 matches** (context): model minus Elo -0.003 [-0.018, +0.011] before the news and
-0.009 [-0.026, +0.008] with the toss known; minus a coin +0.006 [-0.006, +0.019] and +0.001 [-0.015, +0.016].
At half size it is ahead of Elo with the toss known, -0.015 [-0.028, -0.002]; that says little, since Elo on IPL results does
not beat a coin either (+0.010 [-0.003, +0.023]).

**2026 against captured prices** (seen matches). Corrected model minus Betfair: -0.018 [-0.043, +0.008] before the news and -0.004
[-0.039, +0.033] with the toss known, 69 matches. Minus Pinnacle: -0.014 [-0.039, +0.013] on 67 and -0.009 [-0.048, +0.032] on 68.

**The first build**, whose rules were declared before the faults were found (X1 to X3): not told from the closing odds,
-0.003 [-0.023, +0.017]; too confident in both states; its shrink missed its bar,
-0.004 [-0.023, +0.015] at 97.5%.

## What was repaired

A fresh reviewer who saw only 2023 to 2026 found these.

* **Bowling plans.** A bowler's usual overs left out matches in which he did not bowl, and a man without an IPL match got none.
  3.2 of a side's 20 overs went to the wrong man.
* **The Impact Player.** The toss-known forecast knew who came on later.
* **Ratings that stood still all season.** `models/ipl/form.py` now adds three corrections before each match, from deliveries bowled
  before it: what the ratings missed for five groups of men in earlier seasons, a batter's own miss this season, and the season's
  scoring level.

## Why the older numbers looked better

The method page used to quote 0.6929 with the toss known over 2024 to 2026, and 0.678 against Betfair's 0.692 in 2026. The
walk-forward's first build gives 0.7083 for 2026. The old run rated players with a model fitted to June 2025 but described them
(role, leagues played, experience) with a table built on data to November 2026, that season included. Put back into the
walk-forward, that table alone accounts for 0.015 of the 0.030 gap (standard error 0.011). The parameter files behind 2024 and 2025
were written by no script in this repository.

## What this does not settle

* **A small edge.** The gap to the closing odds varies by about 0.2 a match. A gap of 0.01 needs some 3,000 matches to show, and the
  IPL plays about 70 a year.
* **Hindsight that remains.** The model's design, its settings (chosen on deliveries after June 2025) and the simulator were settled
  long after these seasons. Bowling types come from a classifier trained on deliveries to 2026.
* **The closing odds.** They come from a third-party file with no licence and no quote times, a copy of OddsPortal's pages. Only
  summary numbers are kept here. Rows whose margin is negative cannot be real books and are left out. Betfair's own files would
  replace it with dated trades (`reports/cricket-odds-sources-2026-12-20.md`).

## Checks

* A script that shares no code with the repository read Cricsheet's files, the odds file and the forecasts, and reproduced the
  losses, N2 to N5, and every date, side and winner. N1 came out the same by a second route (0.646, standard error 0.068).
* 463 of the 468 matches of 2015 to 2022 are here: five have a side with no earlier match, so no lineup can be projected.
* The full output is `reports/cricket-ipl-walkforward-2015-2022-2026-12-22.json`; the forecasts are
  `data/backtest/ipl/forecasts_repaired.csv`, without prices.

## Run it again

```bash
python -m models.ipl.walkforward fit 2015 2016 2017 2018 2019 2020 2021 2022 2023 2024 2025 2026
```

```bash
python -m models.ipl.walkforward repaired 2015 2016 2017 2018 2019 2020 2021 2022 2023 2024 2025 2026
```

```bash
python -m models.ipl.walkforward repaired
```

```bash
python -m models.ipl.market.walkforward_score PATH_TO_CLOSING_ODDS_CSV --repaired
```

A season takes 5 to 25 minutes to fit on two cores and about five minutes to forecast at 4,000 simulations a match.
