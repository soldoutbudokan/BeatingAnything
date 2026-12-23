# Test draws against the market

> **Correction, 22 December 2026.** The Test forecasts scored below were simulated with the overs each bowler really bowled, which no
> forecast knows. With bowling plans from earlier Tests the simulator's two-way log loss on the 258 decided Tests of 2019 to 2026 is
> 0.6073, not 0.5985, and the half-and-half blend's 0.5869, not 0.5824; the blend is still better than the simulator alone, and neither
> is better than Elo (0.5809 with ratings frozen at each cut-off). The text below is as first written. See
> [cricket-fresh-eyes-2026-12-22.md](cricket-fresh-eyes-2026-12-22.md).

December 21, 2026. Stream G. Declared in `reports/cricket-test-draws-declaration-2026-12-21.md`. Numbers are in
`reports/cricket-test-draws-2026-12-21.json`; `reports/cricket-test-draws-2026-12-21.py all` rebuilds them in
about 13 seconds. Forecasts are `adopted:lofo16` (sixteen folds, 297 held-out Tests, 39 drawn). Intervals are 95%
bootstrap over Tests, paired where two forecasters are compared.

## Short answer

* The model's draw chance on the priced Tests is lower than the market's on 35 of 42 Tests, by 0.067 on average
  [+0.041, +0.101]. That difference is real. Whether it is a fault is not shown.
* The cause is not established. Tested alone, the 42 priced Tests reject the model's draw level (p = 0.03).
  Allowing for the block having been looked at because it stood out, they do not (p = 0.61). No shift test
  excludes zero.
* The market's draw price does not add to the model's on draw outcomes. Draw only, the two score level. In the
  stacking the market takes no weight beside the model.
* Two fixes were declared and both fail. Nothing was implemented and nothing was switched on.
* No OddsPortal price is used here. Its terms forbid scraping, so that collection is paused.

## What was run by whom

