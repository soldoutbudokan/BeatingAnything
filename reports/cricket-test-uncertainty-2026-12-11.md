# Test cricket: simulator uncertainty (stream 6)

> **Correction, 22 December 2026.** The Test forecasts scored below were simulated with the overs each bowler really bowled, which no
> forecast knows, so the simulator's scores are a little too good: on the 258 decided Tests of 2019 to 2026 its two-way log loss was
> 0.5985 that way and is 0.6073 with bowling plans from earlier Tests. The text below is as first written. See
> [cricket-fresh-eyes-2026-12-22.md](cricket-fresh-eyes-2026-12-22.md).

December 11, 2026.

## Declared tests (written before any of them was run)

**T1 Bit-identity.** With `shock.L_side`, `opts.teamAdj`, `opts.homeScale`, `opts.availQ` and `opts.diag` absent,
the new sim.js gives the same raw output as the old for the same seed. Pass: identical digests of the summary and
the raw histograms on at least three real Tests from a baseline fold, three ODIs on the published ODI parameters,
and three synthetic Tests and ODIs.

**T2 Held-out shock sizes.** The baseline folds re-simulated with L_match, L_inn and L_side sized on other folds'
held-out residuals. Two versions: leave one fold out (lofo) and strict (earlier folds only; the first fold keeps its
in-sample sizes and no side shock). Pass: two-way log loss below the baseline's 0.706 by more than the paired
bootstrap noise (the 95% interval of the difference excludes zero), and the best log-odds scale nearer 1.

**T3 Match length and draws (task C).** Simulated against actual on the 153 held-out Tests, toss known, innings by
innings. Hypotheses, each with what would confirm it:

* H1 The per-ball model's run and wicket rates are biased out of sample. Check: held-out runs and wickets,
  expected against actual given the real balls. Confirmed if the bias explains most of the run and over gap.
* H2 The shocks are too small, and with them the spread of innings lengths. Bigger wicket shocks lengthen the
  average innings (balls per wicket is convex in the wicket log-odds). Confirmed if the held-out sizes close a
  large part of the gap in overs and draws.
* H3 Simulated innings 1 and 2 end too early (fewer overs per innings than actual at the same stage), from
  wickets falling too quickly once the simulation leaves the real situation (tail, position tables).
* H4 Declarations and the follow-on: simulated sides declare more often or earlier, or enforce the follow-on more.
* H5 Fourth innings: simulated chases of big targets end too fast (all out) where real sides bat out time for a
  draw. Confirmed if, for targets of 300 and more, the actual draw share clearly exceeds the simulated one.
* H6 Time: the overs available are drawn correctly. Not retested (the conditions stream showed the time curve gives
  11.0% draws on actual overs needed).

Any fix is estimated on folds other than the one scored (or earlier folds only) and must lower the draw
calibration error and the three-way log loss without raising the two-way log loss by more than 0.005.

**T4 Added after T3 had found the unrated-bowler fault, before it was run.** The held-out per-ball model makes
about 4% too few runs, and with six or more wickets down about 7% too many wickets. Test: on top of the fix and
the lofo shocks, a scoring and wicket offset by wickets fallen (0-2, 3-5, 6-7, 8-9), sized on the other folds'
residuals (`calib.py`). Pass: three-way log loss and draw calibration no worse, first-innings bias smaller, and
two-way log loss not worse by more than 0.005.

## Summary

* The simulator now takes a batting-side shock, per-match team offsets, a home-edge scale and a per-match
  time-available curve. With none of them it gives bit-identical output (T1 pass).
* Shocks sized on other folds' held-out residuals, plus the side shock: two-way log loss 0.706 to 0.665 (lofo) or
  0.669 (strict, earlier folds only). T2 pass. They do not fix match length.
* The short matches come from a simulator fault, not from time or shocks. A bowler with no rating got the fit's
  "type unknown" bowling term, which is near zero where every real type is about -1 on every class against the dot
  ball. Those bowlers conceded 1.6 times the model's runs and took 2.5 times its wickets. Fixed (optional key,
  no look-ahead): simulated Tests go from 256 to 282 overs (actual 284), 953 to 1,012 runs (actual 1,017).
