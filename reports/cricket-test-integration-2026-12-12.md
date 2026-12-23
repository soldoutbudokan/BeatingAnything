# Test cricket: integration (stream 10)

> **Correction, 22 December 2026.** The Test forecasts scored below were simulated with the overs each bowler really bowled, which no
> forecast knows, so the simulator's scores are a little too good: on the 258 decided Tests of 2019 to 2026 its two-way log loss was
> 0.5985 that way and is 0.6073 with bowling plans from earlier Tests. The text below is as first written. See
> [cricket-fresh-eyes-2026-12-22.md](cricket-fresh-eyes-2026-12-22.md).

December 12, 2026.

## Declared tests (written before any of them was run)

**I1 Adopted variant on all eight folds.** Variant `adopted`: the baseline fold fits as they are (no refit), ratings
and simulator parameters rebuilt from each fold's cached fit with the debutant prior for unrated batters and the
blended bowling subtype for unrated bowlers (`sub_unrated`), the same code path the published build now runs.
Shock sizes for a fold come from the other seven folds' held-out residuals (`lofo`); the earlier-folds-only version
(`strict`) is reported beside it. 3,000 pre-toss simulations per match, the harness's seeds.

* Against `baseline:unc_fix_lofo` (identical except for the debutant prior), Elo and the coin: two-way and three-way
  log loss with 95% paired bootstrap intervals over matches.
* Stop rule (from the brief): if the debutant prior makes the outcome numbers clearly worse, meaning the 95% interval
  of `adopted:lofo` minus `baseline:unc_fix_lofo` lies wholly above zero on two-way or on three-way log loss, the
  prior is left off in the published build.
* Sanity: apart from `batter_priors` and the added `sub_unrated` rows, each fold's rebuilt `sim_params.json` must be
  identical to the cached baseline one.

**I2 Market.** `python -m models.intl.market.score` on `adopted:lofo` beside `baseline:unc_fix_lofo`, with the
scorer's own declared rules and thresholds unchanged. Nothing is chosen on it.

**I3 Published rebuild.** The final fit is re-run with the adopted settings (`static/hyper_test.json`, unchanged).
The data now runs to 27 November 2026, a month past the published build's 28 October, so ratings can move for that
reason too. Checks: (a) players who have not played since 28 October move only by convergence noise (median absolute
change in batting average and bowling average under 0.5 runs, none above 2 runs except through the debutant prior,
which does not touch rated players); (b) the ODI exports are not rebuilt and the ODI build's code path is unchanged.

**Added to I1 before any `adopted` simulation was scored.** The sanity check failed on one fold: rebuilt from the
cached fit, fold f2025's parameters rate 365 batters where the cached baseline ones rate 311 (the scratch
walk-forward that made the baseline folds used a narrower rated pool on that fold; every player rated in both is
identical, and the other seven folds match exactly). So `baseline:unc_fix_lofo` is not a clean control on f2025. A
control variant `adopted_nodebut` (the same rebuild without the debutant prior) is run on all eight folds, and the stop
rule is applied to `adopted:lofo` minus `adopted_nodebut:lofo`. The comparison with `baseline:unc_fix_lofo` is
reported beside it.

## Results

### I1 Adopted variant on all eight folds

153 held-out Tests (136 decided), 2023-01-02 to 2026-11-27. Pre-toss, 3,000 simulations per match. Log loss; lower
is better.

| Forecaster | Two-way | Rescaled (LOFO) | Three-way | Favourite said / won % | Draw said / was % |
|---|---|---|---|---|---|
| `adopted:lofo` (what is published) | 0.626 | 0.625 | 0.883 | 71.5 / 69.9 | 12.0 / 11.1 |
| `adopted:strict` (shocks from earlier folds only) | 0.626 | 0.624 | 0.886 | 72.2 / 69.1 | 11.3 / 11.1 |
| `adopted_nodebut:lofo` (control, no debutant prior) | 0.622 | 0.620 | 0.879 | 72.0 / 69.1 | 11.2 / 11.1 |
| `baseline:unc_fix_lofo` (stream 6) | 0.622 | 0.620 | 0.881 | 72.1 / 67.6 | 11.2 / 11.1 |
| `baseline` (published until now) | 0.706 | 0.636 | 1.016 | 75.5 / 64.0 | 5.4 / 11.1 |
| Elo | 0.607 | 0.607 | | 72.8 / 69.1 | |
| Elo frozen at each cut-off | 0.602 | 0.606 | | 72.4 / 70.6 | |
| Coin | 0.693 | | | | |