An earlier agent on this stream wrote the declaration (both parts), the code and the tests, and ran the diagnosis
and the fixes before it was cut off. Its results file was in the checkout when this agent arrived. This agent read
the code, reran everything, and got a byte-identical results file. So the fix results had been seen by this agent
before the rerun; the declaration was not changed after that. One unit test had a wrong expected value (the
test's arithmetic, not the code); it was corrected.

The earlier agent's run logs are in the scratch directory (`streamG/diag.txt` and `streamG/fix.txt`); the
resuming agent missed them at first. Parsed, `diag.txt` equals the `diagnosis` key of the results file and
`fix.txt` equals the `fixes` key, as they stood before the review additions below. File times on 21 December
(UTC): report script 16:02:02, `diag.txt` 16:02:13, declaration 16:03:20, `draw_fix.py` 16:03:57, `fix.txt`
16:04:00, `draws.py` 16:04:23. That order (diagnosis, declaration, fix code, fix run) is consistent with the
declaration's account of part 2. It does not prove it. `draws.py` was written once more after the fix run; the
current code reproduces both logs exactly, so that edit changed no number. Part 1's claim that it was written
before any test was run cannot be checked: the declaration has one file time, and it is the part 2 write.

After an outside review three things were added, none of them a declared test: the feed counts behind the closing
draw price, F2 under the other reading of its declaration, and corrected wording. Every earlier number in the
results file is unchanged by the additions.

The plan quotes 36 priced Tests. The price table now gives 42 with a closing consensus draw price and 36 with a
24-hour one. The picture is the same on both.

## Part 1: diagnosis

### Noise

| 42 priced Tests, 8 drawn | Draws expected | Exact two-sided p |
|---|---|---|
| Model | 3.8 | 0.03 |
| Market | 6.6 | 0.66 |

* N1. The model's count is outside what its own chances allow at the 5% level. The market's is not.
* N2. The priced Tests are the last 55 of the 297 (42 priced, 13 not). That block has 9 draws against 4.9 said, a
  surplus of 4.1. With draws simulated from the model's chances, some run of 55 consecutive Tests reaches that
  surplus in 61% of simulations. The same block tested alone gives p = 0.06.
* N3. Market draw price minus model draw chance: +0.067 [+0.041, +0.101]; in log-odds +0.68 [+0.47, +0.90]. The
  market is higher on 83% of the Tests.

What the closing draw price rests on (added after review; reported, not a declared test). The price is the
existing scorer's consensus: the median across odds feeds, using only prices that saw the toss when any did.

* On 20 of the 42 Tests the draw price used comes from one feed (Polymarket 10, Kalshi 9, Dafabet 1); on 22 from
  two or more. Before the toss filter, 11 Tests have one feed with a draw price.
* Six of the single-feed prices are seven hours old or more (Polymarket: the four England v India Tests of July
  2025 and New Zealand v West Indies on 2 December 2025 at 420 minutes, Australia v England on 21 November 2025
  at 680). On the other 36 Tests the freshest price used is at most an hour old. No price is stamped after the
  start; 31 of the 182 prices used are stamped exactly at it. 34 of the 42 consensus prices saw the toss.
* One single-feed price is extreme: Bangladesh v Pakistan, 16 May 2026, draw 0.675 (Polymarket; model 0.103). The
  match was won after 334 overs.

| | 22 Tests, two or more feeds | 20 Tests, one feed |
|---|---|---|
| Drawn | 5 | 3 |
| Model expected (exact p) | 2.3 (0.06) | 1.6 (0.39) |
| Market expected (exact p) | 3.5 (0.37) | 3.1 (1.00) |
| Market minus model draw chance | +0.056 [+0.031, +0.082] | +0.079 [+0.034, +0.143] |
| Market higher on | 82% | 85% |
| Draw-only log loss, model minus market | -0.017 [-0.091, +0.088] | +0.011 [-0.167, +0.213] |
| Draw-only Brier, model minus market | -0.003 [-0.021, +0.020] | -0.018 [-0.075, +0.027] |

The market's higher draw price is there on both halves, so it is not made by the thin or old prices. The
draw-only score differences include zero on both.

### A recent shift

| Period | Tests | Model said | Drawn | Drawn minus said |
|---|---|---|---|---|
| 2019-22 folds | 143 | 14.9% | 14.7% | -0.002 [-0.057, +0.057] |
| 2023 to 1 July 2025 | 99 | 12.9% | 9.1% | -0.038 [-0.089, +0.021] |
| From 2 July 2025 (first priced Test) | 55 | 9.0% | 16.4% | +0.074 [-0.013, +0.172] |

* S1. The last period minus the rest is +0.091 [-0.004, +0.193]. The interval includes zero.
* S2. In the last period the priced Tests had 19.0% drawn (model 9.1%) and the 13 unpriced ones 1 draw of 13
  (model 8.6%). The unpriced ones are mostly Zimbabwe, West Indies and Ireland series.
* S3. All Tests: 4.0% drawn in 2024 (50 Tests), 7.5% in 2025 (40), 22.6% in 2026 (31). From the first priced
  Test on, 16.4% of 55 were drawn, against 12.3% of 318 in the eight years before (Fisher p = 0.39), or 13.5% at
  the later host mix (p = 0.54). Tests ending inside three days: 25% against 20%. No shift in the draw rate is
  shown. What moved is the model: its draw chance followed the short, decisive Tests of 2024 and 2025 down, and
  2026 then had draws at an ordinary to high rate.
* S4. Rain forecast on priced Tests is no heavier than before: 7.6 forecast wet hours against 8.7 on earlier
  Tests from 2021 (difference -1.1 [-4.7, +2.9]). Six of the eight draws on priced Tests went 350 overs or more,
  six had at most three wet hours forecast, one had 34 (Sri Lanka v India) and one has no forecast on file. Most
  of these draws were not rain.

### Information

| | 42 at the close | 36 a day out |
|---|---|---|
| I1. Three-way log loss, model minus market | +0.043 [-0.075, +0.176] | +0.044 [-0.073, +0.175] |
| The model's sides with the market's draw price, minus model | +0.003 [-0.106, +0.100] | +0.012 [-0.085, +0.088] |
| I2. Draw-only log loss, model minus market | -0.004 [-0.101, +0.106] | -0.012 [-0.088, +0.084] |
| I2. Draw-only Brier, model minus market | -0.010 [-0.039, +0.014] | -0.006 [-0.027, +0.017] |
| I3. Does the market add to the model? Likelihood-ratio p | 0.89 | 0.97 |
| I3. Leave-one-out, both minus model alone | +0.018 [+0.006, +0.033] | +0.050 [+0.009, +0.117] |
| I3. Does the model add to the market? Likelihood-ratio p | 0.058 | 0.022 |
| I3. Leave-one-out, both minus market alone | -0.005 [-0.142, +0.152] | +0.011 [-0.195, +0.260] |
| Plain average of the two log-odds, minus model | -0.011 [-0.064, +0.031] | -0.003 [-0.052, +0.032] |

* Every interval comparing model and market includes zero. Swapping in the market's draw price does not change
  the model's three-way score.
* The market does not add to the model: the declared rule fails in both parts, and adding the market's price to
  the regression makes the leave-one-out loss worse (interval excludes zero). In the joint fit the model's
  log-odds take 1.29 (se 0.75) and the market's -0.09 (se 0.69).
* The model adds to the market by the likelihood-ratio test a day out only, and not leave-one-out. By the declared
  rule that is weak evidence, not a finding.
* Draw only, both forecasters are close to the base rate on these Tests (log loss 0.481 model, 0.485 market,
  0.487 for a constant 19%). Eight draws cannot rank anyone.
* I4. The gap (market minus model, log-odds) is wider where the simulator expects a short match (slope per over
  -0.0135 [-0.0196, -0.0074]), where rain is forecast (+0.028 per wet hour [+0.004, +0.057]) and where rain is
  usual (+0.098 [+0.024, +0.199]). The market's draw price rises with forecast rain (+0.040 [+0.019, +0.064]);
  the model's does not clearly (+0.013 [-0.007, +0.027]). The two draw log-odds correlate 0.56. The move from 24
  hours to the close and the favourite's price do not go with the gap.
* By host (model / market / drawn): England 8% / 18% / 1 of 10; Australia 6% / 8% / 1 of 8; South Africa
  3% / 14% / 0 of 5; New Zealand 9% / 12% / 3 of 5; Bangladesh 11% / 28% / 1 of 4.
* I5. Of the eight draws, the market was well above the model on three (England v India at Old Trafford
  7% / 19%, New Zealand v West Indies 3% / 9%, Australia v New Zealand 8% / 18%) and level with it on five.
* I6. On priced Tests the simulator's matches are 22 overs shorter than the real ones [-46, +3]; on the other 255
  they are level (+2 [-6, +11]). Real decided Tests on the priced set ran 278 overs, the simulator's mean was 275:
  the shortfall is the draws themselves.

### Reading

By the declared rule none of the three explanations clears its bar. Noise is not ruled in (N1 rejects) and is not
ruled out (N2 does not reject, S1 includes zero). A shift in how often Tests are drawn is not shown. The market
holding draw information the model lacks is not shown; the stacking points the other way if anywhere.

What is shown: the market prices draws about 7 points higher than the model, steadily, and more so where the
model expects a short match or the ground is wet. The market's expected draw count (6.6) is closer to the 8
drawn than the model's (3.8). The draw-only score difference includes zero (log loss, model minus market,
-0.004 [-0.101, +0.106]; Brier -0.010 [-0.039, +0.014]), so neither is shown to be better on draws.

