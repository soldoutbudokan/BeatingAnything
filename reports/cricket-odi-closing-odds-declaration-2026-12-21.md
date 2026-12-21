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
