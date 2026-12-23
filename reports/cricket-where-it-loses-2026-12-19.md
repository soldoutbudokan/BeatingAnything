# Cricket: where the match-winner forecasts lose

> **Correction, 22 December 2026.** The Test forecasts scored below were simulated with the overs each bowler really bowled, which no
> forecast knows, so the simulator's scores are a little too good: on the 258 decided Tests of 2019 to 2026 its two-way log loss was
> 0.5985 that way and is 0.6073 with bowling plans from earlier Tests. The text below is as first written. See
> [cricket-fresh-eyes-2026-12-22.md](cricket-fresh-eyes-2026-12-22.md).

December 19, 2026. Tracker item BeatingAnything #1. The measure and ranking were declared first, in
[cricket-where-it-loses-declaration-2026-12-19.md](cricket-where-it-loses-declaration-2026-12-19.md) (commit
`6e0cf95`). Numbers come from [cricket-where-it-loses-2026-12-19.py](cricket-where-it-loses-2026-12-19.py), which
writes [cricket-where-it-loses-2026-12-19.json](cricket-where-it-loses-2026-12-19.json). No model changed.

## Summary

* **No gap is distinguishable from noise.** Every cost below has a G-test p-value above 0.05 or an interval that
  includes zero. The ranking shows where to look, not what to fix.
* **Tests: the largest cost is ranking the sides, not calibration.** The model is 0.019 nats a match behind Elo
  (2.6 nats over 136 Tests, [-0.022, +0.061]). Tempering its confidence out of fold saves only 0.0009 a match. Next
  are big favourites: the 44 sides quoted 80% or more won 75%, which is 2.6 of the 3.9 nats in the calibration
  curve. Then draws: at the 36 Tests with a closing price the model said 9.4%, the market 15.7%, and 19.4% were drawn.
* **IPL: the largest cost is not knowing the lineups and toss.** Three hours out the model loses 0.0093 nats a match
  against the same model after the toss (210 matches). Projecting the batting order and bowling plan costs nothing
  (0.0001 ± 0.0069). In IPL 2026, held out, chasers won 63.4% against the 54.9% the model gave them (p = 0.15).
* **Market, 2026:** the IPL model was level with or ahead of Kalshi and Betfair at both states (all within one
  standard error and a half). In Tests it was 0.036 nats a match behind the closing consensus on 34 Tests
  ([-0.053, +0.131]).
* **Most of the item is blocked.** No per-match forecasts are committed for any format, and they cannot be rebuilt
  here (see below). Venue, toss and chasing in Tests, lineup errors in Tests, IPL favourite-size bins, every ODI split
  and the per-source Betfair and Kalshi comparison for Tests wait on those files.

## What was available

| Needed | In the repository? |
|---|---|
| IPL per-match forecasts (`data/processed/process_<year>.parquet`) | No. `data/processed/` is gitignored |
| Test per-match walk-forward forecasts (backtest cache) | No. Same directory |
| ODI match-level backtest | Not built. The ODI model has a per-ball holdout only |
| Rebuilding the forecasts | Not possible here. The ball-model fit imports `numba`, which is in none of the dependency files |
| IPL 2026 prices (Kalshi, Polymarket, Pinnacle, Betfair) | No. Captures are gitignored. Kalshi has a no-key collector, but it was not run: without per-match forecasts the prices could not be paired with anything |
| Test prices 2025-26 (Kalshi, Polymarket, Pinnacle, Betfair) | Yes, 44 Tests (`data/markets/test/prices.csv.gz`). Usable only through the committed aggregate comparison |
| Aggregate held-out tables | Yes: `models/intl/static/walkforward_test.json` (153 Tests), `docs/models/ipl/data/diagnostics.json` (`oos`, IPL 2026), `docs/models/ipl/data/method.md` section 11 |

The published schedules are also committed twice a day from November 20. They hold genuine pre-match forecasts for
25 Tests and 41 ODIs, but only 3 of those Tests and about 10 of those ODIs have been completed, and their results are not
committed. Too few to grade; this is a route that fills up over time.

## Measure

Each gap's cost is the log loss saved by replacing the group's mean forecast with its observed rate: n x KL(observed
|| forecast), in nats. Noise alone gives about 0.5 nats per group, so the excess (cost minus 0.5 per group) is what
gets ranked. Where a committed table gives a held-out log-loss difference, the difference times n is the cost.
Costs from bins use the bin mean for every match in the bin, so they are approximate. They are also in-sample
ceilings: what a perfect fix would have saved on these same matches.

