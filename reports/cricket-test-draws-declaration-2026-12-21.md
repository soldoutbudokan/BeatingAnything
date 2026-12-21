# Test draws against the market: declaration

December 21, 2026. Stream G. Written before any of the tests below was run. Part 2 (candidate fixes) is added
after part 1 has been run and before any fix is scored; its own list of what had been seen says so.

## The question

On the Tests with a closing consensus draw price the model says fewer draws than the market, and more were drawn
than either said. Over all sixteen folds the model's draw rate matches what happened. Is the gap on priced Tests
noise, a recent shift, or information the market has and the model lacks?

## What I had seen before writing this

* `CRICKET-TEST-PLAN.md`: 9.4% (model), 15.7% (market), 19.4% drawn on 36 priced Tests; 13.2% said and 13.1%
  drawn on 297; 12.0% and 11.1% on 153.
* `reports/cricket-test-books-2026-12-20.md`: draws priced at 16% and drawn 19% on 42 Tests; three-way model minus
  market +0.015 [-0.088, +0.130] at the close (42) and +0.017 [-0.090, +0.136] a day out (36).
* `reports/cricket-test-weather-2026-12-12.md` and `-forecasts-`: rain on the day explains draws (AUC 0.64); the
  forecast and the ground's rain record do not improve the price; with the match's own observed rain the model's
  draw chance on priced Tests stays near 9%; 10 of 17 draws in the eight folds went 350 overs or more; the
  draw-by-host and draw-by-quarter tables there.
* The column names and row counts of `forecasts_ext.csv`, `prices.csv.gz`, the fold simulations and the GFS
  forecast table. Two rows of one simulation file (West Indies v Sri Lanka and v Pakistan, July 2026).
* No per-match draw price, no draw score, and no draw stacking result.

## Data

* Forecasts: `adopted:lofo16`, sixteen folds, 297 held-out Tests. Pre-toss draw chance `p_draw`, toss-known
  `q_draw`. A draw is any result that is not a win for either side.
* Prices: `data/markets/test/prices.csv.gz`, consensus as `models.intl.market.score.consensus` builds it (median
  over odds feeds of the three-way books' draw price). Closing prices against the toss-known forecast where the
  price saw the toss, otherwise the pre-toss forecast (the scorer's rule). 24-hour prices against the pre-toss
  forecast. "Priced Tests" are those with a closing consensus draw price.
* Weather: the GFS run public 24 hours before day one (`forecast_days_gfs.csv.gz`, Tests from 2021) and the
  ground's rain record (`climatology.csv`).
* Match facts: `data/processed/intl/test/matches.parquet` (host, legal balls bowled, days).
* Intervals: 95% bootstrap over matches, paired where two forecasters are compared, 10,000 resamples, seed 0.

## Part 1: diagnosis

**N. Noise.**

* N1. If the model's draw chances on the priced Tests were right, how likely is a draw count at least as far from
  its expectation as the one seen? Exact Poisson-binomial, two-sided. The same for the market's prices. "Not
  noise" needs p < 0.05.
* N2. The priced Tests are the latest block of the 297. Simulate draws for all 297 from the model's chances
  (20,000 times) and take the largest surplus of draws over expectation in any run of consecutive Tests as long as
  the priced block. The share of simulations whose largest surplus reaches the one seen is the p-value that allows
  for the block having been looked at because it stood out.
* N3. Market draw price minus model draw chance, per Test, mean with a bootstrap interval. This says whether the
  two forecasters differ, whatever the results were.

**S. A recent shift.**

* S1. The model's draw miss (drawn minus said) in three periods: 2019-22 folds, 2023 to the day before the first
  priced Test, and from the first priced Test on. Mean and interval for each, and for the last period minus the
  rest. A shift needs that last interval to exclude zero.
* S2. From the first priced Test on: priced against unpriced Tests, draw rate and model's draw chance.
* S3. All Tests in `matches.parquet` from 2015: draw rate by season. Is the rate from the first priced Test on
  different from the rate over the eight years before it (Fisher exact test)? The same after reweighting the
  earlier Tests to the later period's host mix. Host mix, share of Tests ending in three days or fewer, and legal
  balls bowled, before and after.
* S4. Rain. Forecast wet hours (GFS, 24 h run, five days) and the ground's usual wet hours on priced Tests against
  the earlier Tests from 2021. Draws split at 350 overs (2,100 legal balls): below is taken as time lost, at or
  above as a full-length draw. Counts for the priced Tests and for the earlier folds.

**I. Information.**

* I1. Three-way log loss on priced Tests, model minus market, close and 24 hours.
* I2. Draw only: Brier score and log loss of the draw chance against drawn or not, model minus market.
* I3. Stacking. Logistic regressions of drawn on (a) intercept and the model's draw log-odds, (b) intercept and
  the market's, (c) intercept and both. Likelihood-ratio tests (1 df) of (c) against (a) and against (b). Each
  fitted leaving one Test out; leave-one-out log loss of (c) minus (a) and (c) minus (b) with intervals. Also the
  unfitted forecasts and the plain average of the two log-odds, which need no fitting. **The market's draw price
  adds to the model's** if the likelihood-ratio test of (c) against (a) has p < 0.05 and the leave-one-out interval
  for (c) minus (a) excludes zero. **The model adds to the market** by the same rule against (b). One of the two
  alone is reported as weak evidence, not as a finding.
* I4. What the market's extra goes with. The gap, market draw log-odds minus model draw log-odds, regressed one at
  a time on: forecast wet hours, the ground's usual wet hours, the model's expected overs, the favourite's two-way
  chance, the move in the market's draw price from 24 hours to the close, and host (hosts with four or more
  priced Tests). Slopes with bootstrap intervals. Descriptive: it points at rain, pitch or match length, it does
  not prove one.
* I5. Each draw on a priced Test: overs bowled, what the model and the market said, forecast wet hours.
* I6. Match length. Simulated mean overs against real overs, and the share of Tests the simulator and the real
  matches finish inside 3 and 4 days' worth of overs, on priced Tests and on all 297 (from the fold simulations'
  `x_overs`; if the simulation files hold no length distribution, only the means).