Paired differences (first minus second; 95% bootstrap over matches, 10,000 resamples):

| Comparison | Two-way | Three-way |
|---|---|---|
| `adopted:lofo` - `adopted_nodebut:lofo` (stop rule) | +0.004 [-0.004, +0.012] | +0.004 [-0.010, +0.017] |
| `adopted:lofo` - `baseline:unc_fix_lofo` | +0.004 [-0.005, +0.012] | +0.002 [-0.013, +0.015] |
| `adopted_nodebut:lofo` - `baseline:unc_fix_lofo` | -0.001 [-0.004, +0.001] | -0.003 [-0.006, -0.000] |
| `adopted:lofo` - `adopted:strict` | +0.000 [-0.007, +0.008] | -0.003 [-0.014, +0.008] |
| `adopted:lofo` - `baseline` | -0.080 [-0.135, -0.027] | -0.133 [-0.240, -0.045] |
| `adopted:lofo` - Elo | +0.019 [-0.022, +0.061] | |
| `adopted:lofo` - coin | -0.067 [-0.159, +0.032] | |

* **Stop rule: not triggered.** Both intervals of the debutant prior against its control include zero, so the prior
  stays on. Its point estimate is slightly worse (+0.004 on both); it is not a gain on match outcomes.
* The control matches stream 6's `unc_fix_lofo` to within 0.001, so the f2025 pool difference does not matter.
* Sanity check: the rebuilt fold parameters equal the cached baseline ones except `batter_priors` and `sub_unrated`
  on seven folds. On h2026b the blended subtype weights differ from `uncertainty/unrated.py` by up to 0.0013 because
  the four-year window is counted from the last delivery, not the cut-off. That makes no material difference.
* Calibration of the adopted variant: home sides were quoted 54.1% and won 51.7% (151 Tests). Draws by quarter of
  the quoted chance were 4.7/8.5/12.3/22.2% quoted against 2.8/7.5/7.9/25.6% drawn. 90.8% of first-innings totals fell
  in the simulated 5-95% range and 54.2% in the 25-75% range (306 innings). Simulated matches last 286 overs and
  1,017 runs, against 284 and 1,017 in reality. The old model had 256 overs and 953 runs.

### I2 Market (`python -m models.intl.market.score adopted:lofo baseline:unc_fix_lofo`)

The scorer's rules were not changed. Output: `data/processed/intl/market_score/adopted-lofo+baseline-unc_fix_lofo/`
(gitignored). The snapshot copies the summary tables.

| Price | Forecaster | Decided Tests | Two-way log loss | Minus market [95%] |
|---|---|---|---|---|
| close consensus | market | 34 | 0.677 | |
| close consensus | `adopted:lofo` | 34 | 0.713 | +0.036 [-0.053, +0.131] |
| close consensus | `baseline:unc_fix_lofo` | 34 | 0.712 | +0.035 [-0.054, +0.128] |
| close consensus | Elo | 34 | 0.664 | -0.013 [-0.079, +0.062] |
| h24 consensus | market | 31 | 0.675 | |
| h24 consensus | `adopted:lofo` | 31 | 0.692 | +0.017 [-0.088, +0.134] |
| h24 consensus | Elo | 31 | 0.655 | -0.021 [-0.088, +0.057] |

