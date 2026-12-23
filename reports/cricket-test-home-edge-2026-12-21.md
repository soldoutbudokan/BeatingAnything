# Test home edge on sixteen folds

> **Correction, 22 December 2026.** The Test forecasts scored below were simulated with the overs each bowler really bowled, which no
> forecast knows. With bowling plans from earlier Tests the simulator's two-way log loss on the 258 decided Tests of 2019 to 2026 is
> 0.6073, not 0.5985, and the half-and-half blend's 0.5869, not 0.5824; the blend is still better than the simulator alone, and neither
> is better than Elo (0.5809 with ratings frozen at each cut-off). The text below is as first written. See
> [cricket-fresh-eyes-2026-12-22.md](cricket-fresh-eyes-2026-12-22.md).

December 21, 2026. Declared first in
[cricket-test-home-edge-declaration-2026-12-21.md](cricket-test-home-edge-declaration-2026-12-21.md). Numbers come from
[cricket-test-home-edge-2026-12-21.py](cricket-test-home-edge-2026-12-21.py), which writes
[cricket-test-home-edge-2026-12-21.json](cricket-test-home-edge-2026-12-21.json). Code:
`models/intl/backtest/home_edge.py`. Nothing published changed and nothing was switched on.

The question: the model gives home sides a bigger chance than home sides have won. Is that real on 297 held-out Tests
(January 2019 to December 2026), and does any fix hold out of sample?

## Summary

* **The gap is inside the noise.** The simulator gives the home side 54.6% and home sides won 52.7% of 294 Tests with
  a home side: +1.9 points [-3.3, +7.1]. The published blend gives 55.6%: +2.9 points [-2.3, +8.0].
* **No fix passes.** Five were tried, each fitted on earlier Tests only. All five intervals include zero.
* **Most of the blend's gap is Elo's.** On decided Tests Elo runs +4.3 points over, the simulator +2.3. Elo's home
  bonus, 120 points, was set on Tests from 2008 to 2018, when home sides won more.
* **The one worth watching** is that bonus chosen again on the last four years. It falls from 160 points in 2019 to 60
  in 2026 and moves the blend by -0.0036 [-0.0094, +0.0020] two-way. If that gain is real, it takes about 640 decided
  Tests to show it; there are 258, and about 32 more a year.
* **The home gap itself will not be settled soon.** At its measured size it needs about 2,400 Tests with a home side,
  at 37 a year.

## The gap

Quoted home chance minus share won, in points, with 95% bootstrap intervals over Tests.

| Tests with a home side | n | Quoted | Won | Gap |
|---|---|---|---|---|
| Simulator, all results | 294 | 54.6% | 52.7% | +1.9 [-3.3, +7.1] |
| Simulator, decided | 255 | 63.0% | 60.8% | +2.3 [-3.2, +7.7] |
| Blend, all results | 294 | 55.6% | 52.7% | +2.9 [-2.3, +8.0] |
| Blend, decided | 255 | 64.2% | 60.8% | +3.4 [-2.0, +8.7] |
| Elo frozen at the cut-off, decided | 255 | 65.1% | 60.8% | +4.3 [-1.1, +9.6] |

The simulator's draws are level (13.2% quoted, 13.3% drawn).

| Period | n | Simulator | Blend |
|---|---|---|---|
| 2019-20 | 58 | -5.3 [-16.7, +6.0] | -4.4 [-15.8, +6.9] |
| 2021-22 | 84 | +3.6 [-6.1, +13.2] | +3.6 [-5.9, +13.1] |
| 2023-24 | 82 | +1.2 [-8.9, +11.5] | +2.8 [-7.1, +13.0] |
| 2025-26 | 70 | +6.5 [-4.3, +17.3] | +8.0 [-2.6, +18.7] |

The plan's figure (54.1% against 51.7% on 151 Tests) came from the later eight folds alone. On those folds the rebuilt
simulator is +3.6 [-3.7, +11.1]; on the earlier eight it is -0.1 [-7.4, +7.5].

By host and by visitor, 2 of 22 cells have an interval that excludes zero: Zimbabwe at home (13 Tests, 20.8% quoted, 1
win) and Ireland away (8 Tests; the host was given 66.2% and won 7). About one in 22 would by chance.

A constant shift of -0.12 in the home side's log-odds (standard error 0.15) would have made the simulator right on
average. The simulator's home edge is worth about 0.55 in log-odds, so that is a cut of about a fifth; the scale that
fits best in hindsight is 0.72.

