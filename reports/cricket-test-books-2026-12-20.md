# Cricket Tests: 25 price sources, a rebuilt backtest, an Elo blend

> **Correction, 22 December 2026.** The Test forecasts scored below were simulated with the overs each bowler really bowled, which no
> forecast knows. With bowling plans from earlier Tests the simulator's two-way log loss on the 258 decided Tests of 2019 to 2026 is
> 0.6073, not 0.5985, and the half-and-half blend's 0.5869, not 0.5824; the blend is still better than the simulator alone, and neither
> is better than Elo (0.5809 with ratings frozen at each cut-off). The comparison with prices has not been redone on the corrected forecasts. The text below is as first written. See
> [cricket-fresh-eyes-2026-12-22.md](cricket-fresh-eyes-2026-12-22.md).

December 20, 2026. Results of the tests declared in
[cricket-test-books-declaration-2026-12-20.md](cricket-test-books-declaration-2026-12-20.md). Where the prices
came from is in [cricket-odds-sources-2026-12-20.md](cricket-odds-sources-2026-12-20.md). Intervals are 95% paired
bootstrap intervals (10,000 resamples of matches). A difference is called a gain or a loss only when its interval
excludes zero.

## Summary

* **The declared blend test passes.** On sixteen folds (297 held-out Tests from 2019, 258 decided), averaging the
  simulator's two-way log-odds with Elo's, Elo frozen at the fold's cut-off, lowers two-way log loss by 0.016
  [-0.031, -0.001]. Most of the gain is from 2023 on: the 2019-22 folds alone give -0.007 [-0.030, +0.014]. The
  blend is level with Elo, not better. As declared, it is in as a switch that is off by default (section 6).
* **Rebuilt walk-forward, eight folds.** 154 held-out Tests, one more than the published run. Two-way log loss
  0.630 against 0.607 for a results-only Elo: model minus Elo +0.023 [-0.019, +0.065]. Three-way 0.897, up from
  0.883 because the new Test, Australia v New Zealand of 9 December, was a draw the model gave 8%.
* **Half simulator, half Elo.** Averaging the two log-odds, Elo frozen at the fold's cut-off, beats the simulator on
  these folds: -0.021 [-0.041, -0.002] two-way, -0.018 [-0.036, -0.002] three-way. It is level with Elo.
