# Cricket: where the match-winner forecasts lose (declaration)

Written December 19, 2026, before any log-loss cost below was computed. Tracker item: BeatingAnything #1, "Find
where it loses". The report that follows this file is `reports/cricket-where-it-loses-2026-12-19.md`.

## What the repository holds

Per-match forecasts are not committed for any cricket format. The IPL process backtest writes
`data/processed/process_<year>.parquet` and the Test walk-forward writes its cache under `data/processed/`; both
paths are gitignored. Rebuilding them needs a full ball-model fit, which imports `numba`; `numba` is in none of
the repository's dependency files, so it is not installed for this run and the fits are not rerun. The ODI model has
no match-level walk-forward at all. IPL market captures (Kalshi, Polymarket, Pinnacle, Betfair) are gitignored and
absent. Test prices are committed (`data/markets/test/prices.csv.gz`, 44 Tests), but with no per-match model
forecasts beside them they can only be used through the committed aggregate comparison.

So this analysis is limited to aggregate tables already committed:

* Tests: `models/intl/static/walkforward_test.json` (153 held-out Tests, 136 decided, adopted build `adopted:lofo`).
* IPL: `docs/models/ipl/data/diagnostics.json` (`oos`: IPL 2026, 71 matches, ratings fitted before 2025-06-01,
  real XIs) and the process-backtest and market tables in `docs/models/ipl/data/method.md` section 11 (IPL
  2024-26, 210 matches; IPL 2026 against Kalshi, Pinnacle and Betfair).

These tables were read while checking what exists, before this file was written. Nothing here is a new
out-of-sample test; the declaration fixes the measure and the ranking rule so they are not chosen after the costs
are seen.

## Measure

For a group of n matches with mean forecast p for an event and observed rate w, the cost of the gap is the log loss
saved by replacing p with w for every match in the group: n x KL(w || p), in nats, binary events only. Using the group
mean in place of each match's forecast makes this an approximation. It is an in-sample ceiling: it is what a
perfect fix of that one gap would have saved on these same matches, not what a fix would save on new ones.

Sampling noise alone makes the cost positive. Under a calibrated forecast, 2 x n x KL is about chi-squared with one
degree of freedom per group, so the expected cost from noise is 0.5 nats per group. Each gap is reported with its
cost, its noise expectation, the excess (cost minus noise expectation) and the G-test p-value
(2 x total cost against chi-squared with one degree of freedom per group).

Where a committed table already gives a held-out log-loss difference (model against Elo, against a market, between
information states), that difference times its n is used as the cost, with its committed interval or standard
error, and no noise correction.

## Gaps measured

Tests (two-way unless marked):

1. Favourite size: calibration curve in the five committed favourite bins (50-60% to 90-100%), model and Elo.
2. Overall confidence: the committed out-of-fold temperature result (`ll2` against `ll2_scaled_lofo`).
3. Home side: quoted and actual home win rate (three-way home-win event, 151 Tests).
4. Draws: quoted against actual draw rate in the four committed quarters (draw / no draw).
5. Ranking of sides: the gap to Elo (two-way, committed paired interval).
6. Market, closing consensus price (34 decided Tests), and the draw rate at close (36 Tests).
7. First-innings totals: bias, spread and interval coverage as committed. Not convertible to match log loss
   from aggregates; reported, not ranked.

IPL:

1. Calibration curve: the committed four-bin reliability of P(side batting first wins), IPL 2026 held out.
2. Chasing: mean simulated chase-win probability against the actual chase-win rate (IPL 2026 held out; IPL 2025-26
   in-sample replay for comparison).
3. Wrong projected lineups and toss: the process-backtest log-loss difference between `pre_news` and `post_toss`
   (210 matches), which bundles the XIs and the toss; and `hindsight` against `post_toss` for batting order and
   bowling plan.
4. Market: model minus Kalshi and minus Betfair at each state (IPL 2026, committed table).
5. First-innings totals and powerplays: bias, RMSE against a constant, quantile coverage. Reported, not ranked.

## Not measurable from committed data

Venue (any format), toss and chasing in Tests, wrong projected lineups in Tests (the walk-forward uses the XIs that
played), favourite-size bins for IPL, every ODI match-level split, and any per-source (Betfair alone, Kalshi alone)
Test comparison. These wait on the per-match forecast files.

## Ranking rule

Gaps are ranked by excess cost per format, in nats, then expressed per scored match of that format. A gap counts as
distinguishable from noise only if its G-test p-value is below 0.05 or its committed interval excludes zero.
Overlapping gaps (the IPL calibration curve contains the chasing bias) are flagged and not summed. No threshold,
group or measure is changed after the costs are computed; failures and nulls are reported as they come out.
