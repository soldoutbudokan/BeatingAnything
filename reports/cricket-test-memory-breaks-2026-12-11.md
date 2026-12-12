# Test cricket: memory and breaks in the ball model (stream 8)

Written 11 December 2026. Work in progress; sections are filled as results come in.

## Summary

(pending)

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

Baseline numbers (`/tmp/.../relate.py` logic; reproduce with `python -m models.intl.tune screen baseline --folds <all eight>`):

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

## D. Tuning on outcomes

(pending)

## E. Recommendation

(pending)
