# Test cricket: team strength and home edge (stream 7)

> **Correction, 22 December 2026.** The Test forecasts scored below were simulated with the overs each bowler really bowled, which no
> forecast knows, so the simulator's scores are a little too good: on the 258 decided Tests of 2019 to 2026 its two-way log loss was
> 0.5985 that way and is 0.6073 with bowling plans from earlier Tests. The text below is as first written. See
> [cricket-fresh-eyes-2026-12-22.md](cricket-fresh-eyes-2026-12-22.md).

December 11, 2026. Stage 2 only: every number sits on the frozen `baseline` fold fits (no refits). The code takes a
variant name, so it can be re-run on stream 8's fits. All simulated numbers use the repository simulator
(`docs/models/cricket/sim.js` with stream 6's `teamAdj` and `homeScale`) and stream 6's unrated-bowler fix
(`models/intl/uncertainty/unrated.edit`). Pre-fix numbers are in a footnote at the end.

## Summary

* With the unrated-bowler fix the model's ranking is much closer to Elo's than the brief suggests: AUC 0.70 against
  0.73, rescaled two-way log loss 0.623 against 0.607. The 0.651 AUC in the brief was mostly the bug.
* What is left of Elo's lead sits in one place: matches between **established XIs** (the third of Tests with the
  fewest thin-record players). There the model loses 0.638 to 0.614 after rescaling, its expected first-innings
  lead has slope 0.45 ± 0.25 on the actual lead (its gaps are about twice too wide), and explains 6% of it. On the
  other two thirds the model is level with Elo (0.648 against 0.653; 0.544 against 0.556).
* That error does not leave a trace the residuals can use. Team residuals barely persist from match to match
  (slope 0.05 ± 0.05 under 60 days apart), so offsets built from residuals move the price only a little. The
  likeliest cause is the ratings of long-established players carrying too much old form (the 14-year half-life),
  which is stream 8's to test.
* Rejected as causes: thin records, the home edge, and results carrying information beyond run margins.
* Best candidate in the simulator: dynamic team offsets with a home scale. Two-way 0.625 against 0.644 for the
  same simulator without them (−0.019, interval −0.048 to +0.008), three-way 0.884 against 0.901, rescaled 0.619,
  stack coefficient beside Elo +0.12 ± 0.34. Better on every measure, significant on none.
* The declared price blend (weights from earlier folds) fails: 0.662, because the first folds have too few
  matches to fit weights. Fitted leave one fold out the blend gives 0.610. Neither beats Elo (0.607).
* The in-simulator blend lands on its target (0.660 against 0.662, difference −0.002, interval −0.009 to +0.005)
  after one correction step, so the mechanism works; its target is the weak part.
* No candidate gives the model a clearly positive coefficient beside Elo.

## Declared tests and bars (written before running)