* **Against the books.** On the 34 decided Tests with a closing price the consensus of 25 sources (22 bookmakers,
  Betfair's exchange, Kalshi and Polymarket) has log loss 0.679. The model is +0.029 [-0.058, +0.123] behind it, the blend -0.010
  [-0.067, +0.047], Elo -0.015 [-0.080, +0.059]. No interval excludes zero. The four original sources alone give
  the same answer.
* **More books, same Tests.** The new bookmakers priced the same 47 Tests the four sources already had. They make
  the consensus steadier but cannot narrow the intervals, which depend on the number of Tests. A 0.03 gap between
  the model and the close needs about 885 priced Tests to show; for the blend, about 350. Only a deep archive
  (OddsPortal or Betfair's own) reaches that.
* **One price was read after the start.** Kalshi lists some Tests at the originally scheduled hour. Checked
  against ESPN's schedule, one Test's closing price had been read an hour into play. Fixed (section 5).

## 1. The rebuilt walk-forward

The eight folds (`h2023a` to `h2026b`) were refitted from scratch on today's data with the published settings.

| Forecaster | Two-way log loss (136 decided) | Three-way (154) | Minus Elo, two-way |
|---|---|---|---|
| Model (`adopted:lofo`, published build) | 0.630 | 0.897 | +0.023 [-0.019, +0.065] |
| Blend: half model, half Elo frozen at cut-off | 0.609 | 0.878 | +0.002 [-0.022, +0.026] |
| Blend, weight fitted on earlier folds | 0.626 | 0.893 | +0.019 [-0.017, +0.058] |
| Blend with Elo updated to each match day | 0.611 | 0.880 | +0.004 [-0.017, +0.025] |
| Elo, updated to each match day | 0.607 | | |
| Elo frozen at cut-off | 0.602 | | -0.006 [-0.019, +0.008] |
| Coin | 0.693 | | +0.086 [-0.011, +0.175] |

The published run had 0.626 and 0.883 on 153 Tests. Without the new Test the rebuild gives 0.886 three-way, and
two-way it has the same 136 decided Tests at 0.630. The rebuild refitted every fold on today's Cricsheet data and
simulated afresh; the published sheets were not touched.

Other checks on the rebuild: first-innings totals have a bias of +3.4 runs, and the 90% and 50% ranges hold 90.6%
and 54.2% of totals. The largest team miss is Bangladesh away: 4 wins against 1.35 expected (z = 2.5, 13 Tests).

## 2. The blend on eight folds

Two-way differences on 136 decided Tests:

| Comparison | Difference |
|---|---|
| Blend minus model | -0.021 [-0.041, -0.002] |
| Blend minus Elo | +0.002 [-0.023, +0.027] |
| Blend minus Elo frozen at cut-off | +0.008 [-0.012, +0.027] |
| Fitted weight minus fixed half | +0.017 [-0.021, +0.057] |
| Live-Elo blend minus model | -0.019 [-0.040, +0.002] |
| Three-way, blend minus model (154) | -0.018 [-0.036, -0.002] |

The fitted weight is worse than the fixed half because the folds that fit it are few: from the fifth fold on the
fitted weight on the simulator goes negative (-0.17 to -0.25). A logistic stack on both log-odds puts -0.14 on the
simulator and 0.89 on Elo, leave-one-fold-out 0.610. So on these folds the simulator's two-way forecast holds
nothing Elo lacks. The blend still needs the simulator for the draw, which Elo does not price.

Where it helps is the confident end. Favourites by the forecaster's own chance:

| Chance | Model said | Won | Blend said | Won |
|---|---|---|---|---|
| 50-60% | 0.550 (36) | 0.528 | 0.546 (33) | 0.576 |
| 60-70% | 0.644 (26) | 0.615 | 0.650 (28) | 0.607 |
| 70-80% | 0.753 (29) | 0.793 | 0.751 (33) | 0.758 |
| 80-90% | 0.843 (34) | 0.765 | 0.841 (31) | 0.839 |
| 90-100% | 0.944 (11) | 0.727 | 0.942 (11) | 0.727 |

By fold, two-way:

| Fold | Decided | Model | Blend | Elo | Elo frozen |
|---|---|---|---|---|---|
| h2023a | 17 | 0.439 | 0.443 | 0.470 | 0.472 |
| f2023 | 10 | 0.654 | 0.630 | 0.625 | 0.614 |
| h2024a | 15 | 0.669 | 0.655 | 0.654 | 0.650 |
| f2024 | 33 | 0.755 | 0.737 | 0.725 | 0.723 |
| h2025a | 15 | 0.557 | 0.539 | 0.536 | 0.526 |
| f2025 | 22 | 0.520 | 0.496 | 0.494 | 0.486 |
| h2026a | 9 | 0.809 | 0.737 | 0.696 | 0.705 |
| h2026b | 15 | 0.642 | 0.616 | 0.628 | 0.608 |

For comparison with the one outside figure (a Betfair closing three-way log loss of 0.860 on 197 Tests from July
2021 to November 2026, another project's match set): on the 152 backtest Tests in that window the model has 0.882
and the blend 0.863.

## 3. Against the books

Prices: 805 rows on 47 Tests, from Kalshi, Polymarket, Pinnacle, Betfair and 21 bookmakers through OddsPapi. The
consensus is the median across feeds of each feed's median, Kambi's seven brands and Entain's two counting once
each. Closing prices are scored against the forecast that knew the toss when the price did; 24-hour prices against
the pre-toss forecast.

**Consensus, two-way, decided Tests:**

| State | Feeds | Tests | Market | Model minus market | Blend minus market | Elo minus market |
|---|---|---|---|---|---|---|
| Close | All | 34 | 0.679 | +0.029 [-0.058, +0.123] | -0.010 [-0.067, +0.047] | -0.015 [-0.080, +0.059] |
| Close | Four original | 34 | 0.680 | +0.029 [-0.059, +0.123] | -0.011 [-0.068, +0.048] | -0.015 [-0.082, +0.060] |
| 24 hours | All | 30 | 0.667 | +0.040 [-0.073, +0.160] | -0.001 [-0.070, +0.068] | -0.008 [-0.075, +0.068] |
| 24 hours | Four original | 30 | 0.674 | +0.034 [-0.077, +0.155] | -0.007 [-0.076, +0.063] | -0.014 [-0.083, +0.063] |

**Three-way, every Test with a draw price:**

| State | Feeds | Tests | Market | Model minus market | Blend minus market |
|---|---|---|---|---|---|
| Close | All | 42 | 1.034 | +0.015 [-0.088, +0.130] | -0.017 [-0.116, +0.094] |
| Close | Four original | 37 | 1.056 | +0.044 [-0.065, +0.167] | -0.005 [-0.109, +0.117] |
| 24 hours | All | 36 | 0.998 | +0.017 [-0.090, +0.136] | -0.025 [-0.108, +0.075] |
| 24 hours | Four original | 34 | 0.999 | -0.017 [-0.115, +0.093] | -0.046 [-0.125, +0.051] |

**By source, closing two-way, sources with 12 or more decided Tests.** Each book priced its own subset, so the
market column cannot rank the books against each other.

| Source | Tests | Market | Model minus market | Blend minus market |
|---|---|---|---|---|
| Polymarket | 32 | 0.682 | +0.015 [-0.088, +0.124] | -0.022 [-0.090, +0.049] |
| Kalshi | 20 | 0.585 | -0.002 [-0.079, +0.078] | -0.018 [-0.076, +0.035] |
| Betfair | 19 | 0.684 | +0.040 [-0.093, +0.187] | -0.001 [-0.084, +0.083] |
| DraftKings | 18 | 0.697 | +0.038 [-0.130, +0.223] | -0.016 [-0.124, +0.092] |
| BetMGM UK, BetRivers (Kambi) | 16 | 0.554 | +0.051 [-0.083, +0.214] | +0.006 [-0.080, +0.094] |
| LeoVegas (Kambi) | 16 | 0.710 | +0.088 [-0.041, +0.240] | +0.008 [-0.075, +0.095] |
| Coral (Entain) | 16 | 0.665 | -0.064 [-0.174, +0.053] | -0.041 [-0.126, +0.043] |
| Ladbrokes (Entain) | 16 | 0.668 | -0.067 [-0.177, +0.050] | -0.044 [-0.128, +0.039] |
| Pinnacle | 15 | 0.582 | -0.020 [-0.155, +0.136] | -0.025 [-0.113, +0.065] |
| Betsson | 15 | 0.696 | -0.043 [-0.149, +0.054] | -0.056 [-0.135, +0.017] |
| PointsBet Australia | 15 | 0.685 | -0.029 [-0.154, +0.100] | -0.019 [-0.107, +0.068] |
| Unibet, TABtouch (Kambi) | 15 | 0.535 | +0.076 [-0.060, +0.238] | +0.009 [-0.085, +0.103] |
| Proline+ (Kambi, Ontario) | 13 | 0.482 | -0.029 [-0.107, +0.047] | -0.037 [-0.120, +0.047] |
| Paddy Power | 13 | 0.769 | +0.079 [-0.112, +0.290] | +0.037 [-0.072, +0.144] |
| 888sport | 12 | 0.646 | -0.005 [-0.098, +0.100] | -0.032 [-0.105, +0.035] |
| Dafabet | 12 | 0.827 | -0.011 [-0.218, +0.235] | +0.000 [-0.162, +0.186] |

Of 140 comparisons of the model, the blend or Elo with a single source that carry an interval, two exclude zero,
fewer than the seven that chance alone would give: the model was behind Dafabet's 24-hour price on 13 Tests
(+0.214 [+0.016, +0.444]), and the blend ahead of Kalshi's 24-hour three-way price on 19 (-0.084 [-0.143,
-0.022]). Neither is a finding.

**Does the model know anything the market does not?** A logistic regression of the result on the closing
consensus and the model's log-odds, scored leaving one Test out, does worse than the consensus alone (0.720
against 0.687); the chance that the model adds information is p = 0.93. The blend and Elo do no better. On 34
Tests, no combination can be fitted.

