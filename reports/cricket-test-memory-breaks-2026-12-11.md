# Test cricket: memory and breaks in the ball model (stream 8)

> **Correction, 22 December 2026.** The Test forecasts scored below were simulated with the overs each bowler really bowled, which no
> forecast knows, so the simulator's scores are a little too good: on the 258 decided Tests of 2019 to 2026 its two-way log loss was
> 0.5985 that way and is 0.6073 with bowling plans from earlier Tests. The text below is as first written. See
> [cricket-fresh-eyes-2026-12-22.md](cricket-fresh-eyes-2026-12-22.md).

Written 11-12 December 2026. Code: `models/intl/fit.py`, `ratings.py`, `tune.py`, `backtest/variants.py`,
`backtest/fitting.py`; tests `tests/test_intl_fitopts.py`.

## Summary

* Every new term is behind a penalty key. With the keys absent the fit and the simulator parameters are
  bit-identical to today's (checked on a fold).
* An outcome screen built from held-out per-ball predictions (no simulation) was declared, and every variant
  was screened on three named folds. Three finalists were run on all eight folds with simulation.
* **Nothing beats the baseline on held-out match outcomes.** With stream 6's fixes, two-way log loss on 136
  decided Tests: baseline 0.622, half-life 8 0.630, half-life 14 plus a recent-player shift 0.630, half-life 8
  plus the England and Pakistan steps 0.642, Elo 0.607. The five folds the screen never saw give the same order.
* A shorter half-life (8 years) and a second, shorter player memory improve per-ball held-out loss a little
  (−0.0001 and −0.0003 over all folds). They do not improve match outcomes. 3 years is worse.
* The home edge on a yearly walk, a Huber season walk, named steps and a team-by-year walk all fail the
  screen. The step and team terms improve per-ball loss but not the ranking of sides.
* The screen does not predict match log loss well enough to pick settings at this sample size. Its sign was
  wrong for hl8 (screen gain, simulated loss) and its gains on the screen folds did not replicate on the clean
  folds.
* On the established-XI third of Tests the ball model's expected gap has slope about 1.0. Stale ratings in the
  ball model are not why the simulated lead is too flat there; a shorter memory does not help there.
* Side finding: the prior for unrated players uses the "unknown" age bucket, which overstates their wickets
  by 15%. A debutant prior fixes it for batters (held-out test passed; option `INTL_DEBUT_PRIOR=bat`).
* Recommendation: keep the adopted settings (half-life 14, no break terms) for prices. Do not change
  `hyper_test.json`. Adopt the debutant batting prior after a simulated check.

## A. The outcome screen

Declared before any fit.

* **Inputs.** The held-out per-ball table of a fold (`python -m models.intl.backtest resid VARIANT`). No
  simulation.
* **Per side.** For each match and batting side: actual runs R and wickets W, and the model's expected runs xR and
  wickets xW summed over the balls that side faced. Log runs per wicket: actual `log((R + 2·xR/xW) / (W + 2))` (two
  pseudo-wickets at the expected rate, so a side that lost two wickets does not swing the screen), expected
  `log(xR / xW)`.
* **Per match.** Side A is the home side (else the first by name). Gap = A minus B, actual and expected.
* **Measures.** `mse`: mean squared error of the gap (primary). `slope`, `r2`: actual gap regressed on expected.
  `home`: mean gap error of home sides (positive: home sides did better than the model expected). `team_rms`:
  RMS of each team's pooled batting and bowling residual in each fold. `win_ll`: log loss of the winner from the
  expected gap through a one-coefficient logistic, coefficient fitted leave one fold out. `ball_ll`: per-ball
  held-out log loss.
* **Pass bar (screen).** A variant passes if its paired gap-MSE difference against `baseline` is below −1 SE
  (matches as units) and its `win_ll` is not worse by more than 0.005. It is flagged if its per-ball loss is
  worse than `baseline` by more than 2 match-clustered SEs.
* **Screen folds** (named before any fit): f2023, h2024a, h2025a (43 Tests, 40 decided). The other five folds
  (h2023a, f2024, f2025, h2026a, h2026b: 110 Tests, 96 decided) are scored only for finalists, so they are a clean
  test of anything picked on the screen.
* Code: `models/intl/tune.py` (`side_table`, `match_table`, `screen_stats`, `screen`, `outcome`).

