# Test cricket: market price coverage (stream 2)

Written 11 December 2026. Code: `models/intl/market/` (`collect.py`, `prices.py`, `coverage.py`). Tests:
`tests/test_intl_market.py`. Normalised table: `data/markets/test/prices.csv.gz`.

## Summary

* 34 of the 153 Tests in the backtest window (January 2023 to November 2026) have a usable pre-match price from at
  least one source. All 34 are from December 2025 on. Nothing free covers 2023 to November 2025.
* Kalshi is the best free source: 35 matched Tests with a closing price, 26 of them three-way (with the draw).
* Pinnacle and Betfair Exchange (through OddsPapi) give 19 and 23 Tests, two sides only. OddsPapi does not carry
  the draw for either book, so they give the two-way price and nothing else.
* Polymarket lists 43 matched Tests from January 2025, but its price history endpoint has been retired. The new
  host is blocked here, so no Polymarket history is held.
* Where sources overlap, closing two-way prices agree to 1 to 2 points on average.
* South Africa v England (17 December): Betfair has South Africa at 0.601 two-way. The median of 103 books'
  three-way prices is South Africa 0.501, England 0.344, draw 0.158. Kalshi, Polymarket and Pinnacle had not
  listed it at 21:00 UTC on 11 December.

## What each source has

Checked against live responses on 11 December 2026.

| Source | Men's Test markets listed | Matched to cricsheet or the ESPN schedule | Usable closing price | Usable 24 h price | First and last |
|---|---|---|---|---|---|
| Kalshi | 39 | 35 | 35 (26 three-way, 9 draw-settles-half) | 30 | 9 Dec 2025 to 9 Dec 2026 |
| Polymarket | 51 | 43 | 0 (no history) | 0 | Jan 2025 to Dec 2026 (3 more in 2022) |
| Pinnacle (OddsPapi) | 23 with history | 19 | 19 (two-way) | 5 | May to Nov 2026 |
| Betfair Exchange (OddsPapi) | 27 with history | 23 | 23 (two-way) | 21 | May to Nov 2026 |

Priced Tests by year (closing state):

| Source | 2025 | 2026 |
|---|---|---|
| Kalshi | 4 | 31 |
| Pinnacle | 0 | 19 |
| Betfair | 0 | 23 |
| Any source | 4 | 31 |

In the backtest window at the close: 34 matches with any price, 32 with a two-way price, 25 with a draw price.
At 24 hours before: 30, 28 and 21.

### Kalshi

* Two series. `KXCRICKETTESTMATCH` (13 events, December 2025 to May 2026; 7 are men's Tests between Test nations,
  the rest are Germany v Austria and France v Luxembourg). `KXTESTMATCH` (97 events, May to December 2026; 32 men's
  Tests, the rest first-class, A-team and warm-up matches).
* Structure changed three times. December 2025 to January 2026: three contracts (two sides and "Tie"). May to
  3 July 2026: two contracts, and a draw settles both at $0.50. From 25 July 2026: three contracts (two sides and
  "Draw/Tie").
* The unfiltered event list leaves out some settled events; listing by status finds them.
* Markets open one to eleven days before the start (median 2.3 days). The capture keeps one-minute candles from 25 hours before the
  start (up to five days for the first 13 events) to an hour after.
* Liquid. At the close the median bid-ask spread is 1.7 cents and the three mids sum to 1.005. A median 48,000
  contracts trade in the captured window before the start, and 1.9 million over the market's life.
* `KXTESTINNINGTOTAL` exists but has no events. `KXWTESTMATCH` is women's.

### Polymarket

* Found by the cricket tag and by search. 51 men's Test events: 3 from 2022 (old markets, no start time), 2
  two-outcome markets in 2025 (India v Australia, January; the WTC final, June) that settle 50-50 on a draw, and
  46 three-market events (side A, side B, Draw) from June 2025 on, one of them a duplicate with no volume.
