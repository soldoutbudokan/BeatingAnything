# ODI forecasts against a second set of closing odds: declaration

December 21, 2026, 23:38 UTC. Written before any row of the file was seen.

## The source

Edward Glush (Bet Better), "Closing odds vs results across 14 sports leagues, 2021-2026", Mendeley Data 1 (2026),
[doi 10.17632/5mygfmbjsj.1](https://data.mendeley.com/datasets/5mygfmbjsj/1), CC BY 4.0. Its cricket table covers ODIs,
T20Is and The Hundred from 2023 to 2026: one row a match, with the home side's closing chance after each bookmaker's
margin is removed, three or more bookmakers averaged, beside the result and the scores. The closing prices come from
The Odds API.

What I know of it is the description and the column names on that page. The site answers a program's request for the
file with a browser check, so a person has to download it. The number of ODIs in it is unknown: the whole cricket table
is 42 KB, which would be a few hundred rows for all three competitions.

## Why

The ODI walk-forward has 526 held-out forecasts and prices for 82 of them, all from September 2025 on. On 82 the
interval for model minus market is 0.05 either side. This file would price ODIs from 2023 on, the World Cup included.

## Matches and prices

* A row belongs to a held-out ODI when the two sides are the same, the UTC day is within one of Cricsheet's, both
  totals agree to within two runs, and so does the winner. That also keeps out T20Is of the same tour. The rows turned
  away are counted and listed.
* The price is the file's closing chance, turned to side A. It ignores ties; half a tie is worth half a point at most.
* By the publisher's account it is the last price before the start. The toss is half an hour before that, so the
  model's forecast with the toss known goes beside it.
* **Check first.** On ODIs that Kalshi or Polymarket also priced ten minutes before the start, the median gap has to
  be at most 0.05 and the correlation at least 0.9 (if there are ten such matches). If not, the file is not used and
  the tests below do not count.

## Tests

Differences in log loss, paired by match, 95% intervals from 10,000 resamples of matches, seed 0. A difference is
better or worse only if its interval excludes zero.

| # | Quantity | Matches |
|---|---|---|
| C1 (primary) | model, toss known, minus closing price | held-out ODIs with a row in the file |
| C2 | Elo, the even blend of model and Elo, the model before the toss, and a coin, each minus closing price | the same |
| C3 | the weight on the model that loses least when its log odds are mixed with the price's: above zero, the model knows something the price does not | the same |
| C4 | C1 to C3 pooled: the file's price where there is one, else the median of Kalshi and Polymarket ten minutes before | all ODIs with either |
| C5 | the held-out shocks and the projected bowling plans, minus closing price | the same as C1, context |

Nothing is tuned on these matches and no setting changes on the result. If C1 or C3 favours the model, the next step
is a declared test on new matches, not a bet.

## What it can show

The model's difference from a price varies by about 0.19 a match. With 150 matches the interval would be 0.03 either
side, with 200 pooled 0.026. A gap of 0.02 would still not show.

## Already seen

* Every ODI forecast against results, and against Kalshi and Polymarket on 82 ODIs
  (`reports/cricket-odi-walkforward-2026-12-21.md`).

Code: `models/intl/market/betbetter.py`, tested on made-up rows only.

## Amendment, December 22, 00:14 UTC

Still before any row of the file was seen. A second reader went over the importer with made-up rows.

* **Check first, one more condition.** Kalshi's and Polymarket's prices from the day before, passed off as the file's,
  cleared the first two (median gap 0.016, correlation 0.985). The model with the toss known would then be set against a
  price that knew neither the toss nor the sides. So the file's price also has to be closer to the ten-minute price than to
  the one a day before, on ODIs that have both. If any condition fails, the command stops before it scores or writes
  anything.
* **What the check cannot see.** Prices in hand start in September 2025. A price taken during play in an earlier match would
  pass unseen and flatter the market.
* **Rows without both totals are turned away.** The code let them in on sides, day and winner. A made-up T20I on the day
  after an ODI, with no scores, took the ODI's place.
* **Names.** The file's side names that match no forecast are printed with their row counts, so another spelling cannot drop
  matches unseen.
* **C3 can show little.** With 150 matches the interval on the weight is about 0.77 either side, so only a weight near 0.8
  would clear zero. A price that is 15% to 30% too sure gives even a coin a weight above zero 10% to 14% of the time. The
  weights of the coin and of the forecast with projected bowling plans will stand beside the model's; a weight that the coin
  gets too says nothing about the model.

## Amendment, December 28, 15:13 UTC

The owner downloaded the file. It has the size and the SHA-256 that the publisher lists, and is now in `data/markets/betbetter/`.

* **The test is no longer blind.** On December 23 another of the owner's sessions ran it once on a scratch copy of this branch and sent me the
  numbers with the rows: 250 ODIs keyed; agreement with prices in hand good (median gap 0.011, correlation 0.989); model with the toss known minus
  closing price −0.0087 [−0.0385, +0.0216]; with projected bowling plans −0.0123 [−0.0414, +0.0168]; weight on the model beside the price 0.64
  [0.13, 1.19]; Elo's 0.31 [−0.15, 0.79]; pooled, 266 matches, −0.0071 [−0.0354, +0.0220] and 0.62 [0.13, 1.16]. The rules of the test
  date from before anyone saw the file. This amendment changes how rows are keyed, which turns none away, and adds rows to read.
* **Keying.** The score columns are blank in all 424 rows, so the check on the totals would turn every row away. The file has columns I did not know
  of: format, gender and who won the toss. Only rows marked as men's ODIs are read (250). One belongs to a held-out ODI when the two sides, the day
  (or, among rows left over, a day either side of it), the winner of the toss and the winner of the match agree. Totals count where a row has them.
  I checked this on names, days and tosses before I read a price: each of the 250 rows has exactly one men's ODI, on the same day, with the same
  winner of the toss.
* **A fault in the forecasts.** The walk-forward took the batting orders from the match itself, in the version with projected bowling plans too. An
  order says something of how the match went. C1 stays as declared, but the row to believe is a new one:

| # | Quantity | Matches |
|---|---|---|
| C1a | the same model with orders, bowling plans and new men's roles all from earlier matches, toss known, minus closing price; and its weight beside the price as in C3 | as C1; also pooled as in C4 |

  Its simulations (`odi_base:same`) were made on December 23 for another comparison. Nobody has set them against these prices.
* **In money, as context.** One unit on every side that a forecast makes worth 5% or more at the closing price: once at the price without
  a margin, once with 4% added to both sides.
* **The rebuilt model.** The ODI model being rebuilt (`reports/cricket-fresh-eyes-declaration-2026-12-22.md`, part D) gets the same tests, once, after
  its sixteen-fold run and whatever that run says: N1, its forecast with the toss known minus the closing price; N3, its weight beside the price; both
  also pooled. Nothing in it was chosen on these matches: its settings come from 2015 to 2018, its sizes from deliveries before 2019. I will call
  it better than the closing price only if N1's interval lies below zero, and say that it knows something the price does not only if N3's
  interval lies above zero and above the coin's weight. It is a second look at the same 250 prices, so an interval that only just clears zero is a
  reason for a test on new matches, not for a bet.
