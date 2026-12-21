# IPL walk-forward against closing odds: declaration

December 21, 2026. Written before any forecast below was made or scored. At this point the Cricsheet download
has been ingested and nothing else has run: no fold is fitted, no match is forecast, no forecast has been set
beside a price.

## What is tested

Whether the IPL model's pre-match win chances, made with nothing from the match or after it, score as well as
the closing odds, as well as a results-only Elo, and whether they are calibrated.

## Forecasts

* **Seasons.** 2024, 2025 and 2026 for certain. 2023 is added if the first fit shows that four fits and their
  simulations stay inside about an hour of locked CPU. That choice is made on fit time alone, before any forecast
  is scored. Seasons before 2023 are left out: the lineup projection assumes a twelve (the Impact Player rule,
  from 2023).
* **Fit.** For season Y the ball model (`models/ipl/fit.py`, settings in `models/ipl/static/hyper.json`) is fitted
  on every T20 delivery dated before the first IPL match of season Y. Player covariates (role, league mix,
  experience) are rebuilt from those deliveries only. Players with no delivery before the cut-off get the
  model's prior for an unseen player. The season environment for Y is the one fitted for Y-1. Extras tables use
  the three IPL seasons before Y. The match shock is estimated by the published recipe on IPL seasons Y-4 to
  Y-1, with the direction taken from the environment change between Y-6 and Y-1 (the published recipe uses
  2022-26 and 2021 to 2026). Each fit starts from the previous season's solution; the problem is convex, so
  this only saves time.
* **Lineups and states** (`models/ipl/process.py`, unchanged). `pre_news`: the twelve, order and bowling plan are
  projected from the side's earlier matches; toss unknown. `post_toss`: the players who took part and the side
  batting first are known; order and plan are still projected. 4,000 simulations per match and state, seeds as
  in `process.run`.
* **Elo.** Results only, on IPL matches from 2008, updated match by match, no home term, new sides start at
  1500. K (grid 8, 12, 16, 20, 24, 32) and the share of a rating carried into the next season (grid 0.5, 0.7,
  0.85, 1.0) are picked on log loss over IPL seasons 2012 to the season before the first scored one, then
  frozen. Elo knows neither toss nor XI.
* **Matches.** Full-length IPL matches with a winner. Shortened matches, no-results and ties are left out.

## Prices

1. **Closing odds, 2010-26**: the third-party OddsPortal scrape, read from outside the repository with
   `models/ipl/market/closing_file.py` (`key`, then `usable`: margin 0 to 12%, a winner). The chance is the two
   implied chances scaled to sum to one. Nothing from the file is written to the repository except summary
   numbers. Closing odds are taken after the toss and the team sheets.
2. **Captured prices, 2026** (`data/markets/ipl/prices.csv.gz`): Betfair, Pinnacle and Kalshi at `pre_news`
   (three hours before the start) and `post_toss` (ten minutes before), joined on the two sides and the start
   date in India. Polymarket's nine 2025 fixtures at `pre_news` are reported and are too few to test.

## Tests and pass rules

Log loss differences are paired by match. Intervals are 95% percentile intervals from 10,000 bootstrap
resamples of matches (seed 0). A difference is called better or worse only if its interval excludes zero;
otherwise the report says the interval includes zero.

| # | Difference in log loss | Matches | Reading |
|---|---|---|---|
| T1 (primary) | model `post_toss` minus closing odds | all scored seasons with a usable closing price, pooled | same information on both sides |
| T2 | model `pre_news` minus closing odds | as T1 | the model is short of the toss and the XI |
| T3 | model `pre_news` minus Elo | all scored matches | same information (neither knows the toss or XI) |
| T4 | model `post_toss` minus Elo; closing odds minus Elo; each of model, Elo, closing odds minus a coin | as available | context |
| T5 | 2026: model `pre_news` minus each source at `pre_news`; model `post_toss` minus each source at `post_toss` | matches the source prices | Betfair is the reference; Pinnacle and Kalshi are the same matches again, not new evidence |
| T6 | calibration slope: logistic regression of the result on the model's log odds, both orientations of each match, bootstrap by match | all scored matches, each state | calibrated if the interval includes 1 |

T1 to T5 are also reported by season. Season rows are for reading, not separate tests. A reliability table
(chance quoted for the favourite against how often it won) goes with T6.