**How the three explanations are told apart.** Noise: N1 and N2 do not reject and S1 includes zero. Shift: S1 or
S3 excludes zero. Information: I3 passes for the market adding to the model. More than one can hold; if none
clears its bar the report says the cause is not established.

**OddsPortal.** If `data/markets/oddsportal/` holds a Test table with draw prices when the scoring is run, N3 and
I1 to I3 are repeated on every held-out Test it prices, with the same rules. If not, the report says to rerun
`reports/cricket-test-draws-2026-12-21.py` once it lands.

## Part 2: candidate fixes

Written on December 21 after part 1 was run (`reports/cricket-test-draws-2026-12-21.json`, key `diagnosis`) and
before either candidate was computed or scored.

**What part 1 showed, all of it seen before choosing these.**

* 42 priced Tests, 8 drawn. The model said 3.8 draws (N1 p = 0.03), the market 6.6 (p = 0.66). Allowing for the
  block having been picked, N2 p = 0.61. The model's miss from the first priced Test on is +0.074 [-0.013, +0.172];
  that minus the earlier miss is +0.091 [-0.004, +0.193].
* The model's own draw chance fell: 14.9% on the 2019-22 folds, 12.9% from 2023 to mid-2025, 9.0% since. Draws
  went 14.7%, 9.1%, 16.4%. All Tests: 4% drawn in 2024, 7.5% in 2025, 22.6% in 2026. The eight years before the
  first priced Test had 12.3%, or 13.5% at the later host mix; the later rate (16.4% of 55) is not different from
  either (p = 0.39, 0.54).
* On priced Tests the simulator's matches are 22 overs shorter than the real ones [-46, +3]; on the other 255 they
  are level (+2 [-6, +11]). The market's draw price is above the model's by 0.067 [+0.041, +0.101], and the gap is
  widest where the simulator expects a short match (slope on expected overs excludes zero) and where rain is
  forecast or usual. Six of the eight draws went 350 overs or more with no rain forecast.
* Draw only, the model's chance scores level with the market's (log loss -0.004 [-0.101, +0.106]). Stacking: the
  market's draw price does not add to the model's (p = 0.89; leave-one-out worse); the model's adds to the
  market's on the likelihood-ratio test a day out (p = 0.02) but not leave-one-out. Neither direction meets the
  declared rule.
* By host on priced Tests (model / market / drawn): the table in the json, including South Africa 3% / 14% / 0 of
  5 and New Zealand 9% / 12% / 3 of 5.

So the market holds no draw information the model lacks that 42 Tests can show. What differs is the level: the
simulator's draw chance has followed the short Tests of 2024-25 down, and the market's has not. Both candidates
therefore work on the level and spread of the model's draw chance, not on new inputs. Rain was already tested and
found null (12 December), so no rain candidate is declared.

**F1. Half simulator, half the host's draw record.** The draw analogue of the Elo blend. For each fold, a
results-only draw rate by host country from Tests that ended before the fold's cut-off and started in the eight
years before it: (draws at that host + 20 x the all-host rate) / (Tests at that host + 20). New draw chance:
the average of the simulator's draw log-odds and that rate's log-odds, weight one half each. The two sides share
the rest in the simulator's proportion, so the two-way price does not change. Eight years, 20 and one half are
set here and not tuned. Reported beside it, not tested: the same with the record updated to the day before each
Test, and with the two weights fitted on the held-out Tests of earlier folds.

**F2. Recalibrated draw chance.** Draw log-odds = a + b x the simulator's draw log-odds, with a and b fitted by
logistic regression on the held-out Tests of all earlier folds. The first four folds (fewer than 60 earlier
held-out Tests) keep the simulator's chance. The sides share the rest as in F1.

**Scores.** Three-way log loss on the pre-toss forecast, 297 Tests, candidate minus simulator, paired bootstrap.
Because the two-way price is untouched, this difference is exactly the difference in draw-only log loss. On
priced Tests the scorer's rule (toss known where the price saw it), 42 at the close.

**Pass rule, each candidate on its own:**

1. On the 297 Tests the interval for candidate minus simulator lies wholly below zero.
2. On the 42 priced Tests the point estimate of candidate minus simulator is not above zero.
3. Neither half (2019-22 folds, 2023-26 folds) is worse than the simulator by more than 0.002 at the point
   estimate.

Two candidates are tested at 95% each; with two tries one false pass has about a one in ten chance, and the report
says so if only one passes. Also reported: draw said against drawn, draw-only Brier, candidate minus market on
priced Tests, and by fold.

**If one passes** it goes in as an optional step for `models.intl.schedule`, off unless an environment variable is
set, with the simulator's own draw chance kept beside the published one. It is not switched on in any workflow.
If both pass, F1 (no fitted parameter) is the one implemented. If neither passes, nothing is implemented.