## Part 2: two candidate fixes

Both leave the two-way price alone, so the three-way difference equals the draw-only log loss difference.

* **F1.** Draw log-odds = half the simulator's, half the host country's draw record (eight years before the
  fold's cut-off, shrunk with 20 pseudo-Tests). No fitted parameter.
* **F2.** Draw log-odds = a + b x the simulator's, a and b fitted on the held-out Tests of earlier folds; the
  first five folds keep the simulator's chance (the declaration says four; the 60-Test rule it states gives five,
  since the first four folds hold 58 Tests).

| Candidate minus simulator, three-way log loss | F1 | F2 |
|---|---|---|
| 297 Tests | +0.009 [-0.002, +0.019] | +0.009 [+0.003, +0.016] |
| 2019-22 folds (143) | +0.011 [-0.002, +0.024] | +0.013 [+0.004, +0.025] |
| 2023-26 folds (154) | +0.007 [-0.010, +0.022] | +0.005 [-0.001, +0.013] |
| 42 priced Tests | +0.015 [-0.035, +0.060] | +0.022 [+0.003, +0.045] |
| Draw said on 297 (simulator 13.2%, drawn 13.1%) | 13.7% | 12.9% |
| Draw said on priced Tests (simulator 9.1%, market 15.8%) | 9.7% | 8.0% |
| Rule 1: interval on 297 below zero | fail | fail |
| Rule 2: not above zero on priced Tests | fail | fail |
| Rule 3: neither half worse by more than 0.002 | fail | fail |
| **Passes** | **no** | **no** |

