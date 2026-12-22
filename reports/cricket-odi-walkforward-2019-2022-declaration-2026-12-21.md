# ODI walk-forward, 2019 to 2022: declaration

December 21, 2026, 23:41 UTC. Written before any fold below was fitted or forecast. The first run (2023 to 2026) and
its rules are in `reports/cricket-odi-walkforward-2026-12-21.md` and the declaration beside it. What is not changed here
stands.

## Why

The first run left one clear fault and three leads.

* **The fault.** The simulated range for a first innings is too narrow: the 90% range held 84.6% of 495 innings
  [81.4, 87.8]. Shocks sized on held-out innings brought it to 90.1%, but totals carried no pass rule.
* **The leads**, all noticed after the fact: an even blend with Elo beats the model when an associate side plays (-0.028
  [-0.055, -0.002]); home sides won 5.0 points more often than quoted [0.3, 9.6]; the forecast first innings was 8.5
  runs low [2.3, 14.4].

Eight earlier folds give fresh matches to test them on.

## Matches and forecasts

* **Folds**: `h2019a` to `f2022`, half-year cut-offs from 1 January 2019 to 1 July 2022. They hold 371 ODIs with a winner
  or a tie (86, 38, 31, 12, 26, 34, 71 and 73), 137 of them with an associate side.
* **Fit, ratings, simulation, score**: the first run's code and settings. `h2019a` starts cold, each later fold from
  the one before. The limit is 800 iterations, not 600, since two folds of the first run hit 600.
* **Elo**: tuned on ODIs from 2008 to 2018 for this block. The first run's Elo stands for 2023 to 2026.
* **Two builds**: the base, with the published recipe's shock sizes, and `shock`, with one set of sizes from the
  held-out innings of the eight folds of 2023 to 2026. Those are the innings the published build would use if it
  switched, and none of them is scored here.

## Tests and pass rules

Coverage and means of first innings: full-length first innings only (300 legal balls or all out), intervals from
resampling whole series. Log loss: before the toss, paired by match, intervals from resampling matches. 10,000
resamples, seed 0.

**R1 (primary). The range is too narrow.** It repeats if the 95% interval for the share of new innings inside the base's
90% range lies wholly below 90%.

**R2. Held-out shocks mend it.** They pass if all four hold:

* a. R1 repeats;
* b. with `shock`, the 95% interval for the share of new innings inside the 90% range includes 90%;
* c. the win chances are not worse: `shock` minus base in log loss, both runs together (897 ODIs), has an upper 95% limit
  below +0.003 (the model's margin over a coin is 0.058);
* d. the interval score is not worse: `shock` minus base on new innings does not have a 95% interval wholly above
  zero. The interval score of a 90% range is its width, plus 20 runs for each run by which the total falls outside.

**R3 to R5. The three leads**, on new matches only. Each is confirmed if its 98.3% interval (three leads) leaves out
zero on the side the first run found. The 95% interval is shown beside it.

| # | Quantity | Confirmed if |
|---|---|---|
| R3 | even blend with Elo minus the model, ODIs with an associate side | wholly below zero |
| R4 | home sides: won minus quoted | wholly above zero |
| R5 | first innings: forecast minus actual, in runs | wholly below zero |

**R6. Context.** The first run's differences (model minus Elo, model minus a coin, blend minus model) on the new matches
and on both runs together; coverage of the 50% range; everything above on both runs together.

## What follows

* If R2 passes, I write the sizes from all sixteen folds to a file the published ODI build can read, **switched off**,
  and ask the owner. It would change the ranges on the ODI page.
* If R3 is confirmed, the schedule gets an option to blend ODIs with an associate side, off unless asked for.
* R4 and R5 change nothing here. A confirmed one becomes a fault to fix, under a declaration of its own.
* Nothing else is tried on these matches in this run.

## What it can show

With about 345 innings the interval for coverage is 4 points either side: if the true share is 85%, R1 should repeat
about three times in four. R3 is weak: with 137 matches a true gain of 0.028 would be confirmed about one time in five.

## What is not walk-forward

As in the first run: the half-life, the penalties and the simulator's design were settled on data to 2026, and bowling
types come from a classifier trained on deliveries to 2026. The held-out shock sizes come from later seasons, on
purpose. The XIs, batting orders and overs bowled are the real ones.

## Already seen

* Everything in the first run's report.
* Results of 2019 to 2022 ODIs, through the first run's Elo, which was tuned on 2008 to 2022.
* The number of ODIs in each fold.
* No fold before 2023 has been fitted for ODIs, and no walk-forward forecast of these matches exists.

## Clarification, December 21, 23:43 UTC

Written while the first fold was being fitted; nothing had been forecast. R4 resamples matches, as in the first run; R1,
R2b, R2d and R5 are about first innings and resample whole series. The scoring code is
`models/intl/backtest/odi_early.py`, committed with this note.

## Amendment, December 21, 23:50 UTC

Written after the first fold was fitted and before anything was simulated or forecast. The published recipe sizes the
base's shocks on in-sample deliveries since 1 January 2019. A fold cut off on that day has none, and the build stopped
there. For these eight folds the window is the four years before the cut-off, which is what the first run's earliest
fold had (2019 to 2022). The first run's folds and the published build do not change.

`h2019a` reached its solution from a cold start in 649 iterations. It is run again from that solution to finish the
build.

## Second amendment, December 22, 00:14 UTC

Written while the folds were being fitted; none had been simulated, so no forecast existed. A second reader went over the
declaration and the code. What changed:

* **R5 is decided on the eight fold means.** The first run's error in the first innings swings from half-year to half-year,
  from 38 runs high to 31 low, more than chance allows. Resampling series hides that: in a simulation with the same swings
  and no error on average, it confirmed R5 10% of the time, where 0.8% was promised. A t interval on the fold means,
  weighted by their size, did so 1.6% of the time. R5 is confirmed only if that interval, at 98.3%, lies wholly below zero.
  The interval from series stands beside it. On fold means the first run's own lead is [-18.7, +1.7]: it was weaker than its
  report said.
* **What a pass of R2 means.** Part b asks only that 90% is not ruled out. If the wider ranges really held 87.5%, parts a, b
  and d would still pass together about half the time. So a pass will be called "90% not ruled out", with the lower limit
  beside it, not "mended". Part c leans on the first run, whose ODIs were already seen at -0.003: a true cost of 0.003 on
  the new ones would still pass 57% of the time. Part c on the new ODIs alone will stand beside it.
* **Already seen, one line missing.** The first run's declaration quotes a reviewer's figure on 350 ODIs of 2019 to 2022: the
  overs really bowled, minus projected ones, -0.004 [-0.015, +0.007]. No test here rests on it.