* Fix plus held-out shocks: two-way 0.622 (Elo 0.607; the gap to Elo is no longer significant), three-way 1.016 to
  0.881, draws quoted 11.2% against 11.1% actual, first-innings bias -23 to +2 runs.

## T1. Bit-identity

`python -m models.intl.uncertainty.simcheck compare OLD_CLI` simulates six jobs (three Tests, pre-toss and
toss-known) of baseline fold h2023a and three ODIs on the published ODI parameters with the old and the new sim.js,
and hashes the full summary and the raw histograms.

| Job | Before | After |
|---|---|---|
| 1339610 | 6cb5ff2bfc9a3ec8 | 6cb5ff2bfc9a3ec8 |
| 1339610 toss known | 5eb66082f7633790 | 5eb66082f7633790 |
| 1317494 | 334710d20a972279 | 334710d20a972279 |
| 1317494 toss known | f656ea68493fe526 | f656ea68493fe526 |
| 1350681 | 7e629947b1019f86 | 7e629947b1019f86 |
| 1350681 toss known | 1c08888c3445b880 | 1c08888c3445b880 |
| ODI home | c2611fde68e2f911 | c2611fde68e2f911 |
| ODI neutral | 89d38e7ebfe84a95 | 89d38e7ebfe84a95 |
| ODI venue, pitch and dew dials | 962420bd6a2c4a38 | 962420bd6a2c4a38 |

The unit test (`tests/test_intl_uncertainty.py`) runs three synthetic Tests and three synthetic ODIs (a parameter
set built in code, no data files) against digests made with the old sim.js. It also checks that neutral values
(`homeScale: 1`, zero `teamAdj`, an all-zero `L_side`, `diag: true`) are still identical, and that each option
moves the output in the expected direction. Pass. It skips when node is missing.

Simulator options added (all optional; documented in the sim.js header):

| Key | Where | What |
|---|---|---|
| `shock.L_side` | sim_params | 2x2 Cholesky factor. One draw per side per match, added to every innings that side bats. Four extra gaussians per simulated match are drawn only when it is present and not all zero |
| `opts.teamAdj` | per match | `{A: [s, w], B: [s, w]}` fixed shift on the shock axes for the side's batting innings |
| `opts.homeScale` | per match | multiplier on the home-advantage terms (Test `ha.edge`, `ha.edge_spin`; ODI `ha.bat_home` etc.), not on players' away splits |
| `opts.availQ` | per match | equally likely overs-available values replacing the host country's curve (task D: what a weather feed would fill). `oversAdj` still applies; `overs` overrides it |
| `sub_unrated` | sim_params | `{pace, spin}` subtype keys for unrated bowlers (see C) |
| `team.roles[id].sub` | per player | a bowler's known subtype, used when he has no rating (wins over `sub_unrated`) |
| `calib.wk` | sim_params | ten [scoring, wicket] offsets by wickets fallen (T4) |
| `opts.diag` | per match | returns per-innings and per-match records (and fall-of-wicket balls) in `raw.diag`; `sim_cli.js` passes it through |

## B. Shock sizing without look-ahead

`models/intl/uncertainty/sizing.py` reuses the conditions stream's estimator (`innings_table`, `moments`, `sizes`
from `models/intl/conditions/shocks.py`). Moments are sums, so folds pool by adding them; the pooled sizes over all
eight baseline folds reproduce the conditions stream's numbers exactly (L_match [[0.0948, 0], [0.0951, 0.0787]],
L_side [[0.0926, 0], [0.2009, 0.1015]], L_inn [[0.1718, 0], [-0.0224, 0]]). It works on any variant that has
`resid.parquet` in its folds.

* `lofo`: a fold is simulated with sizes from the other seven folds. Later folds are used; the scored fold never.
* `strict`: only folds whose window closed by this fold's cut-off. The first fold (h2023a) has none and keeps its
  own in-sample sizes from its sim_params, with no side shock. f2023 rests on 21 matches and is noisy.

Standard deviations (log-odds) by fold:

| Mode | Fold | Matches | Match r | Match w | Side r | Side w | Innings r | Innings w |
|---|---|---|---|---|---|---|---|---|
| lofo | h2023a | 132 | 0.095 | 0.126 | 0.078 | 0.227 | 0.172 | 0.018 |
| lofo | f2024 | 118 | 0.081 | 0.139 | 0.116 | 0.225 | 0.164 | 0.017 |
| lofo | f2025 | 129 | 0.074 | 0.060 | 0.108 | 0.218 | 0.174 | 0.013 |
| lofo | h2026b | 132 | 0.109 | 0.113 | 0.084 | 0.236 | 0.169 | 0.036 |
| strict | h2023a | 0 | in-sample | | none | | in-sample | |
| strict | f2023 | 21 | 0.103 | 0.122 | 0.170 | 0.216 | 0.172 | 0.059 |
| strict | h2024a | 33 | 0.056 | 0.070 | 0.176 | 0.223 | 0.158 | 0.035 |
| strict | f2025 | 99 | 0.086 | 0.037 | 0.108 | 0.225 | 0.176 | 0.025 |
| strict | h2026b | 132 | 0.109 | 0.113 | 0.084 | 0.236 | 0.169 | 0.036 |

(`python -m models.intl.uncertainty.sizing baseline` prints all sixteen rows.) The side shock on the wicket axis
(0.22) is the largest term, and it is stable across folds. It carries the error of ratings projected forward, so
streams 7 and 8 should shrink it; re-size after their changes with `UNC_VARIANT=<variant>`.

Harness entry points: `--edit models.intl.uncertainty.sizing:edit_lofo` or `:edit_strict` (variant from
`UNC_VARIANT`, default baseline), or `sizing.make_edit(variant, mode, scale)` from code.

**Change ratings.py needs (stream 8 owns it).** `estimate_shock` sizes the published shocks on in-sample
deliveries since 2019 and keeps the holdout version only for comparison. Instead, size `L_match`, `L_inn` and a
new `L_side` from the walk-forward folds' held-out residuals: call `sizing.fold_sizes(variant, fold, "lofo")`
on the newest fold, or pool all folds with `sizing.pool` and `conditions.shocks.sizes` (every fold is in the past
for the live build, so there is no look-ahead), and write `L_side` into `shock`. Also: (1) `pri_b` / `pri_w`
should add the other-format (xf) and age terms where they are known; unrated batters run +0.28 logit on wickets
against the model in fold h2023a (+0.05 in h2026b); (2) export `sub_unrated` (blend by ball share, as
`unrated.add_blend`) so that every unrated bowler has a real subtype even where the schedule does not pass one.

## C. Why simulated Tests were short and drew too rarely

Diagnostic runs: every held-out Test simulated 1,000 times with the real side batting first, with per-innings
records (`python -m models.intl.uncertainty.diag run|show`). Actual innings from matches.parquet.

**Innings by innings, baseline simulator.**

| Innings | Overs sim | Overs actual | Runs sim | Runs actual | Wickets sim | Wickets actual | Declared sim | Declared actual |
|---|---|---|---|---|---|---|---|---|
| 1 | 81.4 | 89.6 | 305 | 322 | 9.59 | 9.57 | 11.1% | 14.4% |
| 2 | 76.1 | 86.8 | 285 | 315 | 9.69 | 9.61 | 7.1% | 11.8% |
| 3 | 62.2 | 70.0 | 231 | 248 | 9.10 | 8.98 | 17.9% | 19.6% |
| 4 | 45.8 | 48.6 | 170 | 171 | 6.82 | 6.66 | 0 | 0 |

Wickets per innings are right; balls per wicket are 9-12% short in every innings and at every number of wickets
down, and the run rate is 4-8% high. So innings end too soon because wickets come too fast per ball, not because
of declarations, the follow-on (9.3% simulated, 9.2% actual) or the fourth innings.

**Hypotheses, verdicts.**

* H1 (per-ball bias out of sample): partly. On the real held-out balls the fitted model's wickets are right
  (actual / expected 0.99) and its runs 4% low. It cannot explain innings that are too short: the model's own balls
  per wicket on the real balls match the actual ones. What it does show: with six or more down, actual wickets were
  7% below expected (1,856 against 1,980, about 2.8 SE), and runs 4% above. T4 tests a fix.