## The fixes

Each parameter for a fold uses only Tests that ended before the fold's cut-off. Log-loss differences are paired by
Test; negative is better.

Against the simulator:

| Fix | Values used, 2019 to 2026 | Two-way, 258 decided | Three-way, 297 | Home gap (simulator +1.9) | Pass |
|---|---|---|---|---|---|
| `shift_all`: one shift from all earlier folds | 0, then +0.56 to -0.17 | +0.0075 [-0.0013, +0.0171] | +0.0065 [-0.0012, +0.0148] | +2.2 | No |
| `shift_recent`: from the last four folds | 0, then +0.56 to -0.61 | +0.0150 [-0.0016, +0.0316] | +0.0131 [-0.0011, +0.0278] | +0.5 | No |
| `scale`: the simulator's home edge, rerun at a scale chosen on results | 1.00, 1.50, down to 0.68 | +0.0059 [-0.0022, +0.0140] | +0.0047 [-0.0028, +0.0124] | +2.2 | No |

All three point the wrong way. Most of that is the early folds: home sides won 64% of Tests in 2019-20, so the fixes
raised the edge, and then came 2021, the worst home year of the eight (39%). On the later eight folds alone
`shift_all` is +0.0007 and `scale` +0.0019, while `shift_recent` is still +0.0103. Even with hindsight a single shift
for all eight years gains only -0.0014 [-0.0081, +0.0051]: the most a constant correction could have earned is too
small to find.

On `scale`, the first-innings pinball loss moves by +0.21 [-0.02, +0.45].

Against the published blend, with Elo's home bonus chosen again before each fold:

| Fix | Points used, 2019 to 2026 | Two-way, 258 decided | 99% interval | Three-way, 297 | Home gap (blend +2.9) | Pass |
|---|---|---|---|---|---|---|
| `bonus_all`: on every Test since 2008 | 120 to 140, then 100 in 2026 | +0.0004 [-0.0014, +0.0023] | [-0.0020, +0.0028] | +0.0004 [-0.0012, +0.0020] | +3.0 | No |
| `bonus_recent`: on the last four years | 140 to 160, falling to 60 | -0.0036 [-0.0094, +0.0020] | [-0.0111, +0.0036] | -0.0032 [-0.0083, +0.0018] | +2.3 | No |

For Elo alone the recent bonus moves the two-way loss from 0.5809 to 0.5749: -0.0060 [-0.0174, +0.0053]. Its gain sits
in the later eight folds (blend -0.0065 [-0.0167, +0.0033]); on the earlier eight it is -0.0005 [-0.0048, +0.0040].

## What this means

* The published numbers stay as they are. A home side's chance may be two or three points high; the record cannot say.
* The recent-window bonus is a candidate for a forward test, not for the model. It was tried fifth, after the
  hindsight figure for an 80-point bonus had been seen, on folds that have been read many times.
* A tighter answer needs information other than results: prices for past Tests would do it, since a market's home
  edge can be read without waiting for wins.

## How it was run

An earlier agent wrote the declaration at 16:00 UTC and scored the shifts at 16:02. It and the agent that took over
were each stopped by a usage limit, the second after the half-edge simulation finished at 18:48. The `scale`
simulation, the rerun of the shifts (same numbers) and this report came after 20:20. The two bonus candidates were
declared in an amendment at 20:37, after the first three had been scored and before their code was written.

Checks: a fold whose scale is 1 reproduces the original run exactly; the straight-line reading used to choose the scale
is within 0.001 of the real rerun on average (SD 0.08); Elo rerun with 120 points reproduces the benchmark on every
Test. Fifteen unit tests cover the rule that no parameter sees a Test that ended after its cut-off.

To rebuild (about half an hour of simulation the first time, then a minute):

    BACKTEST_FOLDS=ext UNC_VARIANT=adopted python -m models.intl.backtest sim adopted --name he_half \
        --edit models.intl.uncertainty.sizing:edit_lofo --job-edit models.intl.backtest.home_edge:half
    BACKTEST_FOLDS=ext python -m models.intl.backtest.home_edge plan
    BACKTEST_FOLDS=ext UNC_VARIANT=adopted python -m models.intl.backtest sim adopted --name he_scale \
        --edit models.intl.uncertainty.sizing:edit_lofo --job-edit models.intl.backtest.home_edge:scale
    BACKTEST_FOLDS=ext python reports/cricket-test-home-edge-2026-12-21.py
