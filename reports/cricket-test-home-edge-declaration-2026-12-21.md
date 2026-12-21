# Declaration: the Test model's home edge on sixteen folds

December 21, 2026. Written before any candidate fix was fitted, simulated or scored. Results go in
`reports/cricket-test-home-edge-2026-12-21.md`.

## Question

On held-out Tests the simulator gives the home side a bigger chance than home sides have won. Is the gap real on
the sixteen folds, where does it sit, and does any fix lower held-out loss?

## Data

* `adopted:lofo16`: the walk-forward simulator forecasts on sixteen folds (cut-offs January 2019 to July 2026),
  297 held-out Tests, 294 with a home side, pre-toss. Side A is the home side.
* `adopted:lofo16_elo` and `data/backtest/test/forecasts_ext.csv`: the half-Elo blend and Elo on the same Tests.
* No new data. No market prices.

## What I had already seen when writing this

* `CRICKET-TEST-PLAN.md`, `reports/cricket-test-books-2026-12-20.md`, `reports/cricket-odds-sources-2026-12-20.md`
  and the earlier attempt, `reports/cricket-test-strength-2026-12-11.md` (home scale fitted from innings residuals
  with a 180-day half-life: -0.008 [-0.021, +0.004]; team offsets with that home scale: -0.019 [-0.048, +0.008];
  home-edge walk in the ball model: no gain).
* A first pass of the measurement in part 1 below, on the sixteen folds: home quoted 54.6%, won 52.7%
  (gap +1.9 points, bootstrap interval -3.6 to +7.3) on 294; two-way on 255 decided 63.0% against 60.8%; the blend
  +2.9 points; Elo two-way 65.1% against 60.8%. By two-year period the gap was -5.3, +3.6, +1.2, +6.5 points
  (2019-20 to 2025-26), every interval including zero. By host and by visitor only Zimbabwe at home (13 Tests) and
  Ireland away (8) had intervals excluding zero, out of 22 cells.
* I had not fitted any shift or scale, and had not run the simulator with a changed home edge on these folds.

So the candidates were chosen knowing the overall gap is small and that it may have grown over the period. That
knowledge shaped candidate 2 (a recent window). Every parameter is still fitted on earlier folds only.

## Part 1: measurement (descriptive, no pass rule)

For Tests with a home side: mean quoted home chance minus share won, three-way (all Tests) and two-way (decided),
with 95% bootstrap intervals (10,000 resamples of matches). Split by two-year period, calendar year, host country
and visiting side. Also the shift in home log-odds that would make the two-way forecast right on average
(logistic intercept with the model's log-odds as offset), overall and by period. Same for the blend and Elo.
With 22 host and visitor cells, about one interval excluding zero is expected by chance; I will say so.

## Part 2: candidate fixes (three, the maximum)

None repeats a rejected fix unchanged. The rejected ones estimated the home scale from innings residuals with a
180-day half-life, or let the edge walk inside the ball model. These estimate from match results.

Each fold's parameter uses only decided Tests with a home side from earlier folds (all finished before the fold's
cut-off). Until 30 such Tests exist the parameter is neutral (shift 0, scale 1).

1. **`shift_all`: a constant shift of the home side's two-way log-odds.** d = the maximum-likelihood intercept on
   all earlier folds, with the simulator's two-way log-odds as offset. New log-odds = old + d. The draw chance
   stays; the two sides share the rest in the new proportion.
2. **`shift_recent`: the same shift fitted on the previous four folds only** (two years), so it can follow a
   changing edge.
3. **`scale`: the simulator's `homeScale` chosen on results.** One full run of all folds with `homeScale` 0.5 gives
   each Test's log-odds at half the edge. Log-odds at scale s are taken as linear in s through the two runs. s for
   a fold minimises two-way log loss on all earlier folds, bounded to 0 to 1.5. Then every fold is re-simulated
   with its own s (3,000 simulations, the same seeds as `lofo16`; a fold with s = 1 keeps its `lofo16` run). The
   scored forecast is that real run, not the interpolation.

## Pass rule

Against the simulator (`adopted:lofo16`), paired bootstrap over matches, 10,000 resamples, 95%:

* two-way log loss on all 258 decided Tests: candidate minus simulator, interval wholly below zero; and
* three-way log loss on all 297 Tests: interval not wholly above zero; and
* the home gap (quoted minus won, three-way, 294 Tests) is smaller in absolute size than the simulator's; and
* for `scale` only: first-innings pinball loss (both sides summed) not worse (interval not wholly above zero).

Three candidates are tried, so I also give the 98.3% interval for the two-way difference and say if a pass holds
only at 95%.

If one passes it becomes an optional step, off by default, that reproduces today's numbers when off. It is not
switched on. If two pass, the one with the lower two-way loss is implemented.

Secondary, no pass rule: each candidate's effect on the published blend (half its log-odds, half Elo frozen at the
cut-off), and on the eight 2023-26 folds alone.

## If none passes

Report the number of Tests needed for (a) the home gap itself and (b) the best candidate's two-way gain to have
a 95% interval excluding zero, and for 80% power: n = (z x SD / mean)^2 with z = 1.96 and 2.80, SD and mean the
per-match values measured here.

## Amendment (21 December, 20:37 UTC): Elo's home bonus

Written after the three candidates above had been scored (none passes) and before the two below were coded or run.

The published chance is now half simulator, half Elo, and part 1 shows that Elo has the larger home gap: on decided
Tests +4.3 points for Elo frozen at the cut-off, +2.3 for the simulator, +3.4 for the blend. Elo's home bonus
(120 points) was chosen on Tests from 2008 to 2018. `reports/cricket-test-top-end-2026-12-21.md` says this stream
tests that bonus; nothing above does. Two more candidates:

4. **`bonus_all`**: before each fold the bonus is chosen again on every decided Test from 2008 to the cut-off.
5. **`bonus_recent`**: the same on decided Tests of the four years before the cut-off.

The bonus comes from the grid 0, 20, ..., 160 and minimises the two-way log loss of the live Elo forecasts in the
window. K (32) and the yearly regression stay as tuned before 2019. The fold's Tests are then forecast from
ratings frozen at the cut-off, with the whole history rerun at the chosen bonus.

**Pass rule**, on the published blend (half simulator, half Elo): the blend with the new bonus minus the blend, 95%
paired bootstrap interval, two-way on the 258 decided Tests, wholly below zero; three-way on 297 not wholly above
zero; and the blend's home gap smaller in size. Five candidates have now been tried, so I also give the 99%
interval. If one passes it becomes an option of the blend, off by default. Elo alone is reported beside it.

**Already seen**: part 1; and from the top-end report, that 80 points would have scored 0.574 against 0.579 at 120 on
2019-26 in hindsight (interval includes zero), and that home sides won 69.5% of decided Tests in 2013-18, 63.6% in
2019-22 and 58.2% in 2023-26. So I expect the recent window to choose a smaller bonus, and at most a small gain.