Caveat: the expected values are computed on the balls actually bowled, with the real batting order and match
state. Part of the outcome leaks into them (a side that collapsed faced more balls with its tail in), so `win_ll`
is far below what any pre-match forecast can reach. The screen compares variants; its level means nothing.

### Baseline, and how the screen tracks match log loss

Baseline numbers (script `/tmp/claude-0/s/150086931710/scratchpad/s8/relate.py`; reproduce with `python -m models.intl.tune screen baseline --folds <all eight>`):

| Variant | Folds | Tests | gap MSE | slope | R2 | home error | team RMS | win_ll (screen) | ball ll | match ll2 (sim) |
|---|---|---|---|---|---|---|---|---|---|---|
| baseline | all 8 | 153 | 0.198 | 1.11 | 0.60 | −0.065 | 0.182 | 0.488 | 1.0806 | 0.706 |
| baseline | f2023 | 12 | 0.3266 | 1.62 | 0.54 | −0.058 | 0.200 | 0.506 | 1.0715 | 0.791 |
| baseline_warm | f2023 | 12 | 0.3271 | 1.62 | 0.54 | −0.059 | 0.200 | 0.506 | 1.0714 | 0.793 |

* The home error is −0.065: home sides' runs-per-wicket gap came in 6.5% below what the ball model expected, the
  held-out sign of the overstated home edge.
* The slope is 1.11, above 1. The ball model's expected gaps between the sides are, if anything, too narrow. The
  overconfidence of the simulated win chances (best log-odds scale 0.41) does not come from the ball model
  spreading teams too far apart; it comes from the simulator (stream 6).
* `baseline_warm` against `baseline` on f2023: the screen and match log loss both move the same way (slightly
  worse), but both differences are noise-sized (gap MSE +0.0005, ll2 +0.002).
* Across the eight baseline folds the per-fold screen and per-fold match log loss are weakly related (correlation
  with ll2: win_ll +0.65, team RMS −0.56, gap MSE −0.11; eight points). Per-fold levels are driven by which
  matches fall in the fold, so the screen is used only for paired comparisons on the same matches.
* Per match, the expected gap and the simulated win log-odds correlate at 0.73.

## B. Memory

Declared test: each variant on the three screen folds, warm-started from the baseline fit of the same fold,
300 L-BFGS iterations (warm fits are within about 1 nat of a 600-iteration fit by then; the first hl8 fold ran
459). Pass bar as in A. The best passing memory setting becomes the base for the break terms.

Variants:

* `hl8`, `hl5`: half-life 8 or 5 years, penalties as adopted.
* `hl5_s`, `hl3_s`: half-life 5 or 3 years with the player ridges (bat, bat_split, bat_type, bowl, bowl_split)
  and the host-season walk (cs, rw) scaled by the effective-sample ratio against 14 years (0.52 and 0.32: the
  sum of row weights at the h2025a cut-off). Same prior weight against less data.
* `recent3`: half-life 14 plus a second, shorter memory for players: a shift per batter and per bowler on the
  balls of the last three years before the cut-off (`bat_recent` 40, `bowl_recent` 100, `recent_yrs` 3). The
  forecast uses the long-run term plus the shift. This is the cheap way to give players a shorter memory than
  grounds and situation without a second likelihood weight.

Screen folds f2023, h2024a, h2025a: 43 Tests, 40 decided, 72,000 balls. Baseline on them: gap MSE 0.18622,
slope 1.050, R2 0.587, home error −0.085, team RMS 0.183, win_ll 0.4660, ball ll 1.07641.

| Variant | gap MSE | Δ vs baseline (SE) | slope | R2 | home | team RMS | win_ll | ball ll | Δ ball (SE) | Screen |
|---|---|---|---|---|---|---|---|---|---|---|
| hl8 | 0.18385 | −0.0024 (0.0018) | 1.049 | 0.593 | −0.084 | 0.182 | 0.4615 | 1.07608 | −0.00033 (0.00010) | pass |
| hl5_s | 0.18504 | −0.0012 (0.0037) | 1.045 | 0.591 | −0.088 | 0.186 | 0.4605 | 1.07597 | −0.00044 (0.00031) | neutral |
| hl3_s | 0.18862 | +0.0024 (0.0066) | 1.040 | 0.583 | −0.093 | 0.191 | 0.4631 | 1.07648 | +0.00007 (0.00057) | fail |
| recent3 | 0.18477 | −0.0014 (0.0043) | 1.038 | 0.595 | −0.094 | 0.183 | 0.4621 | 1.07585 | −0.00056 (0.00022) | neutral |