**The market's own calibration.** On these 34 Tests the closing favourite was priced at 70% and won 59%. A
calibration slope of 0.41 (standard error 0.35) says the close was too confident, though 1 is within two standard
errors. Draws were priced at 16% and happened 19% of the time (42 Tests). The model is more confident still
(slope 0.33), the blend less (0.47).

**Betting** (one bet a Test at the best price, costs included, edge over 0.03): at the close the model made 29 bets
for a return of +0.52 a unit [-0.11, +1.24]; 24 hours out, 32 bets for +0.24 [-0.20, +0.71]. The blend: 26 bets,
+0.18 [-0.34, +0.75] at the close; 31 bets, +0.30 [-0.13, +0.76] a day out. Between the 24-hour price and the close
the consensus moved toward the model on 61% of the model's bets, by +0.010 [-0.006, +0.029] in probability. None
of this excludes zero.

## 4. How many Tests it takes

The per-Test standard deviation of the log-loss difference against the close sets how many decided Tests a gap
needs (80% power, 5% two-sided, 76% of Tests decided):

| Forecaster | SD a Test | Priced Tests for a 0.03 gap | Smallest gap found with 300 | With 500 |
|---|---|---|---|---|
| Model | 0.277 | 885 | 0.052 | 0.040 |
| Blend | 0.174 | 349 | 0.032 | 0.025 |
| Elo | 0.213 | 525 | 0.040 | 0.031 |
| Kalshi against Polymarket | 0.064 | 48 | 0.012 | 0.009 |