* Event volume is up to $614,000 (median about $130,000).
* `clob.polymarket.com/prices-history` now answers 410, "CLOB price history has been retired", pointing to
  `data-api.polymarket.com`. That host is blocked by this container's network settings. The event records (sides,
  start, volume, result) are saved; prices are not.
* Current order books still work (`/book`), so the forward snapshot captures Polymarket from now on.

### OddsPapi (Pinnacle, Betfair Exchange)

* Cricket has 1,842 tournaments, about 100 of them Test series slugs reused across years.
* Fixtures by sport are served ten days at a time. 17 windows cover every 2026 Test start. They hold 31 Test
  fixtures: 28 finished, 3 upcoming.
* OddsPapi lists no fixture for the West Indies home series (v Sri Lanka, v Pakistan) or Sri Lanka v India. The
  Ashes fifth Test (January) is listed but has no history.
* History is market 271 only: the two sides. The draw is not there for either book (outcomes 273 and 274 return
  404). The two 1/odds sum to a median 0.93 at Pinnacle and 0.88 at Betfair, and lower where a draw is likely
  (0.66 to 0.71 for Sri Lanka v Pakistan, where Kalshi priced the draw at 0.33). So this is the three-way book
  with the draw missing, not a draw-no-bet market.
* Pinnacle quotes appear a median 11 hours before the start and change rarely (6 to 17 records per match). Its
  maximum stake is usually 125. Betfair ticks constantly from about five days out; the median size at the best
  back price at the close is 134.
* The free plan serves history only for finished fixtures (403 otherwise). Current prices for an upcoming fixture
  come from `/odds`, which counts against the quota. That response has 160 books and, at 103 of them, a three-way
  market (273) with the draw.

## Normalised table

`data/markets/test/prices.csv.gz`, one row per match, source and state. Read it with
`models.intl.market.prices.load_prices(state="close")`, which returns one row per `match_id` and source.

* `state`: `close` is the last price at or before the scheduled start; `h24` is 24 hours before.
* Margin removal is proportional: each implied probability over their sum. `p_team1`, `p_team2`, `p_draw` are
  filled for three-way books. `p_team1_two_way` is p_team1 / (p_team1 + p_team2); for Pinnacle and Betfair it is
  the same split of 1/odds. `p_team1_half` is P(team1) + P(draw)/2, which is what the draw-settles-half markets
  price. `raw_*` are the prices before margin removal.
