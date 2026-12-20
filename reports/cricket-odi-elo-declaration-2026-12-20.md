# Cricket ODIs: an Elo benchmark against the market. Declaration

December 20, 2026. Written before any ODI forecast was scored against a price.

Nothing scores the ODI prices captured today: the ODI model has no walk-forward. Elo needs only results, so it
can be scored now, and it is the benchmark the ODI model will have to beat, as it is for Tests.

## Forecast

* Results-only Elo, the code the Test benchmark uses (`models/intl/backtest/elo.py`: `matches`, `run`,
  `twoway_ll`), on every men's ODI in Cricsheet with a result. A tie counts half; a no result is left out.
* Sides start at 1500, or at 1250 where that file says so.
* K, home bonus and yearly regression are chosen by log loss on decided ODIs from 1 January 2008 to 1 July 2025,
  two months before the first priced ODI (2 September 2025). Grid: K 8, 12, 16, 20, 24, 28, 32; home bonus 20, 40,
  60, 80, 100; regression 0, 0.05, 0.1.
* Live ratings: a result counts for later matches once its match is over.

## Market

`data/markets/odi/prices.csv.gz`: per match and state, the median over sources of the margin-free price of
Cricsheet's first side, where a tie or no result pays half.

Added before any Elo score was computed, from the prices alone: a quote with a bid-ask spread above 0.10 is not a
price (one thin Kalshi market stood at 0.05 bid, 0.95 offered), and a market is keyed by its settlement time when
its match was postponed. Both are in `models/intl/market/odi.py`.

## Score

Decided ODIs with a price at the state. Log loss of Elo, the market and a coin; Elo minus market with a 95%
paired bootstrap interval (10,000 resamples).

* Headline state: three hours before the start. Elo knows neither the toss nor the XIs, and neither does that
  price.
* Also reported: 24 hours and 10 minutes before the start, and the even blend of Elo and market in log-odds
  against the market alone (whether Elo holds anything the price lacks).
* No pass rule and no tuning on the scored matches. A difference is called a gap only if its interval excludes
  zero.

## Already seen

The market's own log loss on these matches (0.678 on 75, with favourites priced 65.5% winning 54.7%), and six
ODIs of the forward ledger (published projection 0.467, market 0.459). No Elo number for ODIs.