* Three-way against the consensus: close +0.023 [-0.083, +0.147], h24 -0.037 [-0.133, +0.071].
* Draws on the 36 closing-priced Tests: model 9.4%, market 15.7%, drawn 19.4%.
* Calibration slope at the close: model 0.31 (SE 0.29), market 0.42 (SE 0.34).
* Flat bets 24 hours out with an edge above 3 points: 34 bets, return +36% [-17%, +97%]. Closing-line value was
  -4.0% [-8.5%, +0.3%], so prices did not move toward the model. This is not evidence of an edge.
* Power: with 44 priced Tests the smallest detectable log-loss difference from the market is 0.13. With 300 it is
  0.05.

### I3 Published rebuild

Final fit on the data to 2026-11-27: 1,743,527 deliveries, 771 iterations, 1,022 s on three threads. Then the
holdout (two fits), ratings, export, diagnostics, schedule, method and meta, all for Tests only.

**(a) Rating movement: the declared threshold failed.** Players who have not played since 28 October:

| Measure | Players | Median abs change | 90th percentile | Max | Above 2 runs |
|---|---|---|---|---|---|
| Batting average | 285 | 0.21 | 0.64 | 4.14 (LG Pretorius) | 4 |
| Batting strike rate | 285 | 0.17 | 0.58 | 2.73 | |
| Bowling average | 207 | 0.44 | 1.97 | 10.2 (K Nuwantha) | 20 |
| Bowling strike rate | 207 | 0.68 | 2.75 | 13.3 | |

For players who did play since 28 October, the batting median is 0.53 and the bowling median 1.15.

The medians pass (under 0.5 runs). The "none above 2 runs" part fails: 4 batters and 20 bowlers moved more than 2 runs.
This is not the debutant prior, which touches no rated player. Two things move rated players besides convergence
noise:

* **The reference deliveries changed.** Ratings are stated against every delivery since 2022 between full members,
  and that set gained a month. The reference average rose 0.32 runs for batting and 0.33 for bowling, matching the
  signed median moves (+0.19 batting, +0.38 bowling).
* **Opponents and team-mates were re-rated** on the new month.

Bowling averages are runs per wicket, so a 1-2% change in a part-time bowler's wicket rate moves a 45-run average by
several runs. The median relative change is 1.0% for batting and 1.2% for bowling; the largest are 11% and 21%. The
declared threshold was too tight for a refit on new data. Without the old model.pkl, I could not separate pure
convergence noise from the effect of the new data.

**(b) ODI untouched.** `git status` shows nothing under `docs/models/odi/`. ODI `method.md` and `schema.md` from the
new `method.py` are byte-identical to HEAD's (checked with a fake model.pkl). ODI diagnostics and lineups keep their
old code paths: every new branch is gated on `fmt.sub_unrated`, `fmt.shock_file` or the Test key. The published ODI
`sim_params.json` has no `sub_unrated` or `L_side` (a test checks this).

**Simulator parameters, old to new (Test):**

| | Old | New |
|---|---|---|
| Match shock SD (scoring, wicket) | 0.058, 0.024 | 0.095, 0.123 |
| Batting-side shock SD | none | 0.093, 0.225 |
| Innings shock SD | 0.134, 0.079 | 0.172, 0.022 |
| `sub_unrated` | absent | pace to `pace_X`, spin to `spin_X` |
| Batter prior, wicket logit (opener) | -0.975 | -1.098 (debutant prior) |
| Rated batters / bowlers | 365 / 265 | 372 / 270 |

**Team strength (neutral pairs, default XIs).** Win chances moved by a median of 5.3 points per pair (max 29.5).
Draw chances rose 3.5 points on average. The wider shocks pull the top sides toward the middle: England's mean
score against the field fell from 0.769 to 0.704 and Australia's from 0.747 to 0.695. Bangladesh fell from 0.297 to
0.176 after four Tests in November.

**Fixture prices before and after.** All runs use the same fixtures, the same fetch of announced squads and XIs, the
same seeds and today's `schedule.py`. "Old" uses the exports committed before this work. The last two columns take
one change back out of the new build. Win A / win B / draw, %.