* Probabilities are oriented to cricsheet `team1` (or the ESPN schedule's first side for upcoming matches).
* Staleness limit, on the age of the last recorded change: Kalshi 24 h, Pinnacle 48 h, Betfair 12 h, Polymarket
  12 h. Kalshi and Pinnacle record only changes, and withdrawals are recorded, so a standing quote can be old.
  `age_min` is kept. A Betfair book whose two 1/odds sum outside 0.45 to 1.06 is not a price.
* Matching: same pair of sides, start within 1.5 days of the cricsheet date (plus 12 hours, since cricsheet dates
  are local). Start times agree across sources: Kalshi and Betfair differ by 30 minutes on one match, otherwise not
  at all.
* Unmatched (`data/markets/test/unmatched.csv`): the four Afghanistan Tests of 2026 (cricsheet has none) on every
  source, and the three 2022 Polymarket markets with no start time.

Agreement at the close, mean absolute gap in the two-way price:

| Pair | Matches | Mean gap | Largest |
|---|---|---|---|
| Betfair, Kalshi | 16 | 0.013 | 0.030 |
| Betfair, Pinnacle | 19 | 0.022 | 0.055 |
| Kalshi, Pinnacle | 13 | 0.022 | 0.068 |

Costs for a bet simulation, from `models/ipl/market/score.py`: `KALSHI_FEE` (0.07 × p × (1 − p) per contract) on
Kalshi, buying at mid plus half the spread; `BETFAIR_COMMISSION` (5% of net winnings) on Betfair; none beyond the
quoted odds at Pinnacle; `POLY_HALF_SPREAD` for Polymarket if its history is unlocked. A bet on a side at Pinnacle
or Betfair loses on a draw, so it must be priced with the model's P(win), not its two-way probability.

## Current prices (forward snapshot, 11 December, 20:27 to 21:00 UTC)

| Match | Source | Team 1 | Team 2 | Draw | Team 1 two-way |
|---|---|---|---|---|---|
| South Africa v England, 17 Dec | Betfair (back 1.95 / 2.94, size 12 / 2) | | | | 0.601 |
| South Africa v England, 17 Dec | Median of 103 books, three-way | 0.501 | 0.344 | 0.158 | 0.593 |
| Australia v New Zealand, 9 Dec (in play) | Kalshi | 0.085 | 0.196 | 0.719 | 0.304 |
| Australia v New Zealand, 9 Dec (in play) | Polymarket | 0.084 | 0.198 | 0.718 | 0.298 |

Kalshi, Polymarket and the Pinnacle guest API had not listed South Africa v England or the second
Australia v New Zealand Test. They list Tests two to five days before the start.

## Storage and quota

* Raw captures: `data/raw/markets/test/<source>/` (gitignored), 6.2 MB, every response gzipped with its fetch time
  and URL. Tracked copy: `data/markets/test/raw_captures.tar`, 6.3 MB. `python -m models.intl.market.collect
  restore` unpacks it.
* OddsPapi: 22 counted requests in this work (tournaments 1, fixture windows 17, current odds 2, one refused
  for a too-long date range, one rate-limited). 93 uncounted `/historical-odds` requests. All are logged without
  the key in `data/raw/markets/test/oddspapi/requests.jsonl`.
* Kalshi rate-limited this IP hard (429 on most requests for long spells), so the Kalshi capture took 45 minutes.

## Forward capture

`python -m models.intl.market.collect snapshot` saves open Kalshi and Polymarket Test markets with order books
and the Pinnacle guest cricket board. Add OddsPapi fixture ids (or `all`) to buy current odds, one counted request
each. `python -m models.intl.market.prices current` writes `data/markets/test/current.csv`. Run once today.

Proposed schedule, not added:

* Every 6 hours: `collect snapshot --only=kalshi,polymarket,pinnacle` then `prices current`. No quota.
* Once a day, for Tests starting within 48 hours: `collect snapshot <fixture ids> --only=oddspapi`. About two
  counted requests per Test, under 10 a month.
* Weekly: `collect kalshi`, `collect oddspapi` (finished fixtures, uncounted), `prices`, `collect archive`. A new
  series needs its fixture list once: `oddspapi_tournament_fixtures(tid)`, one counted request.

## What a paid archive or an unlocked host would add

* `data-api.polymarket.com` (blocked here): Polymarket minute prices for about 43 Tests from January 2025. That
  adds 12 Tests in the window that no free source prices (India v Australia January 2025, the 2025 WTC final,
  the five India v England Tests of 2025, South Africa v India, the first two Ashes Tests and the first New Zealand
  v West Indies Test). Counted from the event list; what the endpoint returns was not tested.
* The Odds API (blocked here): history from 2020, three-way Test markets at several books. Several hundred Tests,
  most of the backtest window. Inferred from its documentation, not verified.
* Betfair historical data (blocked here): Match Odds with the draw for every Test since about 2016, the deepest
  market. Inferred, not verified.
* An OddsPapi paid plan: history for upcoming fixtures, so the draw-carrying books (market 273) could be followed.
  Whether its history holds market 273 for Tests was not verified.

## What is verified and what is not

Verified against live responses: every count, structure, rule text, endpoint status and price in this report.
Not verified: that Kalshi's 25-hour capture window misses nothing needed (earlier history exists for most events);
scheduled starts beyond the sources' own times; what the blocked hosts would return. The close is read at the
scheduled first ball, so it comes after the toss (30 minutes earlier) and usually after the XIs are named.