* A shorter memory helps a little, and 8 years is about where it stops helping. Going to 5 or 3 years makes the
  screen noisier (larger SE) and at 3 years worse. Per-ball loss improves at 8 and 5 years and is flat at 3.
* The owner was right that 14 years is long, but the gain from cutting it is small. The per-ball loss gain of
  hl8 (0.00033, three SEs) is larger than the 0.0003 by which 14 years won the original per-ball tuning, which
  used two folds only.
* A second, shorter memory for players (`recent3`) gives the best per-ball loss of all, but does not move the
  match-level screen beyond noise.
* `hl5` without rescaling was not run (budget); the rescaled version is the one the brief asked for.
* None of the memory variants touches the home error (−0.084 to −0.094): the overstated home edge is not a
  memory problem.

### Established XIs (check asked for by the lead; no fits)

Stream 7 found the gap to Elo sits in the third of Tests with the fewest thin-record players (split from
`models/intl/strength/diag.py`, made on the baseline over all 153 Tests: 51 Tests), where the simulated
first-innings lead has slope 0.45 ± 0.25 on the actual lead. The question: are long-established players'
ratings stale, so that a shorter memory helps there? Screen on that third (script:
`scratchpad/s8/established.py`):

| Folds | Variant | Established: Tests | gap MSE | slope | home | Δ MSE vs baseline (SE) | Rest: Δ MSE (SE) |
|---|---|---|---|---|---|---|---|
| screen (3) | baseline | 17 | 0.1947 | 1.01 | −0.145 | | |
| screen (3) | hl8 | 17 | 0.1949 | 1.01 | −0.150 | +0.0002 (0.0021) | −0.0040 (0.0027) |
| screen (3) | recent3 | 17 | 0.1935 | 1.03 | −0.159 | −0.0011 (0.0067) | −0.0017 (0.0057) |
| screen (3) | hl8_st | 17 | 0.1768 | 1.09 | −0.161 | −0.0178 (0.0099) | +0.0125 (0.0116) |
| 4 folds with h2023a | baseline | 28 | 0.1848 | 1.03 | −0.034 | | |
| 4 folds with h2023a | hl8 | 28 | 0.1837 | 1.03 | −0.037 | −0.0011 (0.0015) | −0.0024 (0.0021) |

* No. A shorter memory does not help on established XIs; hl8's small gain comes from the other two thirds.
* The ball model's expected gap has slope about 1.0 on established XIs: it does not compress the difference
  between established sides. Stale player ratings in the ball model are not what flattens the simulated lead
  there; the cause is downstream of the ball probabilities (the simulator), or in the home edge, whose error is
  largest in this group (−0.15 on the screen folds).
* The England step (`hl8_st`) helps on the established third (−0.018 ± 0.010; England are often in it) and
  hurts on the rest by about as much.

## C. Breaks

Each term is switched on by a penalty key; with the key absent the design, objective, gradient and Hessian are
bit-identical to today's (checked on fold h2026a at the cached baseline solution), and the ratings and
simulator parameters rebuilt from the cached baseline fit are identical key for key. Each term also reaches the
simulator through `ratings.py` at the forecast date:

| Term | Key(s) | Fit (`models/intl/fit.py`) | Simulator parameters (`models/intl/ratings.py`) |
|---|---|---|---|
| Home edge by year | `rw_ha` | block `ha_y` (edge, edge_spin per calendar year) replaces `ha`; random walk with penalty `rw_ha`, first year on `l0` | `ha` = last fitted year (a new year inherits it) |
| Huber walk | `huber_cs` (knee), `huber_ts` | `RWFitter`: quadratic up to the knee, linear beyond; Hessian diagonal uses the secant beyond the knee | nothing new (the season terms already project) |
| Named steps | `step_<id>` (its ridge) | read from `breaks_test.json`: scope `team: X batting/bowling` gives one column on that side's balls from the date; `host: X` gives two (all balls, spin balls) in that country | team steps go into every current player of the team and into `team_prior`; host steps into `env[country]` |
| Team x year walk | `ts` (first-year ridge), `rw_ts`, optional `huber_ts` | blocks `ts_bat`, `ts_bowl`, labels `team|year`, walk within a team | last fitted year, into players and `team_prior` like the steps |
| Player recent shift | `bat_recent`, `bowl_recent`, `recent_yrs` | one column per player on balls within `recent_yrs` of the cut-off; window start stored in the fit's `idx` | added to the player's projected vector |