* H2 (shocks too small): fails for match length. Held-out shocks moved overs from 255 to 253 and runs from 951 to
  946. They raise the draw rate (5.3% to 7.2%) by widening the spread of outcomes, not by lengthening matches.
* H3 (innings 1 and 2 end too early): confirmed, and the cause was not the tail or the position tables. I
  replayed the simulator's per-ball probabilities on the real held-out balls with the real state (`replay.js`),
  against the fitted model's predictions for the same balls. Every situation term (innings, over, wickets, balls
  faced, match overs, spell, position, target) agrees to within 0.002 logit on average. The static per-player
  table does not: the simulator's wicket logit was 0.18 above the model's on average (fold h2023a), all of it
  from players without a rating.

  | Fold f2024 balls | Balls | Wicket: actual / model / sim | Runs per ball: actual / model / sim |
  |---|---|---|---|
  | Rated batter, rated bowler | 45,855 | 0.021 / 0.019 / 0.019 | 0.61 / 0.58 / 0.58 |
  | Rated batter, unrated bowler | 5,003 | 0.024 / 0.020 / 0.052 | 0.65 / 0.60 / 0.98 |
  | Unrated batter, rated bowler | 4,728 | 0.020 / 0.020 / 0.026 | 0.61 / 0.52 / 0.58 |

  Cause: `bowlerOf` gives an unrated bowler the subtype `pace_U` or `spin_U`. In the fit those levels belong to
  the few bowlers whose type is unknown; their terms are near zero. Every real subtype is about -1 on every
  class against the dot ball (pace_R: wicket -1.08, fours -0.68, singles -0.54). An unrated bowler therefore
  bowled almost no dot balls. There are 20 to 81 unrated player slots per fold. The published schedule build
  (`schedule.py`) has the same fault for any XI with a bowler outside the rated pool.
* H4 (declarations, follow-on): not the cause. After the fix, simulated first-innings declarations are 14.6%
  (actual 14.4%), third innings 23.8% (19.6%), follow-on 9.2% (9.2%).
* H5 (fourth innings blocks): small. With targets of 250-450 actual sides drew 19% and 15%; the fixed simulator
  with held-out shocks draws 17% and 15%. With targets under 250, the simulator draws 3-11% where none of 49 actual
  chases drew. Small samples (17 to 32 per band).
* H6 (time): not retested; the overs available in simulated draws average 411.

