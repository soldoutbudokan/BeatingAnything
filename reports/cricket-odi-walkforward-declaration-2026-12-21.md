# ODI match-level walk-forward: declaration

Written December 21, 2026, before any ODI fold was fitted or simulated.

## What is tested

Whether the ball-by-ball ODI model (`models/intl`, format key `odi`), refitted on data before a cut-off, prices
unseen ODIs better than a results-only Elo, a coin, and the market.

## The forecast

* **Folds.** Half-year cut-offs, the same dates as the Test harness. Must run: `f2025` (2025-07-01), `h2026a`
  (2026-01-01), `h2026b` (2026-07-01). Run if the CPU budget allows, in this order going back: `h2025a`, `f2024`,
  `h2024a`, `f2023`, `h2023a`. A fold scores the six months after its cut-off. Every fold that gets fitted is reported;
  none is dropped after its result is seen.
* **Fit.** Deliveries before the cut-off only. Settings are the adopted ODI ones, pinned
  (`models/intl/static/hyper_odi.json`: half-life 9 years, its penalties). 600 iterations at most, as the Test folds.
  A fold may start the optimiser from another fold's solution; the objective is convex, so this changes run time, not
  the answer. Ratings and simulator parameters are built by the published code (`ratings.main("odi")`) with the rated
  pool 48 months and the reference deliveries 46 months behind the cut-off, as in the live build. Shock sizes are the
  fold's own in-sample ones, as the published ODI build uses. No ODI-specific change to the model or the simulator.
* **Matches.** Every men's ODI in Cricsheet inside a fold's window with a winner or a tie, both XIs listed, and
  deliveries for both sides. Rain-shortened matches are kept and simulated as 50-over matches (the forecast is made
  before the rain). No-results are left out. Afghanistan's matches are not in Cricsheet.
* **Simulation.** The published simulator (`docs/models/cricket/sim.js` through `models/intl/sim_cli.js`), 10,000
  runs per match, two runs: pre-toss (half each way) and toss-known (the side that really batted first). Side A is the
  home side, else Cricsheet's first side. A player the fold has no rating for gets the simulator's role prior.
* **Score.** Forecast = P(A wins) + half P(tie). Outcome = 1, 0, or 0.5 for a tie. Log loss, natural log.

## What the backtest knows that a live forecast would not

* The XIs that played, and the order they batted in.
* How many overs each bowler bowled in each phase of that match (scaled to 50 overs; a side with fewer than five
  bowlers used is topped up from its players' usual overs before the cut-off). A live forecast has to guess the plan.
* For the toss-known run only: who batted first.
* The adopted ODI settings (half-life, penalties) were chosen in late 2026 on per-ball log loss, using data to 2026.
  The folds are fresh for match outcomes but not for those choices. The simulator's design was built on the same data.

It does not know: the result, anything in the match's deliveries apart from the items above, or any later match.

## Benchmarks

* **Elo.** The Test benchmark's code on Cricsheet's ODIs (`models/intl/backtest/elo.py`), K, home bonus and yearly
  regression tuned on decided ODIs from 2008 to the first fitted cut-off (the December 20 grid in
  `models/intl/market/odi_score.py`). A result counts once its match is over. Also Elo frozen at each fold's cut-off.
* **Coin.** 0.5.
* **Market.** `data/markets/odi/prices.csv.gz` (82 priced ODIs, Kalshi and Polymarket). Consensus = median over
  sources of the margin-free price of Cricsheet's first side, where a non-win pays half, at three states: `h24`,
  `pre_news` (3 hours before), `post_toss` (10 minutes before).

## Tests and pass rules

All differences are paired over matches with 95% bootstrap intervals (10,000 resamples of matches). A difference is
called better or worse only if its interval excludes zero; otherwise the report says the interval includes zero.

1. **Primary: model minus Elo**, pre-toss forecast, all held-out ODIs scored. Pass: interval below zero. Fail:
   interval above zero. Otherwise: not separated.
2. **Model minus coin**, same matches, same rule.
3. **Model minus market consensus** on the priced ODIs, at each state: the pre-toss forecast against `h24` and
   `pre_news`; the toss-known forecast against `post_toss` (the pre-toss forecast against `post_toss` is shown too).
   Same rule. The model has the real XIs at every state; the market at `h24` and `pre_news` did not.
4. **Calibration of favourites**: mean chance quoted for the favourite against the share that won, by band, and the
   log-odds scale that would minimise the loss (below 1 means too sure). Descriptive; no pass rule.

Secondary, reported but not the headline:

* The same table on ODIs between two full members.
* Model minus Elo frozen at the cut-off.
* A fixed even blend of model and Elo in log-odds (weight 0.5, not tuned), against Elo and against the market.
* The same intervals with whole series resampled instead of matches.
* If time allows: the same folds with a real bowling type for unrated bowlers (`sub_unrated`, the fix adopted for
  Tests). It is a variant, not the published ODI model.
* First-innings totals: forecast minus actual, and the share inside the 5-95% range.

Nothing is tuned on the scored matches.

## What I had seen before writing this

* The December 20 ODI benchmark: Elo minus market +0.008 [-0.062, +0.077] at `pre_news` on 82 priced ODIs; neither
  beats a coin (`data/markets/odi/elo_vs_market.csv`, `reports/cricket-test-books-2026-12-20.md`).
* The Test walk-forward results in `CRICKET-TEST-PLAN.md`: the Test simulator does not beat Elo; a half-Elo blend is
  level with Elo. That is why the blend and the unrated-bowler variant are listed as secondary here.
* The price table's columns and counts, and the count of ODIs by half-year.
* No ODI fold fit, no ODI held-out simulation and no ODI model score of any kind.

## Amendments (December 21, 2026, 20:30 UTC, before any fold was scored)

* **Folds start only from earlier folds.** The run plan was going to start each earlier fold's fit from the later
  fold's solution. The fits stop at 600 iterations, a little short of full convergence (the last 100 iterations of
  `f2025` moved the loss by 1.2 in 740,606), so a trace of later data could have stayed in the starting point.
  `f2025` was fitted cold; `h2026a` starts from it and `h2026b` from `h2026a`; `h2023a` is fitted cold and each fold up
  to `h2025a` starts from the one before it in time.
* **All eight folds are run.** The machine is free, so the CPU limit no longer decides. At the time of writing only
  `f2025` had been fitted and simulated, and none of its forecasts had been scored or read.

## Second amendment (21 December, 20:42 UTC, still before any fold was scored)

Two of the secondary comparisons could change the published ODI model, so their rules are fixed here:

* **Blend.** If the even blend of model and Elo beats the model on all held-out ODIs (blend minus model, pre-toss,
  interval below zero), it becomes an option for the published ODI schedule, off by default, as for Tests.
* **Unrated bowlers.** If `odi_sub` beats the published build on the same ODIs (interval below zero), it becomes an
  option in the same way.

Otherwise each is reported and left out. Neither is switched on without the owner's word. As there are two rules, the
97.5% intervals are given beside the 95% ones.
