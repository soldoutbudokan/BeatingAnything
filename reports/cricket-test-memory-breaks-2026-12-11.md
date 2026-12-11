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

### Baseline

(pending)

## B. Memory

(pending)

## C. Breaks

(pending)

## D. Tuning on outcomes

(pending)

## E. Recommendation

(pending)