**The fix.** `unrated.py` adds blended subtypes `pace_X` and `spin_X` (each real subtype's terms weighted by its
share of legal balls in the fold's four training years) and sets `sub_unrated`. No outcome data and nothing after
the cut-off is used. Replayed on fold f2024, the gap on unrated-bowler balls falls from +1.21 to +0.18 logit.
`unrated.job_edit_sub` (for the harness's `--job-edit`) passes each unrated bowler's own subtype instead; written,
not yet scored.

| Diagnostic run (toss known) | Overs | Runs | Draw % | Follow-on % |
|---|---|---|---|---|
| Actual | 283.8 | 1,017 | 11.1 | 9.2 |
| Baseline | 254.9 | 951 | 5.3 | 9.3 |
| Held-out shocks (lofo) | 252.9 | 946 | 7.2 | 10.7 |
| Unrated fix | 285.2 | 1,020 | 8.6 | 9.2 |
| Unrated fix + held-out shocks (lofo) | 281.5 | 1,010 | 11.0 | 10.6 |

After the fix, overs per innings are 91.1 / 86.3 / 67.7 / 50.2 against 89.6 / 86.8 / 70.0 / 48.6 actual.

**T4 (wickets-fallen offsets on top of the fix): fail.** Two-way +0.006 [+0.000, +0.012], three-way +0.012
[+0.003, +0.023] against fix + lofo shocks; first-innings bias went from +2 to +12 runs and match runs from 1,012
to 1,045 (actual 1,017). The model's 4% run shortfall on real balls is already absent from the fixed simulator, so
adding it back overshoots. `calib.wk` stays in sim.js as an optional key; do not use it.

## E. Scores

153 held-out Tests (136 decided), pre-toss simulations, 3,000 per match. "vs baseline" is the paired mean
difference with a 95% bootstrap interval; negative is better. Scale: best log-odds multiplier on the two-way
forecast (1.0 = calibrated). Scaled lofo: two-way log loss after a scale fitted on the other folds.

| Entry | Two-way | Scaled lofo | Scale | Three-way | Two-way vs baseline | Three-way vs baseline |
|---|---|---|---|---|---|---|
| baseline | 0.706 | 0.636 | 0.41 | 1.016 | | |
| held-out shocks, lofo | 0.665 | 0.635 | 0.52 | 0.965 | -0.041 [-0.074, -0.014] | -0.051 [-0.084, -0.022] |
| held-out shocks, strict | 0.669 | 0.634 | 0.51 | 0.976 | -0.037 [-0.068, -0.012] | -0.040 [-0.069, -0.015] |
| unrated fix only | 0.653 | 0.623 | 0.53 | 0.914 | -0.053 [-0.103, -0.001] | -0.101 [-0.195, -0.025] |
| unrated fix + shocks, lofo | **0.622** | 0.620 | 0.68 | **0.881** | -0.084 [-0.139, -0.030] | -0.134 [-0.245, -0.048] |
| unrated fix + shocks, strict | 0.625 | 0.621 | 0.66 | 0.889 | -0.082 [-0.137, -0.028] | -0.127 [-0.233, -0.044] |
| fix + shocks + wickets offsets (T4) | 0.628 | 0.624 | 0.66 | 0.894 | | |
| Elo | 0.607 | 0.607 | 0.73 | | | |
| Elo frozen at cut-off | 0.602 | 0.606 | 0.76 | | | |
| coin | 0.693 | | | | | |

On top of the fix, the held-out shocks gain -0.031 [-0.064, -0.003] two-way and -0.033 [-0.068, -0.003]
three-way (lofo); strict -0.029 and -0.026, both intervals below zero. Against Elo, fix + lofo shocks is +0.015
[-0.025, +0.056]: still behind, no longer significantly.

| Entry | Favourite said / won | Home said / won | Draw said / was | Draws, top quarter said / was | Overs sim / actual | Runs sim / actual |
|---|---|---|---|---|---|---|
| baseline | 75.5 / 64.0 | 59.4 / 51.7 | 5.4 / 11.1 | 11.7 / 20.5 | 256 / 284 | 953 / 1,017 |
| shocks lofo | 72.4 / 65.4 | 57.0 / 51.7 | 7.2 / 11.1 | 14.6 / 20.5 | 254 / 284 | 949 / 1,017 |
| fix only | 75.3 / 67.6 | 57.8 / 51.7 | 8.6 / 11.1 | 17.4 / 23.1 | 286 / 284 | 1,022 / 1,017 |
| fix + shocks lofo | 72.1 / 67.6 | 54.8 / 51.7 | 11.2 / 11.1 | 20.3 / 20.5 | 282 / 284 | 1,012 / 1,017 |
| fix + shocks strict | 72.7 / 68.4 | 55.5 / 51.7 | 10.4 / 11.1 | 19.6 / 25.6 | 284 / 284 | 1,017 / 1,017 |

Draw log loss (draw or not): 0.387 baseline, 0.327 fix + lofo shocks.

First-innings totals (306 innings):

| Entry | Bias (runs) | In 5-95% range | In 25-75% range | Pinball | SD ratio |
|---|---|---|---|---|---|
| baseline | -23.0 | 84.6% | 44.8% | 34.5 | 1.19 |
| shocks lofo | -18.9 | 91.2% | 51.6% | 34.0 | 1.02 |
| fix only | -0.7 | 87.6% | 48.4% | 32.5 | 1.09 |
| fix + shocks lofo | +2.4 | 91.5% | 55.9% | 32.4 | 0.95 |
| fix + shocks strict | +2.5 | 90.5% | 54.2% | 32.5 | 0.97 |

Favourites, fix + lofo shocks: 50-60% said 55, won 50 (n 32); 60-70% 65 / 68 (31); 70-80% 76 / 71 (31);
80-90% 85 / 77 (31); 90-100% 95 / 82 (11). Still too sure at the top (best scale 0.68), but much less than the
baseline (0.41). In a blend with Elo the model now takes weight 0.13 (SE 0.34), up from -0.09.

What is left is not about shock size. The shocks are now sized on held-out data and the first-innings spread is
right (SD ratio 0.95, 91% inside the 90% range), yet the win chances are still too extreme. The remaining
overconfidence is in the means: team strength gaps and the home edge (quoted 54.8%, won 51.7%) are too large.
That is stream 7's work.

## D. Weather and time available

`opts.availQ` takes an array of equally likely overs-available values for one match and replaces the host
country's curve; `opts.oversAdj` still shifts each draw and `opts.overs` still fixes it. The default is unchanged
(T1). Nothing fills it yet: as the conditions stream says, the rain-to-overs mapping needs ERA5 match-day rain
first. I did not retest ground or country differences. Task C found no shock whose size depends on something known
before the match. It found a bias that does: the number of unrated bowlers in an XI (now fixed). Untested
candidate for a later retest: the side shock should be larger for sides with many low-experience or unrated
players, since it carries rating error.

## What failed or was not done

* T4 (wickets-fallen offsets): failed, above.
* Held-out shocks alone did not lengthen matches (H2 failed for length).
* `unrated.job_edit_sub` (each unrated bowler's own subtype through the harness's `--job-edit`) is written but
  not scored. The blend was scored instead.
* Unrated batters: the simulator's wicket logit is +0.28 above the model's on their balls in fold h2023a (+0.05
  in h2026b), because `ratings.py` priors leave out the other-format and age terms. Not fixed (stream 8's file).
* No test of shock sizes against day-night, month or ground (the conditions stream's country and ground tests
  failed; I had no new observable worth testing).
* The published `docs/models/test/data/sim_params.json` and `schedule.py` are untouched. Integration should add
  `sub_unrated` (or pass `roles[id].sub`), held-out `L_match` / `L_inn` / `L_side`, and re-run the schedule.

## Reproduce

```
python -m unittest tests.test_intl_uncertainty -v
python -m models.intl.uncertainty.simcheck compare <copy of the old sim_cli.js next to the old sim.js>
python -m models.intl.uncertainty.sizing baseline
python -m models.intl.backtest sim baseline --name unc_lofo --edit models.intl.uncertainty.sizing:edit_lofo
python -m models.intl.backtest sim baseline --name unc_strict --edit models.intl.uncertainty.sizing:edit_strict
python -m models.intl.backtest sim baseline --name unc_fix --edit models.intl.uncertainty.unrated:edit
python -m models.intl.backtest sim baseline --name unc_fix_lofo --edit models.intl.uncertainty.unrated:edit_all
python -m models.intl.backtest sim baseline --name unc_fix_strict --edit models.intl.uncertainty.unrated:edit_all_strict
python -m models.intl.backtest sim baseline --name unc_fix_calib --edit models.intl.uncertainty.calib:edit_fix_all
python -m models.intl.uncertainty.score baseline baseline:unc_lofo baseline:unc_strict baseline:unc_fix baseline:unc_fix_lofo baseline:unc_fix_strict
python -m models.intl.uncertainty.diag run baseline fix_lofo --edit models.intl.uncertainty.unrated:edit_all
python -m models.intl.uncertainty.diag show baseline fix_lofo
```

For another variant, set `UNC_VARIANT=<variant>` and use `<variant>` in place of baseline.

## Files

* `docs/models/cricket/sim.js`: the options above. `models/intl/sim_cli.js`: passes `raw.diag` through.
* `models/intl/uncertainty/sizing.py` (B), `unrated.py` (C fix), `diag.py` and `replay.js` (C diagnosis),
  `calib.py` (T4, failed), `score.py` (E table), `simcheck.py` (T1 synthetic parameters and digests).
* `tests/test_intl_uncertainty.py`: 11 tests, no data files needed; node tests skip without node.
