# The rebuilt cricket models against the published ones: results

Declared in [cricket-sized-declaration-2026-12-28.md](cricket-sized-declaration-2026-12-28.md). Each format is frozen by a commit and then run once; this page grows as they are run.

## ODIs, December 29, 2026: the rebuilt model replaces the published one

Frozen at commit `604128c`. Sixteen fits, each on what was bowled before a half-year began; every men's ODI of 2019 to 2026 that followed, simulated 4,000 times by both models.

| Measure (lower is better) | On | Published | Rebuilt | Difference, 95% interval |
|---|---|---|---|---|
| First rule: log loss a delivery | 455,037 deliveries | 1.3395 | 1.3318 | −0.0077 [−0.0082, −0.0072] |
| Second rule: winner, decided matches | 901 matches | 0.636 | 0.620 | −0.015 [−0.025, −0.006] |
| Second rule: range quoted for the first innings, runs | 853 innings | 32.3 | 31.3 | −1.02 [−1.56, −0.48] |

The first is below zero and nothing in the second is above it, so the rebuilt model goes in. All three intervals lie wholly below zero: it is *better* on each. It was better on
deliveries in every one of the sixteen half-years.

**Context, which decided nothing.**

* **Where the gain is.** Two associates: 0.670 against 0.707, −0.037 [−0.056, −0.018], 322 matches. Two full members: 0.614 against 0.616, −0.003 [−0.013, +0.007], 509 matches. For
  the matches with the most betting on them the gain is not clear.
* **Other forecasts.** Elo 0.632, a coin 0.693. With half of Elo mixed in where an associate plays, as published: 0.617 against 0.623, −0.006 [−0.013, +0.001]. Beside Elo the rebuilt
  model takes a weight of 0.63 ± 0.18 and Elo 0.34 ± 0.13; the published one took 0.32 and 0.52.
* **Spread.** The best stretch of the log-odds is 1.04 ± 0.10 (published 0.86 ± 0.09). The 5-95% range held 89.9% of first innings (86.3%), and the mean forecast was 0.4 runs too high (5.7 too low).
* **Toss known:** 0.616 against 0.635, −0.018 [−0.028, −0.009].
* **Home sides** were given 56.5% by both models and won 62.0% of 669. This is the plainest fault left.
* **Favourites at 90% or more** were given 94.8% and won 88.0%, but on 25 matches.
* **Prices.** Against 250 closing prices −0.014 [−0.040, +0.011]: [not shown to beat them](cricket-odi-closing-odds-2026-12-28.md). On 82 ODIs priced by Kalshi and Polymarket three hours before
  the start, −0.017 [−0.056, +0.021].

These matches are no longer fresh. A later change to the ODI model can be looked at on them, but not confirmed by them.

Files: `data/backtest/odi/sized.json` (every number here, with the commit that made it), `sized_balls.csv`, `sized_matches.csv`, `sized_misses.csv`, `sized_calibration.json`. The scoring of
deliveries and the context ran at the same moment and one overwrote the other's entry in `sized.json`; the lost entry was put back from the run's own log, not run again.