The blend needs fewer Tests because it tracks the market more closely. The sixteen-fold backtest has 297 Tests
from 2019 to 2026; with closing prices for all of them it could find a gap of about 0.03 between the blend and the
close. That is the case for the OddsPortal and Betfair archives.

## 5. Start times

A market's own start time is not always right. Kalshi tickers keep the originally scheduled hour; several
bookmakers list the toss. ESPN's schedule, keyed by the same match id as Cricsheet, gave the start of all 47 priced
Tests. Of 512 markets, 455 agree with ESPN to the minute, 48 are 30 minutes early (the toss), one Kalshi market is
an hour early, and one an hour late: West Indies v Pakistan of 25 July, whose closing price had been read at 15:00
UTC, an hour into play.

Prices are now read at the earlier of the market's start and ESPN's, so an early listing stays harmless and a late
one is caught. The corrected close for that Test: West Indies 0.405 and draw 0.190 at 14:00, against 0.369 and
0.320 an hour later. Its 24-hour row is gone (the market opened at 14:56 the day before). Kalshi was its only source,
so the consensus moved: the market's log loss on that Test went from 0.610 to 0.693, and the closing mean over 34
Tests rose by about 0.002. A test (`test_close_is_never_read_after_the_scheduled_start`) now guards it.

## 6. Sixteen folds and the declared blend test

Eight earlier half-year folds, cut-offs January 2019 to July 2022, were fitted with the same code and settings.
With the eight later ones that makes 297 held-out Tests from 3 January 2019 to 9 December 2026, 258 decided. Shock
sizes are leave-one-fold-out over all sixteen folds (`adopted:lofo16`), so the later folds' numbers differ a little
from sections 1 and 2. Elo is tuned on Tests before 2019 (K 32, 120 home points, no decay).