| Date | Match | Lineup | Old | New | New without blend | New with in-sample shocks |
|---|---|---|---|---|---|---|
| 2026-12-09 | Australia v New Zealand | announced XI | 65.9 / 30.1 / 3.9 | 57.6 / 33.0 / 9.3 | 64.3 / 29.6 / 6.0 | 62.6 / 31.6 / 5.7 |
| 2026-12-17 | Australia v New Zealand | squad | 61.1 / 34.1 / 4.7 | 53.8 / 35.9 / 10.2 | 56.2 / 35.4 / 8.3 | 56.9 / 36.4 / 6.6 |
| 2026-12-17 | South Africa v England | squad | 50.3 / 45.9 / 3.8 | 49.0 / 44.4 / 6.6 | 49.0 / 44.4 / 6.6 | 49.9 / 46.4 / 3.7 |
| 2026-12-26 | Australia v New Zealand | squad | 60.7 / 34.9 / 4.4 | 55.7 / 36.6 / 7.7 | 55.5 / 37.4 / 7.0 | 58.5 / 35.8 / 5.6 |
| 2026-12-26 | South Africa v England | squad | 51.4 / 44.9 / 3.6 | 47.5 / 46.2 / 6.1 | 47.5 / 46.2 / 6.1 | 49.7 / 46.4 / 3.8 |
| 2027-01-03 | South Africa v England | last XI | 42.0 / 53.6 / 4.2 | 43.6 / 49.0 / 7.3 | same | 43.9 / 51.7 / 4.2 |
| 2027-01-04 | Australia v New Zealand | last XI | 71.2 / 22.0 / 6.7 | 53.6 / 34.6 / 11.6 | same | 56.4 / 35.0 / 8.4 |
| 2027-01-21 | India v Australia | last XI | 56.7 / 37.7 / 5.5 | 54.3 / 36.1 / 9.5 | same | 59.8 / 34.2 / 6.0 |
| 2027-02-04 | New Zealand v Sri Lanka | last XI | 75.2 / 14.6 / 10.1 | 72.6 / 11.0 / 16.4 | same | 80.2 / 8.0 / 11.8 |
| 2027-03-11 | Australia v England | last XI | 52.6 / 41.8 / 5.5 | 50.7 / 40.7 / 8.5 | same | 54.6 / 39.2 / 6.1 |
| 2027-06-18 | England v Australia | last XI | 57.6 / 36.0 / 6.3 | 52.1 / 39.1 / 8.7 | same | 58.2 / 35.1 / 6.5 |

The full list (23 modelled fixtures) was written to a scratch file outside the repo. The 9 December Test
was in progress when the feed was read; it keeps its pre-match view.

* **South Africa v England, 17 December.** The old build was 50.3 / 45.9 / 3.8 here (50.8 / 45.3 / 3.8 in stream 5;
  the gap is the extra month of data and Monte Carlo noise). The new build is **49.0 / 44.4 / 6.6**. The bookmaker
  median on 11 December was 50.1 / 34.4 / 15.8. The win split is close to the market's, but the draw is still well
  below it. Almost all of the change comes from the held-out shocks: both squads are fully rated, so the blend does
  nothing here.
* The blend matters where an unrated bowler plays. For Australia v New Zealand on 9 December, with the announced XI,
  it moves Australia from 64.3 to 57.6.
* The draw rose in every fixture, by 2 to 6 points.

### ODI: does the simulator have the same unrated-bowler fault?

I compared the ODI `sub` table's unknown-type rows with the real types, using the same method as for Tests (role
prior, mean team prior, mean base, `_default` environment). Each entry is an unrated bowler's rate as the unknown
type, divided by his rate as the blended real type of his group:

| Format, group | Wickets | Runs per ball | Dot balls |
|---|---|---|---|
| ODI pace | 1.03x | 1.00x | 0.93x |
| ODI spin | 0.97x | 1.24x | 0.89x |
| Test pace | 1.56x | 1.18x | 0.73x |
| Test spin | 1.12x | 1.02x | 0.85x |