## Ranking

Tests (136 decided, 153 with the draw):

| # | Gap | n | Cost (nats) | Excess | Excess per match | Evidence |
|---|---|---|---|---|---|---|
| 1 | Ranking of sides: the model against Elo | 136 | 2.57 | 2.57 | +0.019 | [-0.022, +0.061] |
| 2 | Favourite size, calibration curve (5 bins) | 136 | 3.87 | 1.37 | +0.010 | p = 0.17 |
| 3 | Closing consensus price, two-way | 34 | 1.22 | 1.22 | +0.036 | [-0.053, +0.131] |
| 4 | Draw rate at the priced Tests, close | 36 | 1.70 | 1.20 | +0.033 | p = 0.066 |
| 5 | Draw rate at the priced Tests, 24 hours out | 34 | 1.00 | 0.50 | +0.015 | p = 0.16 |
| 6 | Overall confidence (out-of-fold temperature) | 136 | 0.12 | 0.12 | +0.0009 | scale 0.68 in sample |
| 7 | Home side (three-way home win: 54.1% said, 51.7% won) | 151 | 0.18 | -0.32 | | p = 0.55 |
| 8 | Draws by quarter of quoted draw chance | 153 | 0.72 | -1.29 | | p = 0.84 |

Rows 1, 2 and 6 overlap: the gap to Elo contains any calibration cost. Rows 3 to 5 are the same few priced Tests.

IPL:

| # | Gap | n | Cost (nats) | Excess | Excess per match | Evidence |
|---|---|---|---|---|---|---|
| 1 | Lineups and toss unknown (`pre_news` minus `post_toss`, 2024-26) | 210 | 1.95 | 1.95 | +0.0093 | no SE committed |
| 2 | Calibration curve, P(side batting first wins), 2026 held out (4 bins) | 71 | 2.93 | 0.93 | +0.013 | p = 0.21 |
| 3 | Chasing: 54.9% said, 63.4% won, 2026 held out | 71 | 1.05 | 0.55 | +0.008 | p = 0.15 |
| 4 | Batting order and bowling plan projected (`post_toss` minus `hindsight`) | 210 | 0.02 | 0.02 | +0.0001 | ± 0.0069 |
| | Chasing in the 2025-26 in-sample replay (55.1% said, 57.1% won) | 141 | 0.12 | -0.38 | | p = 0.63 |

Row 3 is inside row 2. Row 1 bundles the XIs (80.5% of the projected 12 played; 56% in a side's first match of a
season) with the toss; the committed tables cannot split them.

Across both formats the three largest excess costs are the Test gap to Elo (2.57 nats), the IPL lineup-and-toss gap
(1.95) and Test favourite size (1.37).

## The splits in detail

### Tests: calibration curve (two-way, walk-forward, 136 decided)

| Quoted favourite | n | Model said | Won | Cost | Elo n | Elo said | Elo won | Elo cost |
|---|---|---|---|---|---|---|---|---|
| 50-60% | 40 | 55.5% | 65.0% | 0.75 | 29 | 55.4% | 62.1% | 0.26 |
| 60-70% | 23 | 65.2% | 56.5% | 0.37 | 30 | 65.2% | 53.3% | 0.90 |
| 70-80% | 29 | 75.4% | 79.3% | 0.13 | 32 | 75.3% | 71.9% | 0.10 |
| 80-90% | 34 | 84.4% | 73.5% | 1.32 | 32 | 84.6% | 84.4% | 0.00 |
| 90-100% | 10 | 94.7% | 80.0% | 1.30 | 13 | 93.4% | 76.9% | 1.82 |
| Total | 136 | | | 3.87 (p = 0.17) | 136 | | | 3.07 (p = 0.29) |

The model is too sure at the top and not sure enough at the bottom, so one temperature cannot fix it: the
out-of-fold scale saves 0.0009 a match. Elo has the same overreach above 90%; its other bins are closer. The two
curves cost about the same, so most of the 0.019 gap to Elo is in which side the model makes favourite, not in how
sure it is.

### Tests: draws

Over all 153 held-out Tests the model's draw rate is right (12.0% said, 11.1% drawn) and the quarters are within
noise. At the 36 Tests with a closing price it is not: 9.4% said, 19.4% drawn (cost 1.70 nats, p = 0.066), against
the market's 15.7% (0.18 nats). These are all 2025-26 Tests; the Test plan notes that 10 of the 17
backtest draws went 350 overs or more.