**The declared test passes.** Blend minus model, two-way, on all 258 decided Tests: -0.016 [-0.031, -0.001]. Other
bootstrap seeds move the upper end between -0.0011 and -0.0017. Resampling whole folds gives [-0.025, -0.008] and
whole months [-0.031, -0.002]. The blend is better in 11 of the 16 folds.

| Forecaster | Two-way (258 decided) | Three-way (297) | Minus Elo, two-way |
|---|---|---|---|
| Model (`adopted:lofo16`) | 0.598 | 0.885 | +0.019 [-0.012, +0.051] |
| Blend: half model, half Elo frozen at cut-off | 0.582 | 0.871 | +0.003 [-0.015, +0.022] |
| Blend, weight fitted on earlier folds | 0.586 | 0.875 | +0.007 [-0.013, +0.028] |
| Blend with Elo updated to each match day | 0.581 | 0.870 | +0.002 [-0.014, +0.018] |
| Elo, updated to each match day | 0.579 | | |
| Elo frozen at cut-off | 0.581 | | +0.002 [-0.008, +0.012] |
| Coin | 0.693 | | +0.114 [+0.050, +0.175] |

Differences by period, two-way unless marked:

| Comparison | All sixteen folds | 2019-22 folds | 2023-26 folds |
|---|---|---|---|
| Decided Tests | 258 | 122 | 136 |
| Blend minus model (the declared test) | -0.016 [-0.031, -0.001] | -0.007 [-0.030, +0.014] | -0.024 [-0.045, -0.004] |
| Blend minus Elo | +0.003 [-0.015, +0.022] | +0.004 [-0.020, +0.028] | +0.003 [-0.024, +0.030] |
| Blend minus Elo frozen at cut-off | +0.002 [-0.014, +0.017] | -0.008 [-0.029, +0.015] | +0.010 [-0.011, +0.031] |
| Model minus Elo frozen at cut-off | +0.018 [-0.013, +0.048] | 0.000 [-0.044, +0.044] | +0.034 [-0.007, +0.076] |
| Fitted weight minus model | -0.012 [-0.032, +0.007] | +0.001 [-0.021, +0.023] | -0.024 [-0.055, +0.005] |
| Live-Elo blend minus model | -0.018 [-0.034, -0.002] | -0.013 [-0.035, +0.008] | -0.022 [-0.045, +0.001] |
| Three-way, blend minus model (297, 143, 154 Tests) | -0.014 [-0.027, -0.001] | -0.006 [-0.025, +0.012] | -0.021 [-0.040, -0.003] |

What the table says:

* The pass rests mostly on the later folds. In 2019-22 the simulator was level with frozen Elo (0.557 against
  0.557) and blending gained 0.007, interval through zero. From 2023 the simulator falls behind Elo and the blend
  closes the gap.
* The blend is level with Elo in every period. It does not beat Elo; it repairs the simulator's two-way price and
  keeps the simulator's draw, which Elo does not have. Draws: the simulator said 13.2% and 13.1% happened (14.9%
  and 14.7% in 2019-22).
* The fitted weight starts above a half on the simulator (0.77 in `h2020a`) and falls to 0.19 by `h2026b`. It does
  no better than the fixed half: fitted minus fixed +0.004 [-0.006, +0.014]. A stack on both log-odds over all
  sixteen folds puts 0.18 (se 0.25) on the simulator and 0.69 (se 0.27) on Elo.
* Every forecaster is too sure at the top, each by more than 2.5 standard errors. Favourites given 90% or more won
  79% for the model (29 Tests), 81% for the blend (26) and 77% for frozen Elo (22).
* First-innings totals: bias +0.9 runs; the 90% and 50% ranges hold 90.6% and 55.2% of 594 innings. The largest team
  miss is still Bangladesh away: 6 wins against 2.8 expected (z = 2.2, 27 Tests).
