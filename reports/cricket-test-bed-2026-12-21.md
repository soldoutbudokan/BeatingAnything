# Cricket: a bigger test bed (first pass)

December 21, 2026. Tracker item BeatingAnything #2. Numbers come from `python -m models.intl.market.testbed`, which
writes `data/markets/testbed.csv`. No model changed, nothing was fetched: every number is from files already
tracked in the repository.

## Summary

* **The test bed is not bigger yet.** From 1 January 2026 the repository holds prices for 168 matches (72 IPL,
  63 ODIs, 33 Tests) and none for the Big Bash, SA20, ILT20, PSL, T20 Internationals, CPL or MLC. Of those, 64
  can be scored today: 63 ODIs (results-only Elo) and one Test (the published projection). That is fewer than the
  ~70 IPL 2026 matches the item set out to replace.
* **Headline, 63 decided ODIs, Elo against the consensus three hours out:** Elo 0.730 nats a match, market 0.691,
  Elo minus market **+0.039 [-0.043, +0.120]** in log loss and +0.017 [-0.020, +0.053] in Brier score. The market
  itself is barely better than a coin here (log 2 = 0.693). Neither difference is distinguishable from noise. This
  is a cut by date of the 82-ODI benchmark declared on December 20 (+0.008 there), not a new test.
* **The published projections** (the forward ledger) have six decided, priced ODIs (+0.014 [-0.047, +0.070] against
  the three-hours-out consensus; five of the six projections were built before that price) and one decided Test. A record, not a test.
* **Everything else in the item is blocked here**: the T20 leagues' prices, every T20 result and every T20 model
  forecast. What each needs is below.

## Census: matches from 1 January 2026 with a price in the repository

| Competition | Priced | Kalshi or Polymarket | A bookmaker | Scored now |
|---|---|---|---|---|
| Big Bash League | 0 | 0 | 0 | 0 |
| SA20 | 0 | 0 | 0 | 0 |
| ILT20 | 0 | 0 | 0 | 0 |
| Pakistan Super League | 0 | 0 | 0 | 0 |
| T20 Internationals | 0 | 0 | 0 | 0 |
| Caribbean Premier League | 0 | 0 | 0 | 0 |
| Major League Cricket | 0 | 0 | 0 | 0 |
| Indian Premier League | 72 | 14 (Kalshi; no Polymarket in 2026) | 72 (Pinnacle, Betfair) | 0 |
| ODIs | 63 | 63 | 0 | 63 |
| Tests | 33 | 33 | 24 | 1 |

A match counts once however many sources priced it. The scored ODIs span 20 ESPN series (bilateral tours and two
tri-series) plus one ODI with no ESPN series; `by_series()` lists them.

## Scores

Two-way, decided matches only; forecast minus market, 95% bootstrap interval over matches. Positive means the
forecast lost.

| Set | Matches | Forecast | Market | Log loss gap | Brier gap |
|---|---|---|---|---|---|
| ODIs, Elo (results only), market 3 h out | 63 | 0.730 | 0.691 | +0.039 [-0.043, +0.120] | +0.017 [-0.020, +0.053] |
| ODIs, published projection, market 3 h out | 6 | 0.467 | 0.453 | +0.014 [-0.047, +0.070] | +0.003 [-0.017, +0.022] |
| Tests, published projection, closing market | 1 | 0.032 | 0.094 | -0.062 | -0.007 |

The ODI Elo was tuned on ODIs before July 2025 and since then only updated on results, so every 2026 forecast is
out of sample. The six ledger ODIs are also in the Elo row.

## What is blocked, and what would unblock it

| Missing | Why it cannot be made here | What would unblock it |
|---|---|---|
| Kalshi and Polymarket prices for BBL, SA20, ILT20, PSL, T20Is, CPL, MLC | Not in the repository, and no collector covers them (`models/intl/market/collect.py` is Tests and ODIs, `models/ipl/market/collect.py` is the IPL series `KXIPLGAME`). The public endpoints (`api.elections.kalshi.com`, `gamma-api.polymarket.com`, `clob.polymarket.com`, `data-api.polymarket.com`) are not on this environment's allowed hosts. | Allow those hosts (or run on the owner's machine), then extend the IPL collector to the leagues' Kalshi series and Polymarket events. Polymarket's history coarsens after about two months, so the January–February leagues (BBL, SA20, ILT20) may already be hourly or worse. |
| Results for every T20 match, and for the IPL 2026 matches already priced | The price files carry no result, Cricsheet's files live under the ignored `data/raw/`, and `cricsheet.org` is not on the allowed hosts. | Allow `cricsheet.org` (`all_male_json.zip`). |
| A T20 benchmark forecast (results-only Elo per league) | Needs the Cricsheet results above. The Elo code (`models/intl/backtest/elo.py`) uses only NumPy and pandas, so no new package. | Cricsheet, then the ODI benchmark's recipe per league, declared before scoring. |
| The T20 model's own forecasts (IPL and other leagues) | `models/ipl/fit.py` imports `numba`, which no dependency file lists; `scipy` is listed in `pyproject.toml` but not installed here and was not installed. The model is fitted on all the leagues (`docs/models/ipl/data/leagues.json`) but its walk-forward forecasts only the IPL; nothing forecasts the other leagues match by match. | Add `numba` to a dependency file, install `scipy`, rebuild the IPL walk-forward, then add a per-league walk-forward. |
| Test model forecasts for the 33 priced 2026 Tests | The walk-forward cache is in the ignored `data/processed/`; rebuilding needs Cricsheet and `scipy` (`models/intl/fit.py`). | Same as above, or commit the per-match held-out forecasts when the walk-forward is next run. |
| Pinnacle and Betfair for the T20 leagues | Needs the OddsPapi key, not in place. Out of scope for this pass. | The key. |

## How to extend it

`models/intl/market/testbed.py` reads every price file listed in `WANTED` and every per-match forecast it knows
(`_elo_odis`, `_ledger`). A new league is one entry in `WANTED` pointing at its price file; a new forecaster is one
function returning rows of `competition, forecaster, market_state, match_id, date, p, market, y`, added to `pairs()`.