### Tests: market (closing consensus, committed aggregate)

| State | Kind | n | Model minus market | 95% interval |
|---|---|---|---|---|
| Close | two-way | 34 | +0.036 | [-0.053, +0.131] |
| Close | three-way | 36 | +0.023 | [-0.083, +0.147] |
| 24 hours out | two-way | 31 | +0.017 | [-0.088, +0.134] |
| 24 hours out | three-way | 34 | -0.037 | [-0.133, +0.071] |

Calibration slopes at close: model 0.31 ± 0.30, market 0.42 ± 0.34 (both below 1 on 34 Tests). The committed table
pools the sources into a consensus; Betfair (19 decided at close) and Kalshi (28) cannot be scored separately without
the per-match forecasts.

### IPL: calibration curve, 2026 held out (real XIs, ratings fitted before June 2025)

| Model P(bat first wins) | n | Bat first won | Cost |
|---|---|---|---|
| 30.9% | 2 | 50.0% | 0.16 |
| 41.1% | 35 | 37.1% | 0.12 |
| 49.6% | 32 | 37.5% | 0.95 |
| 57.4% | 2 | 0.0% | 1.71 |

The model barely moves off 50% (69 of 71 matches in the two middle bins, means 41% and 50%), and its log loss is 0.690 against a coin's
0.693. The cost sits in the matches it called even, where the chasing side won 62.5%. That is the chasing gap again:
the model leaned to the chaser (54.9%) but 2026 leaned harder (63.4%), and prior seasons had the side batting first
winning 51%. In the 2025-26 replay the same lean was close (55.1% against 57.1%).

### IPL: market, 2026 (committed table, method.md section 11)

| State | Source | n | Model minus market | SE |
|---|---|---|---|---|
| pre_news | Kalshi | 70 | -0.0067 | 0.0188 |
| pre_news | Betfair | 70 | -0.0091 | 0.0180 |
| post_toss | Kalshi | 70 | -0.0250 | 0.0207 |
| post_toss | Betfair | 70 | -0.0135 | 0.0187 |

Negative means the model was better. No market beat a coin flip over the season. The per-match prices are not in
the repository, so these cannot be split by favourite size, toss or venue.

### Totals (reported, not ranked)

These cannot be turned into match log loss from aggregates.

| | Model | Actual |
|---|---|---|
| Tests, first-innings total: bias, MAE | +4.4 runs, 105 | |
| Tests: SD ratio; inside 90% / 50% range | 0.95; 90.9% / 54.3% | 90% / 50% |
| IPL 2026 held out, first-innings total | 195.1 (RMSE 36.2) | 195.8 (a constant: RMSE 37.4; venue mean: 38.7) |
| IPL 2026, first-innings powerplay | 57.5 (SD 14.1) | 59.0 (SD 17.0) |
| IPL 2026, second-innings total | 178.4 | 180.8 |
| IPL 2026, second-innings powerplay | 60.4 | 62.1 |
| IPL bat-first winning margin, 2022-26 replay | 37.5 | 32.8 |
| IPL bat-first winning margin, 2026 held out | 40.3 | 46.0 (26 matches) |

The IPL first-innings total forecast beats a constant by 1.2 runs of RMSE. Its upper tail is slightly short
(86% of totals fall below the simulated 90th percentile). Powerplays run 1.5 to 1.7 runs low and their spread is too small. The margin bias
reverses in 2026 on 26 matches.

## Not measured

* **Venue**, any format: no committed table splits by ground.
* **Toss and chasing in Tests**: not in the walk-forward tables.
* **Wrong projected lineups in Tests**: the walk-forward uses the XIs that played.
* **IPL favourite size**: the committed reliability bins are by the side batting first, not by favourite.
* **ODIs**: no match-level backtest exists.
* **Betfair and Kalshi separately for Tests, and any IPL 2026 market split**: need the per-match forecasts beside
  the prices. The IPL prices themselves are also not committed.

## What would unblock the rest

Commit the per-match forecast tables as CSV from a machine that can run the fits: the IPL process backtest
(`process_2024` to `process_2026`: match, state, projected and actual XIs, toss, venue, forecast, result,
first-innings forecast and actual) and the Test walk-forward per-match file. With those and the committed Test
prices, every split above can be run per match with a bootstrap instead of bin approximations, and the 2026 IPL
prices can be rejoined from a fresh no-key Kalshi capture. Betfair for IPL needs the OddsPapi key, which this run
does not use.