| # | Hypothesis | Test | Pass bar |
|---|---|---|---|
| a | Summed player ratings carry noise a team rating averages away | Side residual (log runs per wicket, GLS on the innings) regressed on the share of balls faced and bowled by players with under 1,500 career balls; squared standardised residual on the same shares | Slope beyond 2 SE |
| b | The home edge is too large | Home scale estimated from held-out residuals (the multiplier on the model's `ha` edge that fits them) | Scale below 1 by more than 2 SE; and cutting it improves the match price |
| c | Team-level strength persists beyond the players | Later held-out side residual on the earlier one, same team and role, by gap | Positive slope beyond 2 SE at gaps under 180 days |
| d | Results carry information beyond run margins | Elo on run margins (log runs per wicket) and a hybrid, tuned on 2008 to mid-2022 like the harness Elo, scored on the 136 held-out decided Tests | Win/loss Elo better by more than its paired-bootstrap interval |

Candidate bars: a candidate counts if its two-way log loss beats the same simulator without it with a paired
interval that excludes zero, and is not worse on three-way loss and first-innings totals. Targets from the brief:
the blend at or under 0.607; the in-simulator version within noise of the blend; a positive stack coefficient.

## Why Elo ranks better

### Hypothesis tests

(a) Thin records. Fails.

| Regression on thin shares (306 side-matches) | Batting share: slope ± SE | Bowling share: slope ± SE |
|---|---|---|
| Side residual, log runs per wicket | +0.047 ± 0.067 | +0.129 ± 0.074 |
| Squared standardised residual (noise) | −0.29 ± 0.24 | +0.18 ± 0.33 |

(b) Home edge. Half passes: the edge is too big, but cutting it does not mend the ranking.

| Window | Home scale (1 = model's edge) | SE | Matches |
|---|---|---|---|
| Held-out, all folds | 0.32 | 0.27 | 153 |
| Held-out 2023 / 2024 / 2025 / 2026 | 1.24 / −0.21 / −0.22 / 0.99 | 0.59 / 0.43 / 0.52 / 0.60 | 33 / 50 / 40 / 30 |
| In sample, 24 months before the h2023a cut-off | 0.97 | 0.27 | 85 |
| In sample, 24 months before the h2026b cut-off | 0.30 | 0.33 | 84 |

* The year-to-year swing is wide and noisy. A walk-forward estimate (below) lags it.
* The players' own away terms, which `homeScale` does not touch, are small: about +0.6 runs an innings for the
  away side against ±3.6 runs and ±0.5 wickets from the home edge. So `homeScale` controls almost all of the gap.
* In the price, the home part of the model's log-odds is right once the log-odds are rescaled (a home dummy beside
  the model takes −0.05 ± 0.21 with the fixed simulator). The ranking problem lies elsewhere.

(c) Persistence. Fails.

| Role | Gap | Pairs | Share in the same fold | Slope | SE |
|---|---|---|---|---|---|
| Batting | 1-60 days | 497 | 0.80 | 0.046 | 0.046 |
| Batting | 61-180 days | 525 | 0.50 | 0.063 | 0.048 |
| Batting | 181-365 days | 1026 | 0 | 0.014 | 0.031 |
| Conceding | 1-60 days | 497 | 0.80 | 0.039 | 0.052 |
| Conceding | 61-180 days | 525 | 0.50 | 0.035 | 0.041 |
| Conceding | 181-365 days | 1026 | 0 | −0.064 | 0.024 |

A slope of 0.05 on one match is not nothing (averaging ten matches would give a usable signal), but it is small.

(d) Results beyond margins. Fails (weak, not significant).

| Rating | Log loss 2008 to mid-2022 (tuning) | Held-out log loss | Against win/loss Elo |
|---|---|---|---|
| Win/loss Elo (harness) | 0.555 | 0.607 | |
| Margin Elo (K 0.06, home 0.25 log runs per wicket) | 0.556 | 0.629 | +0.022 [−0.002, +0.048] |
| Hybrid, 75% margin | 0.556 | 0.628 | +0.021 [−0.001, +0.045] |

Equal before 2023. Held out the margin rating is worse, mostly through its large tuned home edge (a check on the
held-out matches, not used for any choice: with home 0.10 it scores 0.619, the win/loss Elo with H 40 scores 0.593).

### Where the model loses: established XIs

Tests split in thirds by the share of balls faced and bowled by thin-record players (simulator with the fix, the
model's own shock sizes, run `s7f_raw`):

| Third | Matches | Thin share | Lead slope ± SE | Model log loss | Rescaled within the third | Elo | Lead R2 model / Elo |
|---|---|---|---|---|---|---|---|
| Established XIs | 51 | 0.23 | 0.45 ± 0.25 | 0.700 | 0.638 | 0.614 | 0.06 / 0.07 |
| Middle | 51 | 0.36 | 0.82 ± 0.25 | 0.698 | 0.648 | 0.653 | 0.12 / 0.16 |
| Thin | 51 | 0.56 | 1.24 ± 0.17 | 0.564 | 0.544 | 0.556 | 0.47 / 0.53 |

The established third is mostly Australia v India (9), Australia v England (7) and Australia v South Africa (4).
In it the model makes confident calls (for example India and England as favourites in Australia in 2024-26) that
the results do not support. This is the opposite of hypothesis (a): the thin-record matches are where the model
is right.

The model's gap (log ratio of expected first-innings totals) split within each fold into a team level, a home term
and the match's own part (XI, ground, day). No outcome enters the split.

| Term | SD | Lead coefficient ± SE | Win coefficient ± SE | Beside Elo: lead / win |
|---|---|---|---|---|
| Team level | 0.33 | 287 ± 43 | 3.1 ± 0.7 | 86 ± 107 / 1.5 ± 1.4 |
| Home | 0.10 | 371 ± 133 | 2.7 ± 2.1 | 135 ± 171 / 0.7 ± 2.6 |
| Match's own part | 0.05 | 31 ± 219 | −5.7 ± 3.6 | 43 ± 220 / −5.8 ± 3.7 |
| Elo log-odds | | | | 66 ± 33 / 0.54 ± 0.43 |

The model's team levels against Elo ratings at each cut-off: correlation 0.42, 0.83, 0.43, 0.68, 0.98, 0.81, 0.68,
0.93 across the eight folds.

Per team (decided Tests; model rescaled leave one fold out):

| Team | Decided | Won | Model expected | Elo expected | Elo minus model (log-odds) | Batting residual | Conceding residual |
|---|---|---|---|---|---|---|---|
| Australia | 35 | 24 | 21.8 | 22.8 | +0.23 | −0.10 | +0.01 |
| South Africa | 25 | 20 | 14.2 | 16.3 | +0.44 | +0.16 | −0.04 |
| India | 30 | 16 | 17.1 | 18.0 | +0.18 | −0.04 | −0.01 |
| Pakistan | 24 | 8 | 11.9 | 10.2 | −0.33 | −0.14 | −0.01 |
| West Indies | 25 | 7 | 9.3 | 7.6 | −0.44 | −0.03 | −0.04 |
| Bangladesh | 26 | 11 | 8.5 | 8.9 | −0.02 | +0.12 | −0.10 |

Residuals are log runs per wicket against the model's expectation for the XIs that played. Across the 11 teams
Elo's disagreement with the model correlates 0.45 with the net residual. Australia wins more than its runs
suggest, and West Indies fewer; with 25 to 35 decided Tests each that is within noise.

**Answer.** Elo beats the model because the model's team levels for established sides are too far apart and in
the wrong order often enough, and that error is not visible as a persistent team residual (c), not tied to thin
records (a), not mainly the home edge (b) and not information that only results carry (d). Elo carries a
smoothed, long view of results that the player sums at the cut-off do not reproduce. The fix most likely belongs
in the ball model's memory (stream 8: half-life, player form), not in a team term on top.

## Candidates

All walk-forward. A match is priced only from matches whose last day is before its first day. Settings:

* Residual fits (`home`, `offsets`): ridge GLS of innings residuals in shock coordinates, r = G (level + bat[T] +
  conc[U]) + (homeScale − 1) h, noise = sampling variance + held-out shock covariance. Data: the pricing fold's
  own model on the 24 months before its cut-off (in sample, weight alpha) plus its held-out innings to date.
  Half-life 180 days, alpha 1, prior SDs 0.05 scoring / 0.10 wicket per team. Half-life, alpha and prior picked
  leave one fold out on the residual likelihood (36 settings); every fold picked the same. There is no cold start:
  the in-sample window gives each fold a starting estimate, which is also what the live build would use.
* `shrink`: the model's gap times c, c the lead slope of earlier folds (1 in the first fold).
* `blend`: target log-odds = a·model + b·Elo, (a, b) fitted on decided Tests of earlier folds; first fold Elo alone.
  Turned into `teamAdj` along U = (0.535, −0.516) (one unit raises log runs per wicket by one) with a per-match
  sensitivity from a run at ±0.05 (median 4.2 log-odds per unit). `blend2` corrects each shift once with the first
  run's achieved log-odds (ratio kept in 0.5 to 2, shift capped at 1).
* `elolevel0`: the sides' gap set to the margin rating's gap (tuned before mid-2022), the model's gap removed.

Scores on 153 held-out Tests (136 decided). Shock sizes: "held-out" is the conditions stream's L_match and L_inn
(`models/intl/static/conditions/shocks.json`), no side shock; "model" is the fold fit's own. Differences are against
the reference `s7f_shk`, with 95% paired bootstrap intervals.

| Run | Shocks | ll2 | Rescaled LOFO | AUC | Stack coef. model (Elo) | ll3 | Draw quoted % | Lead slope / R2 | 1st-inns bias / pinball | ll2 vs reference |
|---|---|---|---|---|---|---|---|---|---|---|
| baseline, before the fix (`base`) | model | 0.706 | 0.636 | 0.651 | −0.09 ± 0.19 (0.84) | 1.016 | 5.4 | 0.69 / 0.14 | −23.0 / 34.5 | +0.062 [+0.010, +0.112] |
| baseline with fix (`s7f_raw`) | model | 0.653 | 0.623 | 0.704 | +0.04 ± 0.27 (0.69) | 0.914 | 8.6 | 0.89 / 0.21 | −0.7 / 32.5 | +0.009 [−0.003, +0.023] |
| reference (`s7f_shk`) | held-out | 0.644 | 0.626 | 0.702 | −0.02 ± 0.30 (0.75) | 0.901 | 9.6 | 0.91 / 0.21 | +1.9 / 32.4 | |
| home scale (`s7f_home_shk`) | held-out | 0.636 | 0.624 | 0.706 | +0.06 ± 0.30 (0.68) | 0.892 | 9.6 | 0.92 / 0.21 | +2.1 / 32.4 | −0.008 [−0.021, +0.004] |
| team offsets + home scale (`s7f_offsets_shk`) | held-out | **0.625** | **0.619** | 0.710 | +0.12 ± 0.34 (0.62) | **0.884** | 7.6 | 0.95 / 0.21 | +1.1 / 32.2 | −0.019 [−0.048, +0.008] |
| shrink the gap (`s7f_shrink_shk`) | held-out | 0.642 | 0.630 | 0.704 | −0.04 ± 0.31 (0.77) | 0.896 | 9.6 | 0.94 / 0.21 | +1.8 / 32.4 | −0.003 [−0.013, +0.005] |
| margin-rating level (`s7f_elolevel0_shk`) | held-out | 0.712 | 0.628 | 0.705 | −0.45 ± 0.34 (1.44) | 0.961 | 9.0 | 0.67 / 0.16 | +3.2 / 33.9 | +0.067 [−0.008, +0.150] |
| in-simulator blend (`s7f_blend_shk`) | held-out | 0.696 | 0.659 | 0.702 | −0.14 ± 0.17 (0.90) | 0.940 | 9.5 | 0.70 / 0.13 | +2.1 / 33.5 | +0.051 [−0.043, +0.164] |
| in-simulator blend, corrected (`s7f_blend2_shk`) | held-out | 0.660 | 0.643 | 0.705 | −0.11 ± 0.23 (0.85) | 0.908 | 9.6 | 0.81 / 0.15 | +2.2 / 33.2 | +0.016 [−0.054, +0.089] |
| price blend of `s7f_shk` and Elo (declared benchmark) | | 0.662 | 0.644 | 0.706 | | | | | | +0.017 [−0.054, +0.094] |
| price blend, weights leave one fold out | | 0.610 | | | | | | | | |
| price blend of `s7f_offsets_shk` and Elo | | 0.631 | 0.629 | 0.711 | | | | | | |
| Elo | | **0.607** | 0.607 | **0.728** | | | | | 0.246 (R2) | −0.037 [−0.086, +0.009] |

Actual draw rate 11.1%. Elo against the declared blend: −0.055 [−0.127, +0.001].

First-innings pinball loss of `s7f_offsets_shk` against `s7f_shk`, both innings summed per match: −0.40
[−1.38, +0.56] runs. Expected wins by team move in the right direction under offsets (South Africa 14.6 to 15.3,
won 20; Bangladesh 7.3 to 8.4, won 11; Pakistan 11.2 to 10.3, won 8), but by about a win each.

What passes and fails:

* **Team offsets + home scale: best candidate, does not pass the bar.** Better on two-way, three-way, rescaled,
  AUC, lead slope and totals, all within noise. It lowers the draw rate (9.6% to 7.6%, actual 11.1%): the level
  term adds both runs and wickets, which shortens matches. Stream 6's match-length work interacts with this.
* **Home scale alone: small gain, within noise.** Its walk-forward value (0.43 to 1.17, mean 0.82) lags the
  held-out years: in 2024-25 the residual edge was near zero, in 2026 back near the model's.
* **Shrinking the gap: no gain.** The lead slope is already 0.91 once the unrated bug is fixed.
* **Margin-rating level in the simulator: fails.** Its gaps are too wide in simulator units (rescale 0.40); after
  rescaling it is no better than the reference, and beside Elo the model coefficient turns negative.
* **Declared price blend: fails** (0.662). The first folds give wild weights (model 2.9 after 17 decided Tests).
  The blend is only as good as Elo when its weights are fitted on more matches than the early folds have.
* **In-simulator blend: mechanism passes, target fails.** The corrected run sits within 0.002 of the blend
  target, so a results-based price can be pushed through the simulator with totals, draws and player lines
  following. The first run missed by 0.034 because a single linear step overshoots on lopsided matches (one
  New Zealand v West Indies Test went from a target of 70% to 0%); the correction step fixes that.

## How the published build would use this

`models/intl/schedule.py` builds one job per fixture with `opts`. With the offsets candidate it would add:

```python
from models.intl.strength import data, live
rows = data.innings_table(per_ball_table)         # the published fit's predictions on the last 24 months
tbl = live.fit(rows, as_of=today, insample_before=fit_reference_date)
opts.update(live.options(tbl, A, B))              # teamAdj for A and B, homeScale
```

`per_ball_table` comes from `data.predict_window` pointed at the published model (integration, stream 10, has to
expose its `model.pkl`; the folds use the same function). The fit takes under a second. Matches since the
published fit enter at full weight, as held-out innings do in the backtest. I do not recommend switching it on
until it is re-run on stream 8's fits: the gain here is within noise.

## Reproduce

```
python -m models.intl.strength residuals baseline           # innings residual tables (held-out, in sample)
python -m models.intl.strength diag baseline s7f_raw        # tests (a)-(d), terciles, decomposition, team view
python -m models.intl.strength grid baseline                # offset settings, leave one fold out
H=models.intl.strength.hooks
python -m models.intl.backtest sim baseline --name s7f_raw --edit $H:fixed
python -m models.intl.backtest sim baseline --name s7f_shk --edit $H:fixed_shocks
python -m models.intl.backtest sim baseline --name s7f_dx_shk --edit $H:fixed_shocks --job-edit $H:deriv
python -m models.intl.strength build baseline
for c in blend offsets home elolevel0 shrink; do
  python -m models.intl.backtest sim baseline --name s7f_${c}_shk --edit $H:fixed_shocks --job-edit $H:$c; done
python -m models.intl.strength build baseline                # adds blend2 from the first blend run
python -m models.intl.backtest sim baseline --name s7f_blend2_shk --edit $H:fixed_shocks --job-edit $H:blend2
python -m models.intl.strength score baseline s7f_shk s7f_raw base s7f_home_shk s7f_offsets_shk s7f_shrink_shk \
    s7f_elolevel0_shk s7f_blend_shk s7f_blend2_shk --ref s7f_shk
python -m models.intl.backtest report baseline:s7f_shk baseline:s7f_offsets_shk --detail
```

On stream 8's fits replace `baseline` with the variant name. `hooks.fixed_unc` uses stream 6's own leave-one-fold-out
shock sizes instead of the conditions stream's; no number above uses it.

## Files

* `models/intl/strength/`: `data.py` (innings residual tables, home and away derivatives), `offsets.py` (ridge GLS,
  walk-forward), `ratings.py` (margin Elo), `diag.py` (hypothesis tests), `build.py` (per-match options),
  `hooks.py` (`--edit` and `--job-edit` functions), `score.py`, `live.py`, `__main__.py`.
* `models/intl/backtest/simulate.py`, `__main__.py`: optional `--job-edit MODULE:FUNC`, called as
  `job_edit(job, row, fold)` on both runs of every match; default behaviour unchanged.
* `tests/test_intl_strength.py`: 6 tests on synthetic data (residual algebra, no look-ahead, margin rating timing,
  the hook, the live fit).

## Not verified

* Nothing here was run on stream 8's fits.
* The established-XI finding rests on 46 decided Tests in that third. The thirds were set by thin-record share
  after the results were known (no outcome enters the split, but the choice of split was made while exploring).
* The sensitivity of win odds to `teamAdj` was measured at ±0.05 log runs per wicket; larger shifts are not linear.

## Footnote: numbers before stream 6's unrated-bowler fix

Same harness, conditions-stream held-out shocks, without the fix: reference 0.685 (rescaled 0.635, AUC 0.653);
declared price blend 0.616; first in-simulator blend 0.699 (target 0.616). The run with the margin-rating level was
stopped part way. These are superseded.
