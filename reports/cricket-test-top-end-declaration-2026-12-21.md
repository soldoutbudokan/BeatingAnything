# Cricket Tests: the top end of the forecasts. Declaration

December 21, 2026. Written after the diagnosis below and before any candidate fix was scored. The question comes
from section 6 of [cricket-test-books-2026-12-20.md](cricket-test-books-2026-12-20.md): on the sixteen walk-forward
folds, favourites given 90% or more won 79% for the simulator (29 Tests), 81% for the blend (26) and 77% for Elo
frozen at the cut-off (22).

## What was already seen

These sixteen folds have been looked at a great deal. Every earlier stream scored its changes on the later eight,
the blend was chosen on all sixteen, and the question itself was picked because the top bin looked wrong on these
same Tests. Anything that passes here has passed on used data and would need the forward ledger to confirm it.

Before writing this I had read:

* The published calibration tables (five bins, each forecaster) and the per-Test file
  `data/backtest/test/forecasts_ext.csv`, including which favourites lost.
* The rejected changes in section 13 of the Test method page, the uncertainty and strength reports of December 11,
  and the `ll2_scaled_lofo` column (one scale on the log-odds, fitted leaving one fold out: 0.597 against 0.598 for
  the simulator, 0.587 against 0.582 for the blend, which is worse).
* My own diagnosis, run today on outcomes: the top-end Tests by side, by home and away, by series; first-innings
  totals against the simulated ranges at the top end; Elo's calibration from 2002 to 2018; Elo with other home
  bonuses on 2019-26; the closing prices of the eight priced top-end Tests.

So I know that six of the simulator's 29 top favourites lost, that four of those six lost to Bangladesh away from
home, and that a cap would have helped on these Tests in hindsight. I have not computed the score of any candidate
below, with any parameter, walk-forward or otherwise. One timing run of the simulator (fold `h2020a`, shocks
unchanged) was started to measure the cost; it scores nothing.

## Data

`data/backtest/test/forecasts_ext.csv`: 297 held-out Tests from 3 January 2019 to 9 December 2026, 258 decided,
sixteen half-year folds, entries `adopted:lofo16` (simulator) and `adopted:lofo16_elo` (blend: half the simulator's
two-way log-odds, half Elo's, Elo frozen at the fold's cut-off). The third candidate needs new simulations from the
cached fold fits.

## Candidates

Each has one parameter. For a fold it is chosen on the decided Tests of folds whose scoring window ended on or
before that fold's cut-off, by lowest mean two-way log loss, on a fixed grid. With fewer than 40 such Tests the
fold takes the value that changes nothing; that covers the first three folds (`h2019a`, `f2019`, `h2020a`). Ties go
to the value nearest "no change".

| # | Candidate | Parameter and grid |
|---|---|---|
| 1 | Cap. The two-way favourite's chance is cut to c when above it | c in 0.80, 0.82, ..., 0.98, or no cap |
| 2 | Shrink. Two-way log-odds beyond a favourite's chance of 0.80 are multiplied by s. The knot is fixed at 0.80 beforehand | s in 0, 0.05, ..., 1 (1: no change; 0: a cap at 0.80) |
| 3 | Larger shocks. The simulator's match and batting-side shock variances are both multiplied by k; the innings shock is left alone | k in 1, 2, 4 (standard deviations x 1, 1.41, 2) |

Candidates 1 and 2 are applied to the blend's two-way chance, and the parameter is fitted on the blend. The draw
chance stays the simulator's; the two sides share the rest in the adjusted proportion. They are also run on the
simulator alone, reported but not judged.

Candidate 3 re-simulates every fold at k = 2 and k = 4 with 3,000 simulations a run, the seeds and settings of
`lofo16`, whose shock sizes are leave-one-fold-out (never the scored fold; later folds do contribute, as in the
published backtest). k is chosen on earlier folds by the simulator's own two-way log loss. The chosen simulator
forecast is then blended with frozen Elo at a half, as now. If the two re-simulations would take more than about
40 minutes of locked machine time between them, k = 4 is dropped and the grid is 1, 2; the report will say so.

## Pass rule

The same rule for each candidate, on the published forecast (the blend):

1. Two-way log loss of the adjusted blend minus the blend's, on all 258 decided Tests: the 95% paired bootstrap
   interval (10,000 resamples of matches, seed 0) lies wholly below zero.
2. Three-way log loss on all 297 Tests is not worse: its interval does not lie wholly above zero.

Both must hold. A candidate that meets 1 and 2 is implemented as an optional step, off by default, and is not
switched on.

Reported beside the rule, not part of it:

* The same difference with whole series resampled (a series: the same two sides in the same fold), because Tests in
  a series share squads and conditions, and five of the six lost top favourites of the simulator came in two-Test
  series.
* The difference on the thirteen folds where a parameter could be fitted (`f2020` on), and on 2019-22 and 2023-26.
* The parameter chosen for each fold.
* The top bin after the change: said against won.
* The simulator alone under each candidate.
* For candidate 3: first-innings range coverage and the draw rate, said against happened.

Three candidates are tested and no correction is made for that. With three tries at the 5% level, one false pass
has a chance of about one in seven even on fresh data, and these data are not fresh.

## Diagnosis

The diagnosis is exploratory. It was not declared and its numbers are descriptions, not tests. It is reported as
run, with the series-clustered standard error beside the binomial one.