* On the 212 backtest Tests from July 2021 to November 2026, three-way log loss is 0.876 for the model and 0.860 for
  the blend. The outside Betfair figure for that window, 0.860, is on another project's 197 Tests.

Earlier folds, two-way:

| Fold | Decided | Model | Blend | Elo | Elo frozen |
|---|---|---|---|---|---|
| h2019a | 11 | 0.690 | 0.669 | 0.661 | 0.660 |
| f2019 | 21 | 0.383 | 0.387 | 0.414 | 0.421 |
| h2020a | 9 | 0.662 | 0.653 | 0.596 | 0.655 |
| f2020 | 10 | 0.502 | 0.504 | 0.534 | 0.513 |
| h2021a | 20 | 0.620 | 0.593 | 0.579 | 0.580 |
| f2021 | 15 | 0.525 | 0.508 | 0.503 | 0.506 |
| h2022a | 20 | 0.611 | 0.614 | 0.600 | 0.631 |
| f2022 | 16 | 0.554 | 0.556 | 0.552 | 0.567 |

The first run of the earlier folds stopped in the simulator: in four of them too few grounds had four Tests since
2019 to size the pitch dials, and the dials came out as NaN, which is not valid JSON. A dial the data cannot size is
now zero and does nothing (`models/intl/ratings.py`, with a test). No backtest job sets pitch conditions, and the
later folds and the published build had no NaN, so no number here or in the published sheets moves.

**What changes.** As declared, the blend goes into the published Test forecast as an optional step whose default
changes nothing. `INTL_TEST_ELO_BLEND=0.5` makes `python -m models.intl.schedule test` blend each Test's two-way
price with Elo frozen at the build's data cut-off; unset, the projections are the simulator's alone. The ratings are
in `docs/models/test/data/elo.json` (written by the Test build; today's file stops at the published cut-off, 27
November) with the eight-fold settings, K 28 and 120 home points, tuned on Tests to July 2022. Switched on with
today's export, the blend would move South Africa's chance against England on 26 December from 0.471 to 0.611 and
Australia's against New Zealand from 0.526 to 0.616, India's against Australia on 21 January from 0.553 to 0.543,
and England's against Australia on 18 June from 0.519 to 0.490. Draw chances stay as they are.

The owner switched the blend on for the scheduled refresh on 21 December (`.github/workflows/cricket-schedule.yml`,
live once on `main`). The forward ledger (`data/markets/ledger.csv`) keeps the simulator's own chances beside the
published ones (`sim_p_A`, `sim_p_B`, `elo_blend`), so both are scored as results come in.

## 7. Reproduce

```bash
python -m models.intl.market.starts fetch
python -m models.intl.market.prices
python -m models.intl.backtest.blend adopted:lofo
python -m models.intl.backtest.blend adopted:lofo --fit
python -m models.intl.backtest.blend adopted:lofo --elo live
python -m models.intl.market.score adopted:lofo adopted:lofo_elo
python -m models.intl.market.score adopted:lofo adopted:lofo_elo --sources kalshi,polymarket,pinnacle,betfair
python reports/cricket-test-books-2026-12-20.py std
```

Sixteen folds: `BACKTEST_FOLDS=ext` with `python -m models.intl.backtest` steps `fit baseline`, `elo`,
`resid baseline` and `fit adopted` on the earlier folds, then
`UNC_VARIANT=adopted python -m models.intl.backtest sim adopted --name lofo16 --edit models.intl.uncertainty.sizing:edit_lofo`,
the three blend commands above on `adopted:lofo16`, and `python reports/cricket-test-books-2026-12-20.py ext`.
Per-Test forecasts are in `data/backtest/test/forecasts_std.csv` (eight folds) and `forecasts_ext.csv` (sixteen).
The published step's ratings: `python -m models.intl.elo_blend --through 2026-11-27`.