No parameter is tuned on a scored match. No blend, recalibration or other change is fitted in this run. If one
is suggested by the results it is a new declaration.

## What is not walk-forward

* The model's design, its hyper-parameters (`hyper.json`, chosen on per-ball log loss of deliveries after 1 June
  2025, which includes IPL 2026), the simulator, and the lineup projection's constants were all settled with
  2024-26 in view. Only the fitted coefficients, covariates, extras and shocks here are from before each season.
* Bowling style, batting hand, date of birth and nationality are fixed facts about players, read from files
  built in 2026.
* The `post_toss` state uses the players who took part, which includes the Impact Player actually used; at the
  toss only the five options are named.

## Already seen

* The published process backtest on IPL 2024-26 (`docs/models/ipl/data/method.md` section 11): 210 matches,
  `pre_news` 0.7022 and `post_toss` 0.6929 against a coin's 0.6931; against Polymarket 2025 and Kalshi, Pinnacle
  and Betfair 2026 the model was level within one or two standard errors. The 2024 and 2025 parameter files
  behind those numbers no longer exist and no script wrote them, so the fits here are new.
* The closing-odds file against a coin by era (`reports/cricket-odds-sources-2026-12-20.md`): not
  distinguishable from a coin over sixteen seasons.
* Never seen: any model forecast beside the closing-odds file, or beside an IPL Elo.

## Amendment (December 21, 2026, 20:30 UTC, before any fit had finished)

* **2023 is included.** The rule above added it only if four fits stayed inside about an hour of a shared machine. The
  first fit (2023) was cut off by a restart after 16 minutes, so four take longer than that. The machine is now free
  and the limit no longer applies. No season's fit had finished and no match had been forecast.

## Second amendment (December 21, 2026, 20:44 UTC, before any match was forecast)

* **Direction of the match shock.** The first fold fitted (2023) came out with a match shock of 2.72 and an innings
  shock of 3.46, 13 and 17 times the published build's 0.21. The shock's size is the spread of the two innings'
  residual scoring divided by what one unit along its direction does to runs. The declared direction was the change
  between two seasons, for this fold 2017 and 2022, which scored alike (8.15 and 8.17 runs an over), so one unit moved
  runs by 0.017 a ball against 0.26 for the published direction. The division blew up.
* **New rule, every fold:** the direction along which the fitted season terms move as scoring rises, that is the slope
  of the season terms on runs a ball over all IPL seasons before the forecast season. In the 2023 fold one unit is
  worth 0.150 runs a ball and the shocks are 0.31 and 0.40. The rule has no window to choose. (On the same fold a
  ten-season window gives 0.164 runs a ball; six seasons, 0.073, is badly placed like the pair.) The shock's size in runs
  is the same as before; its shape changes.
* **Seen when this was written:** the shock sizes and directions of the 2023 fold. No match had been forecast from any
  fold, and the 2024 to 2026 folds had not been fitted.

## Third amendment (December 21, 2026, 21:17 UTC, before any match was forecast)

An independent reviewer read the code and the data. What changed:

* **Short lists.** A side that used no Impact Player is listed with eleven names, and the list gives the result away: in
  24 of the 279 matches one side is short, and it won 23 of them. The simulator would also have played it a man short.
  `post_toss` now completes such a list to twelve with the side's next most-used available player, at most four of them
  from overseas, as `pre_news` does. `models/ipl/process.py` keeps its old behaviour unless asked.
* **What T1 covers.** The closing odds are usable for 55 of the 71 matches of 2023, 69 of 70 in 2024, 63 of 68 in 2025
  and 10 of 70 in 2026: 197 of 279. T1 and T2 are in effect tests on 2023 to 2025.
* **Captured prices.** Every `post_toss` quote of 2026 is under 20 minutes old at ten minutes to the start, so each was
  made after the toss.
* **Hindsight missing from the list above.** The classifier that gives unlabelled bowlers a type was trained on
  deliveries to December 2026. It labels 5 of the 236 men who bowled in IPL 2023 to 2026, for 0.9% of the balls.
* **Seen when this was written:** the counts above. The 2023 and 2024 folds are fitted (the 2023 fit resumed from a
  checkpoint after a restart; both converged), 2025 is fitting, and no match has been forecast from any fold.