* F1: the interval includes zero on every set; the point estimates are all on the wrong side. The host record on
  its own is worse than the simulator (+0.031 [+0.009, +0.051]).
* F2 is worse than the simulator on the 297 Tests and on the priced Tests. The fitted slope stays near 1 and the
  intercept near 0 from 2023 on (for the last two folds, intercept -0.28, slope 0.92), so it lowers the draw
  chance where more draws then came.
* F2 under the other reading of the declaration (added after review). With only the first four folds unchanged
  (fit from 58 earlier Tests): +0.010 [+0.003, +0.017] on 297 Tests, +0.014 [+0.003, +0.027] on the 2019-22
  folds, +0.005 [-0.001, +0.013] on the 2023-26 folds, +0.022 [+0.003, +0.045] on priced Tests. All three rules
  fail again. The verdict does not depend on the reading.
* A slip in the declaration, left as written: its part 2 summary says six of the eight draws went 350 overs or
  more "with no rain forecast". Six did go 350 overs or more, but one of those had 34 wet hours forecast (Sri
  Lanka v India, 382 overs) and one has no forecast on file (Australia v New Zealand), so at most four had no
  rain forecast. S4 above has the right figures.
* Reported, not tested: F1 with the record updated to each Test, +0.008 [-0.002, +0.018]; F1 with fitted weights,
  +0.010 [+0.003, +0.018] (worse). From 2023 the fitted weight on the host record is between -0.25 and +0.12.
* Against the market on priced Tests, three-way: simulator +0.043 [-0.075, +0.176], F1 +0.058 [-0.046, +0.173],
  F2 +0.065 [-0.063, +0.209]. All include zero.

Neither passes, so nothing was implemented. The simulator's draw chance stays as it is.

## What this leaves

* The simulator's draw chance is calibrated over 297 Tests and nothing simple fitted on the past improves it.
  The low level on the latest 55 Tests is either chance or a fault that only shows there; 55 Tests cannot say.
* The lead worth following is match length, not rain: on priced Tests the simulator's matches are 22 overs short
  and its draw chance is lowest where it expects short matches. A candidate that worked on the simulator's length
  (for example its run rate and wicket rate by season, which fell with 2024-25) was not declared here because the
  two allowed candidates were already spent on the level. It would need new simulations.
* With eight draws on 42 priced Tests no draw comparison with the market can be narrow. Only a deeper price history
  with draw prices can settle it.

## To rerun on a deeper price table

Map its rows to `match_id`, build a frame with `mod_A`, `mod_B`, `mod_d`, `mkt_d`, `mkt_two`, `drawn`, `res` and pass
it to `info_on()` in the script (N3 and I1 to I3, same rules), and to `draw_fix.score_one()` for the priced-Test
column. If it prices Tests before 2025, the first thing to read is S1 and N3 by period: whether the market's
draw price was also above the model's when the model's draw rate was right.

## Files

* `models/intl/market/draws.py`: frame, priced Tests, noise tests, stacking.
* `models/intl/market/draw_fix.py`: the two candidates and the pass rule. Not called by anything published.
* `reports/cricket-test-draws-2026-12-21.py`, `.json`, `-declaration-2026-12-21.md`, this report.
* `tests/test_intl_draws.py`: 18 tests, synthetic data, all pass.

No shared file was changed. No heavy job was run (no fits, no simulations; total run time under a minute).
