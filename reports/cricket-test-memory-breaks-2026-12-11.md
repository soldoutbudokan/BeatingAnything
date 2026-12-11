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

(pending)

## C. Breaks

(pending)

## D. Tuning on outcomes

(pending)

## E. Recommendation

(pending)