Rule-change and ball-change steps were not added: every one failed in the breaks report.

### C1. Home edge on a yearly random walk

Declared: `hl8` plus `rw_ha` 1000 (prior step SD about 0.03 per year on each class logit, the size of the
year-to-year moves in the breaks report), screen folds, same bar.

| Variant | gap MSE | Δ vs baseline (SE) | slope | R2 | home | team RMS | win_ll | ball ll | Δ ball (SE) | Screen |
|---|---|---|---|---|---|---|---|---|---|---|
| hl8_ha | 0.18972 | +0.0035 (0.0100) | 1.030 | 0.575 | −0.079 | 0.187 | 0.4638 | 1.07631 | −0.00010 (0.00030) | fail |

* Fails, and is worse than `hl8` alone on every screen measure except the home error, which barely moves
  (−0.084 to −0.079).
* The walk does follow the data: in the f2023 fit the wicket-class edge goes from about −0.03 in 2001-10 to −0.09
  in 2018-19 and back to −0.05 by 2023. But the last label is a part year (the first half of 2023 in that fold)
  on a dozen Tests, and its scoring-class edge jumps (+0.10 on singles). The forecast inherits that noise.
* The held-out home error is a forecasting problem: home sides did worse after each cut-off than in the
  years before it. A walk only helps once the fall is in the training data, and then it chases noise in the
  last year. Shrinking the edge itself (stream 7's `opts.homeScale`) is the more direct tool.

### C2. Huber penalty on the host-season walk

Declared first: `hl8` plus `huber_cs` 0.05 (the middle of the 0.02-0.1 range in the breaks report).

That knee never bites. At the hl8 solution the fitted host-season steps have median 0.002, 90th percentile
0.007 and maximum 0.038 on the class logits (penalty 3000 keeps them small; the 0.2-0.7 moves in the breaks
report are in runs per dismissal, not per-class logits). With every step inside the knee, the Huber objective
equals the quadratic one at that point, and the f2023 fit stopped after 2 iterations with an unchanged loss. The
other two folds just ran hl8 on for more iterations (218 and 271). That run doubles as a convergence check:
gap MSE moved by 0.00008 and per-ball loss by 0.00001, so the 300-iteration cap does not drive any result here.

Second declaration: knee 0.005, about the 85th percentile of fitted steps.

| Variant | gap MSE | Δ vs baseline (SE) | slope | R2 | home | team RMS | win_ll | ball ll | Δ ball (SE) | Screen |
|---|---|---|---|---|---|---|---|---|---|---|
| hl8_hub (knee 0.05) | 0.18393 | −0.0023 (0.0018) | 1.050 | 0.592 | −0.084 | 0.183 | 0.4615 | 1.07606 | −0.00034 (0.00011) | = hl8 |
| hl8_hub5 (knee 0.005) | 0.18650 | +0.0003 (0.0020) | 1.051 | 0.587 | −0.086 | 0.186 | 0.4615 | 1.07638 | −0.00003 (0.00036) | fail |

* With a knee that bites, Huber loses the whole gain of hl8 on the screen and on per-ball loss. Letting seasons
  jump means the forecast for the next season inherits each one-off jump (the risk the breaks report named:
  the soft-Dukes summer, single flat series). The heavy tails are real in sample but do not carry forward.

### C3. Named steps from the breaks file

Declared: `hl8` plus `step_H15` 3 (England batting from 2 June 2022, all classes, light ridge) and `step_H13` 5
(Pakistan as host from 15 October 2024: all balls and spin balls). India (H11) left out, as optional. Same bar.
Both steps are entries in `models/intl/static/breaks_test.json`; the code reads the scope and date from there.

| Variant | gap MSE | Δ vs baseline (SE) | Δ vs hl8 (SE) | slope | R2 | home | team RMS | win_ll | ball ll | Δ ball vs baseline (SE) | Screen |
|---|---|---|---|---|---|---|---|---|---|---|---|
| hl8_st | 0.18672 | +0.0005 (0.0083) | +0.0029 (0.0076) | 1.044 | 0.582 | −0.074 | 0.175 | 0.4551 | 1.07565 | −0.00076 (0.00056) | fail |

By fold (gap MSE, Δ against baseline):

| Fold | hl8 | hl8_st |
|---|---|---|
| f2023 (12 Tests, includes the 2023 Ashes) | −0.004 | −0.022 (0.013) |
| h2024a (15) | +0.002 | +0.019 (0.019) |
| h2025a (16) | −0.005 | 0.000 (0.008) |

* Fails the primary bar, though it is the best variant on win_ll (0.455 against 0.466), team RMS (0.175 against
  0.183) and per-ball loss (−0.00076, 1.4 SE). It is noisy: a clear gain in f2023 and a loss of the same size in
  h2024a.
* In England's own matches on the screen folds (10 Tests) the gap error is no better (0.126 against 0.120 for
  hl8).
