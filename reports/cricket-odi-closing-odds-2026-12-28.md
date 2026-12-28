# The ODI model against 250 closing prices

December 28, 2026. Declared in [cricket-odi-closing-odds-declaration-2026-12-21.md](cricket-odi-closing-odds-declaration-2026-12-21.md); amended on
December 28, before this run. Prices: [Bet Better's closing odds](../data/markets/betbetter/SOURCE.md) (CC BY 4.0), downloaded by the owner.

> **Correction, December 28.** The forecasts called "earlier matches only" (C1a) were not quite that. A man who had yet to bat for his side still took the
> place the match gave him: at least one man in a third of the sides since 2015. From today his place comes from his record in all cricket. C1a will be scored
> again under that rule, and the numbers below replaced.

## Result

* **The published ODI model is about as good as the closing price, and has not beaten it.** With batting orders, bowling plans and new men's roles all
  taken from earlier matches, its log loss is 0.657 against the price's 0.654: +0.003 [−0.028, +0.034] on 250 ODIs.
* **The one sign of an edge does not hold up.** The forecasts first declared for this test get a weight of 0.64 [0.13, 1.19] beside the price. They took
  the batting order from the match itself, which nobody had before the start. Without that the weight is 0.44 [−0.10, 1.01], and the interval includes
  zero.
* **Priced ODIs went from 82 to 266.** The file agrees with Kalshi and Polymarket ten minutes before the start (66 matches: median gap 0.011,
  correlation 0.989) and is nearer to them than to the price of the day before (0.021), so it passed the check that came first.

## Numbers

Log loss minus the price's, paired by match; below zero is better than the price. The weight is the model's share of the log odds when the two are mixed
to lose least; zero says the model adds nothing.

| Forecast | 250 with a closing price | Weight | 266 pooled with Kalshi and Polymarket | Weight |
|---|---|---|---|---|
| C1a: model, earlier matches only, toss known | +0.0034 [−0.0276, +0.0339] | 0.44 [−0.10, 1.01] | +0.0027 [−0.0264, +0.0326] | 0.45 [−0.06, 1.00] |
| C1: model with the match's own batting order and overs | −0.0087 [−0.0385, +0.0216] | 0.64 [0.13, 1.19] | −0.0071 [−0.0354, +0.0220] | 0.62 [0.13, 1.16] |
| C5: the same with projected overs, own batting order | −0.0123 [−0.0414, +0.0168] | 0.71 [0.21, 1.24] | −0.0114 [−0.0390, +0.0168] | 0.70 [0.20, 1.23] |
| C5: held-out shocks, own order and overs | −0.0102 [−0.0390, +0.0181] | | −0.0084 [−0.0351, +0.0191] | |
| C2: model before the toss, own order and overs | −0.0062 [−0.0348, +0.0229] | | −0.0045 [−0.0320, +0.0236] | |
| C2: half model, half Elo | −0.0100 [−0.0344, +0.0147] | | −0.0073 [−0.0307, +0.0167] | |
| C2: Elo | +0.0128 [−0.0200, +0.0460] | 0.31 [−0.15, 0.79] | +0.0154 [−0.0164, +0.0485] | 0.27 [−0.17, 0.74] |
| C2: a coin | +0.0394 [−0.0042, +0.0817] | 0.23 [−0.13, 0.54] | +0.0437 [+0.0021, +0.0852] | 0.20 [−0.14, 0.50] |

In money, on the 250: one unit on every side that C1a makes worth 5% or more returned 14% [−4%, +34%] on 198 bets at the price without a margin, and 15%
[−5%, +35%] on 170 bets with 4% added to both sides. Neither interval excludes a loss.

## What it means

The model and the price are about equally good and often disagree: in four matches of five the model makes one side worth 5% or more. Two such forecasts
usually do better mixed than alone, and the weight of 0.44 points that way, but 250 matches are too few to show it. At this weight it takes about 400
matches for an even chance of an interval clear of zero, and about 800 for four chances in five.

The batting order alone is worth about 0.016 of log loss a match on these 250 (0.641 with the match's own, 0.657 with the usual one). An order says how the
match went: who came in, and who was held back.

## Limits

* The test was not blind. Another session of the owner's had run it once and sent its numbers, which this run repeats to the last digit; C1a was new.
* The prices are averages with the bookmakers' margins taken out. Nobody could bet at them.
* The file has tours, not tournaments: 110 matches of World Cup League 2, the 2023 World Cup and its qualifiers, the Champions Trophy and the Asia Cup are
  not in it. Of the 526 held-out ODIs since 2023, 260 still have no price.

## Next

The rebuilt ODI model gets the same test once, by the rules in the amendment. The cheapest way to more prices is The Odds API's history, which starts in
July 2020 and is said to be this file's own source; see [cricket-odds-sources-2026-12-20.md](cricket-odds-sources-2026-12-20.md).

Files: `models/intl/market/betbetter.py` (run with `--add "model, earlier matches only=odi_base:same"`), `data/backtest/odi/betbetter.json`,
`data/markets/odi/betbetter.csv`.