ODI pace is close to right. ODI spin concedes 24% too many runs: the unknown type's four-run logit is about -0.04
against about -0.6 for the real spin types. The ODI fault is smaller and only on the run side. It also touches few
bowling slots: 13 of 638 in the ODI schedule against 1 of 506 for Tests. ODI behaviour was not changed. Turning it on
would mean setting `sub_unrated=True` on `config.ODI` and rebuilding the ODI exports, and it should be backtested
first.

## What changed in the build

| Area | Change |
|---|---|
| `config.Fmt` | New fields `debut_prior`, `sub_unrated` and `shock_file`. Tests: `"bat"`, `True`, `"shocks_test.json"`. ODI: off. |
| `ratings.py` | Debutant prior from the format setting; `INTL_DEBUT_PRIOR` is now only an override. Held-out shocks from the tracked file, falling back to in-sample when the file is absent or in a backtest fold, with the in-sample sizes kept for comparison. `sub_unrated` blended from the last four years. `L_side` written. Pitch dials use the held-out match SD. |
| `static/shocks_test.json` | Held-out shock sizes pooled over all eight folds. Refresh with `python -m models.intl.uncertainty.sizing --write-static baseline`. |
| `static/walkforward_test.json` | 15 kB snapshot of the backtest and market results. Refresh with `python -m models.intl.backtest.snapshot`. |
| `schedule.py` | Passes `roles[id].sub` when the exports know a bowler's type. With announced XIs, unrated players get a role guess. Tests only; no new imports. |
| `sim.js` | `calib.wk` removed. Output with optional keys absent is unchanged (simcheck digests identical). |
| `uncertainty/calib.py` | Marked as a failed experiment; it raises if called. |
| `uncertainty/replay.js` | Dead `calWk` line removed. |
| `diagnostics.py` | Walk-forward and market sections from the snapshot. Replay labelled in sample. Held-out shock rows. Tuning rows carried forward. Tests only. |
| `method.py` | New Test sections: how the price is made, walk-forward, market, the fault, what was rejected, weaknesses. ODI output is byte-identical. |
| `sheets.js` | Walk-forward and market cards on the Diagnostics sheet; "In sample" on the replay title. Rendered in Chromium for Test (diag, method, schedule, teams, match) and ODI diag with no console errors. |
| Backtest | Variants `adopted` and `adopted_nodebut` (`fit_from: baseline`, ratings rebuilt from the cached fits); `fitting.rate_fold`; `folds.fold_formats` pins the new settings off. |
| `run_all.py` | The tracked static files are inputs to the ratings and diagnostics steps. |

## Rebuild from scratch

```
# backtest (needs the gitignored cache; baseline folds are about 8 x 15 min if not cached)
python -m models.intl.backtest fit baseline
python -m models.intl.backtest fit adopted                      # ratings only, from baseline's fits
UNC_VARIANT=adopted python -m models.intl.backtest sim adopted --name lofo --edit models.intl.uncertainty.sizing:edit_lofo
UNC_VARIANT=adopted python -m models.intl.backtest sim adopted --name strict --edit models.intl.uncertainty.sizing:edit_strict
python -m models.intl.backtest report baseline baseline:unc_fix_lofo adopted:lofo adopted:strict --detail
python -m models.intl.market.score adopted:lofo baseline:unc_fix_lofo
# tracked inputs to the published build
python -m models.intl.uncertainty.sizing --write-static baseline   # static/shocks_test.json
python -m models.intl.backtest.snapshot                            # static/walkforward_test.json
# published Test build (about 45 min on four cores)
python -m models.intl.run_all test       # or step by step:
#   final_fit test; holdout test; ratings test; export test; diagnostics test; schedule test; method test; meta test
```

## Not finished

* Without the old `model.pkl` I could not separate convergence noise from the new month of data in the rating moves.
  Check (a) failed as declared; the reasons above are a reading, not a test.
* The ODI spin fault is measured but not fixed or backtested.
* The draw gap to the market (about 9 points on South Africa v England) remains.