* The England step is large: +0.26 on the wicket logit and +0.46 on fours (England score faster and get out
  more often). As the breaks report warned, it soaks up part of the ratings of batters who only played under
  the new regime: in the f2023 fit Brook's fours term goes from +0.36 to +0.22 and Duckett's from +0.28 to +0.15;
  Root and Stokes move by 0.01-0.02. Forecasts for England carry the step, so this matters only for exported
  player ratings.
* The Pakistan step has data only in the h2025a fit (two Tests after October 2024), and Pakistan hosted two Tests
  in the screen windows. The screen cannot test it.
* Look-ahead: the step dates are contemporary events (McCullum's first Test, the Multan pitch re-use), but the
  choice of which events to model came from stream 3's analysis of data to 2026. A fold that uses a step
  benefits from that hindsight. This makes any gain an upper bound.

### C4. Team by year walk

Declared: `hl8` plus `ts` 30 (first-year ridge, as the static team prior) and `rw_ts` 3000 (as stiff as the
host-season walk), batting and bowling, quadratic walk (Huber failed in C2). Reported separately from stream 7,
which builds team strength outside the fit.

| Variant | gap MSE | Δ vs baseline (SE) | Δ vs hl8 (SE) | slope | R2 | home | team RMS | win_ll | ball ll | Δ ball vs baseline (SE) | Screen |
|---|---|---|---|---|---|---|---|---|---|---|---|
| hl8_ts | 0.18795 | +0.0017 (0.0047) | +0.0041 (0.0042) | 1.029 | 0.585 | −0.090 | 0.183 | 0.4712 | 1.07575 | −0.00066 (0.00030) | fail |

* Fails: worse than hl8 on gap MSE and clearly worse on win_ll (0.471 against 0.461 for hl8 and 0.466 for
  baseline), with no change in team RMS. Per-ball loss improves by two SEs: a team-year term fits the ball
  data better without ranking the sides better on the next matches.
* Penalties were not tuned (one setting, as budgeted).

## D. Tuning on outcomes

`models/intl/tune.py` keeps its per-ball path unchanged and gains an outcome path:

    python -m models.intl.tune outcome VARIANT [VARIANT ...] [--folds F1,F2,...]
    python -m models.intl.tune screen VARIANT [VARIANT ...] [--folds F1,F2,...] [--ref baseline]

* A candidate setting is a named variant in `models/intl/backtest/variants.py` (half-life, penalty overrides,
  optional blocks by their keys, warm start, iteration cap). `stack(base, note, **lam)` builds one on top of
  another and warm-starts from it.
* `outcome` fits each candidate on the screen folds through the harness (`fitting.fit_fold`: same data slices,
  weights, optimiser and ratings as every other variant), writes the held-out residuals (`resid.resid_fold`),
  then runs `screen`.
* `screen` computes the measures of section A for each variant on the folds given (default: the declared screen
  folds f2023, h2024a, h2025a), paired against a reference variant on the same matches, per-ball log loss with
  a match-clustered SE beside it. Rows accumulate in `data/processed/intl/backtest/screen.json`.
* Rule of use: pick on the screen folds, then confirm on all eight with `backtest sim` and `backtest report`, and
  quote the five folds the screen never saw separately. Nothing is adopted from the screen alone, and
  `static/hyper_test.json` is not changed.
* Cost: about 4-10 minutes per fold fit, depending on the machine's load; no simulation.
* The pure screen maths (`side_table`, `match_table`, `screen_stats`, `paired`) import without numba and are
  unit-tested in `tests/test_intl_fitopts.py`.

## Unrated players' prior in the simulator (ratings.py)

Stream 6 measured unrated batters about +0.28 too high on the wicket logit in the simulator. The cause: the
prior for an unrated player (`pri_b`, `pri_w`) uses the "unknown" age bucket, whose coefficient is about zero
because almost no ball carries it, while every known age bucket carries about −0.25 to −0.31 on the wicket
class. Debutants almost always have a known age.

Change, behind an option (`INTL_DEBUT_PRIOR=bat` or `=1`, or `ratings.main(key, debut_prior=...)`; off by
default): the prior is the role and least-experienced bucket as before, plus the age and other-format terms
averaged over the balls real debutants (experience bucket 0) received in the reference window, by role
(`ratings.debut_priors`).

Declared test (before running): on held-out balls in all eight baseline folds faced by batters (bowled by
bowlers) with no rating in that fold's simulator parameters, replace the player-side terms with prior + team
prior, old against new. Pass: per-ball log loss lower by more than 2 match-clustered SE, and expected / actual
wickets within 0.9-1.1. The fit's own prediction at the real covariates is shown for reference.

| Side | Balls | Matches | ll: fit / old / new | new − old (SE) | wickets exp/act: fit / old / new | Verdict |
|---|---|---|---|---|---|---|
| Unrated batters | 24,808 | 125 | 1.0492 / 1.0506 / 1.0481 | −0.0025 (0.0008) | 0.987 / 1.152 / 0.983 | pass |
| Unrated bowlers | 33,978 | 113 | 1.1217 / 1.1236 / 1.1216 | −0.0019 (0.0008) | 1.039 / 1.147 / 1.114 | fails the wicket bar |

* For batters the new prior matches the fit's own prediction. Recommended: `INTL_DEBUT_PRIOR=bat`.
* For bowlers it helps but leaves +11% wickets; the rest is the bowler-subtype issue stream 6 fixed separately
  (`sub_unrated`), so it is left off pending a test together with that fix.
* Not used in any variant comparison in this report (all compared runs use the default prior).
* Script: `scratchpad/s8/debut_test.py`.

## Confirmation on all eight folds with simulation

Simulated with stream 6's fixes: the unrated-bowler subtype and shocks (match, innings, side) sized leave one
fold out from each variant's own held-out residuals:

    python -m models.intl.backtest resid hl8
    UNC_VARIANT=hl8 python -m models.intl.backtest sim hl8 --name fix_lofo --edit models.intl.uncertainty.unrated:edit_all
    python -m models.intl.backtest report baseline:unc_fix_lofo hl8:fix_lofo [--folds ...]

Reference: `baseline:unc_fix_lofo`, simulated the same way. Paired differences are hl8 minus baseline on the same
decided Tests (95% bootstrap over matches; negative = hl8 better). "Clean" = the five folds the screen never saw.

### hl8 (half-life 8)

| Matches | Forecaster | ll2 | ll2 rescaled (LOFO) | best scale | ll3 | first-innings MAE / pinball | Δ ll2 vs baseline [95%] |
|---|---|---|---|---|---|---|---|
| all 153 (136 decided) | baseline | 0.622 | 0.620 | 0.68 | 0.881 | 104.3 / 32.37 | |
| | hl8 | 0.630 | 0.626 | 0.66 | 0.886 | 104.6 / 32.41 | +0.008 [+0.001, +0.014] |
| | Elo | 0.607 | 0.607 | 0.73 | | | |
| clean 110 (96 decided) | baseline | 0.623 | 0.631 | 0.66 | 0.900 | 104.6 / 33.08 | |
| | hl8 | 0.628 | 0.636 | 0.65 | 0.903 | 104.6 / 32.97 | +0.005 [−0.003, +0.014] |
| | Elo | 0.609 | 0.617 | 0.71 | | | |
| screen 43 (40 decided) | baseline | 0.621 | 0.617 | | 0.833 | 103.5 / 30.57 | |
| | hl8 | 0.635 | 0.629 | | 0.842 | 104.5 / 31.00 | +0.014 [+0.004, +0.025] |

With the unrated-bowler fix only (shocks as built by ratings.py, `--edit models.intl.uncertainty.unrated:edit`,
sim name `unr`): all folds 0.653 → 0.654 (+0.001 [−0.008, +0.009]); clean +0.004 [−0.007, +0.014]; screen folds
−0.006 [−0.020, +0.007].

Screen and per-ball loss on the clean five folds: gap MSE −0.0014 ± 0.0017 (neutral), win_ll 0.5060 → 0.5026,
per-ball −0.00002 ± 0.00006. All eight folds: per-ball 1.08056 → 1.08045 (−0.00010 ± 0.00005).

* hl8 does not improve match outcomes. With the shocks sized on its own residuals it is slightly worse
  (+0.008, interval excludes zero); on the clean folds the difference is within noise.
* Part of the loss is the shocks: hl8's residuals are a little tighter, so its shocks come out a little smaller
  (side wicket SD 0.217 against 0.223 in f2023) and its forecasts a little more confident. With the shocks
  as ratings.py builds them the two are level.
* The screen gain did not replicate: on the clean folds hl8's gap MSE gain is a third of an SE, and the
  per-ball gain vanishes. The screen-fold gain was partly luck of those 43 Tests.

### All finalists

Same simulation (`fix_lofo`, shocks sized from each variant's own residuals) and the same 153 Tests.

| Matches | Forecaster | ll2 | ll2 rescaled (LOFO) | scale | ll3 | fav said / won | Δ ll2 vs baseline [95%] | first-innings pinball | ball ll (all folds) |
|---|---|---|---|---|---|---|---|---|---|
| all (136 decided) | baseline | 0.622 | 0.620 | 0.68 | 0.881 | 72.1 / 67.6 | | 32.37 | 1.08056 |
| | hl8 | 0.630 | 0.626 | 0.66 | 0.886 | 71.8 / 67.6 | +0.008 [+0.001, +0.014] | 32.41 | 1.08045 |
| | recent3 | 0.630 | 0.626 | 0.66 | 0.887 | 71.7 / 68.4 | +0.008 [−0.004, +0.019] | 32.54 | 1.08026 |
| | hl8_st | 0.642 | 0.630 | 0.60 | 0.889 | 72.3 / 64.0 | +0.020 [−0.001, +0.041] | 32.27 | 1.08025 |
| | Elo | 0.607 | 0.607 | 0.73 | | 72.8 / 69.1 | | | |
| clean (96 decided) | baseline | 0.623 | 0.631 | 0.66 | 0.900 | | | 33.08 | 1.08214 |
| | hl8 | 0.628 | 0.636 | 0.65 | 0.903 | | +0.005 [−0.003, +0.014] | 32.97 | 1.08212 |
| | recent3 | 0.631 | 0.637 | 0.64 | 0.904 | | +0.008 [−0.007, +0.023] | 33.20 | 1.08194 |
| | hl8_st | 0.644 | 0.637 | 0.59 | 0.905 | | +0.021 [+0.001, +0.041] | 33.14 | 1.08200 |
| | Elo | 0.609 | 0.617 | 0.71 | | | | | |

Screen on the clean five folds against what the simulation found there:

| Variant | gap MSE Δ (SE) | win_ll (baseline 0.5060) | Δ ball (SE) | Δ ll2 simulated |
|---|---|---|---|---|
| hl8 | −0.0014 (0.0017) | 0.5026 | −0.00002 (0.00006) | +0.005 |
| recent3 | +0.0001 (0.0032) | 0.5083 | −0.00020 (0.00019) | +0.008 |
| hl8_st | +0.0015 (0.0031) | 0.5145 | −0.00014 (0.00036) | +0.021 |

The screen ranks the three in the same order as the simulation on the clean folds, but its zero is off: a
variant can look neutral or slightly better on the screen and still lose on simulated outcomes. Shock sizing
explains part of that: a model whose held-out residuals are tighter gets smaller shocks and more confident
forecasts.

## E. Recommendation

Keep the adopted ball model (half-life 14, `ha` fixed, no steps, no team-year terms) for prices. None of the
variants beats it on held-out match outcomes, and the best ones are +0.005 to +0.008 worse (within noise on the
clean folds).

Registered variants for later use (`models/intl/backtest/variants.py`), ranked:

1. `hl8`: half-life 8, penalties as adopted. Small per-ball gain, outcome loss level to slightly worse. The
   choice if the per-ball model is refitted for its own sake (ratings pages); not for prices.
2. `recent3`: half-life 14 plus a three-year player shift. Best per-ball loss (−0.0003 over all folds, 2 SE).
   Outcomes no better. Worth retrying together with stream 7's team strength, since it is the in-fit form of
   "players move faster than grounds".
3. `hl8_st`: the England and Pakistan steps. Worst on outcomes (+0.020) and partly built with hindsight.

What each term contributed (screen folds, gap MSE Δ against baseline; simulated where run):

| Term | Variant | Screen | Per-ball | Match outcomes (all folds) |
|---|---|---|---|---|
| Half-life 8 | hl8 | −0.0024 (pass) | −0.00033 | +0.008 |
| Half-life 5, rescaled | hl5_s | −0.0012 (neutral) | −0.00044 | not run |
| Half-life 3, rescaled | hl3_s | +0.0024 (fail) | +0.00007 | not run |
| Recent player shift | recent3 | −0.0014 (neutral) | −0.00056 | +0.008 |
| Home edge by year (C1) | hl8_ha | +0.0035 (fail) | −0.00010 | not run |
| Huber season walk (C2) | hl8_hub5 | +0.0003 (fail) | −0.00003 | not run |
| England + Pakistan steps (C3) | hl8_st | +0.0005 (fail) | −0.00076 | +0.020 |
| Team x year walk (C4) | hl8_ts | +0.0017 (fail) | −0.00066 | not run |

What the evidence says about the owner's points:

* "14 years is a long time": a shorter memory helps per-ball loss a little and match outcomes not at all.
  The team-strength problem is not in how fast the ball model forgets.
* "Sharp breaks": the breaks are real in sample (stream 3), but the terms that model them in the fit improve
  per-ball loss without improving forecasts of the next matches. A jump the fit has absorbed by the cut-off
  has mostly already shown up in the player and season terms; a jump after the cut-off cannot be modelled.
* "Calibrating to per-ball loss may destroy outcome skill": confirmed in the weak form. Per-ball gains (steps,
  team-year terms, recent shifts) did not carry to outcomes, and the variant with the largest per-ball gain
  among the finalists (hl8_st) had the worst outcomes. Per-ball loss should not pick settings for prices.
* The remaining gap to Elo (0.622 against 0.607) is not closed by any change inside the ball model tried
  here. The ball model's expected gaps are not too narrow (slope 1.05-1.11); the overstated home edge
  (held-out home error −0.06 to −0.09 in every variant) is the one consistent bias, and it is better handled
  outside the fit (stream 7's `opts.homeScale`).

What failed or was not done:

* `hl5` without rescaling was not run. The home-edge walk was tried at one penalty (1000); `hl8_ha10k`
  (10000) is registered but not run. C4 was tried at one setting.
* India's turning-pitch step (H11) was not tried.
* The "partial pull back" forecast for Huber seasons (breaks report) was not built: Huber already failed.
* Screen fits used 300 iterations (convergence check: extra iterations moved gap MSE by 0.00008).
* The screen leaks part of the outcome (expected values are on the balls actually bowled); it cannot stand in
  for simulated match outcomes at 40-110 Tests.

## Reproduce

    # screen (no simulation); results accumulate in data/processed/intl/backtest/screen.json
    python -m models.intl.tune outcome hl8 hl5_s hl3_s recent3 hl8_ha hl8_hub hl8_hub5 hl8_st hl8_ts
    python -m models.intl.tune screen hl8 --folds h2023a,f2023,h2024a,f2024,h2025a,f2025,h2026a,h2026b
    # finalists on all eight folds
    for v in hl8 hl8_st recent3; do
      python -m models.intl.backtest fit $v && python -m models.intl.backtest resid $v
      UNC_VARIANT=$v python -m models.intl.backtest sim $v --name fix_lofo --edit models.intl.uncertainty.unrated:edit_all
    done
    python -m models.intl.backtest report baseline:unc_fix_lofo hl8:fix_lofo hl8_st:fix_lofo recent3:fix_lofo [--folds h2023a,f2024,f2025,h2026a,h2026b]

Fits ran with `NUMBA_NUM_THREADS=2` (later 4), one at a time.
