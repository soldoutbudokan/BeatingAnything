# The ODI model against 250 closing prices

December 28, 2026. Declared in [cricket-odi-closing-odds-declaration-2026-12-21.md](cricket-odi-closing-odds-declaration-2026-12-21.md); amended on
December 28, before this run. Prices: [Bet Better's closing odds](../data/markets/betbetter/SOURCE.md) (CC BY 4.0), downloaded by the owner.

> **Scored again, December 29.** The forecasts called "earlier matches only" (C1a) were not quite that on December 28: a man who had yet to bat for his side still
> took the place the match gave him. His place now comes from his record in all cricket, the data have been read again, and both models are simulated 4,000 times a match.
> The first numbers for C1a were +0.0034 [−0.0276, +0.0339] and a weight of 0.44 [−0.10, 1.01]. The rebuilt model (N1, N3) met the prices once, after its test on results.

## Result

* **Neither model has been shown to beat the closing price.** The rebuilt model, with everything taken from earlier matches and the toss known, loses 0.6395 against the
  price's 0.6537: −0.0142 [−0.0397, +0.0108] on 250 ODIs. The published one loses 0.6501: −0.0036 [−0.0333, +0.0262]. Both intervals include zero.
* **The weight comes close, and misses the mark set for it.** Beside the price the rebuilt model gets 0.87 [0.22, 1.58]. That is above zero. The rule also asks for more than a coin
  gets, 0.23, and the interval starts at 0.216. So this does not say that the model knows something the price does not.
* **These prices have been used before.** An older version of the model met them on December 23 and 28. Only new matches can settle it.
* **Priced ODIs went from 82 to 266.** The file agrees with Kalshi and Polymarket ten minutes before the start (66 matches: median gap 0.011,
  correlation 0.989) and is nearer to them than to the price of the day before (0.021), so it passed the check that came first.

## Numbers

Log loss minus the price's, paired by match; below zero is better than the price. The weight is the model's share of the log odds when the two are mixed
to lose least; zero says the model adds nothing.

| Forecast | 250 with a closing price | Weight | 266 pooled with Kalshi and Polymarket | Weight |
|---|---|---|---|---|
| **N1, N3: the rebuilt model, earlier matches only, toss known** | −0.0142 [−0.0397, +0.0108] | 0.87 [0.22, 1.58] | −0.0114 [−0.0359, +0.0129] | 0.80 [0.15, 1.46] |
| C1a: the published model, the same way | −0.0036 [−0.0333, +0.0262] | 0.57 [−0.01, 1.19] | −0.0030 [−0.0307, +0.0256] | 0.56 [−0.02, 1.15] |
| C1: model with the match's own batting order and overs | −0.0087 [−0.0385, +0.0216] | 0.64 [0.13, 1.19] | −0.0071 [−0.0354, +0.0220] | 0.62 [0.13, 1.16] |
| C5: the same with projected overs, own batting order | −0.0123 [−0.0414, +0.0168] | 0.71 [0.21, 1.24] | −0.0114 [−0.0390, +0.0168] | 0.70 [0.20, 1.23] |
| C5: held-out shocks, own order and overs | −0.0102 [−0.0390, +0.0181] | | −0.0084 [−0.0351, +0.0191] | |
| C2: model before the toss, own order and overs | −0.0062 [−0.0348, +0.0229] | | −0.0045 [−0.0320, +0.0236] | |
| C2: half model, half Elo | −0.0100 [−0.0344, +0.0147] | | −0.0073 [−0.0307, +0.0167] | |
| C2: Elo | +0.0128 [−0.0200, +0.0460] | 0.31 [−0.15, 0.79] | +0.0154 [−0.0164, +0.0485] | 0.27 [−0.17, 0.74] |
| C2: a coin | +0.0394 [−0.0042, +0.0817] | 0.23 [−0.13, 0.54] | +0.0437 [+0.0021, +0.0852] | 0.20 [−0.14, 0.50] |

In money, on the 250, as context: one unit on every side that a forecast makes worth 5% or more.

| Forecast | At the price without a margin | With 4% added to both sides |
|---|---|---|
| Rebuilt model | 203 bets, +26% [+8%, +45%] | 158 bets, +24% [+3%, +46%] |
| Published model (C1a) | 207 bets, +19% [+1%, +38%] | 173 bets, +22% [+2%, +42%] |

These look better than the log loss does, and deserve less trust. The prices are averages that nobody could bet at, and the money rides on a few long prices.

## What it means

The models and the price are about equally good and often disagree. Two such forecasts usually do better mixed than alone, and the weights point that way, but 250 matches are too few
to show it by the rule set beforehand.

An order of batting taken from the match itself says how the match went: who came in, and who was held back. The rows for C1, C2 and C5 have it and flatter the model.

## Limits

* The test was not blind. Another session of the owner's had run it once and sent its numbers, which this run repeats to the last digit; C1a was new.
* The prices are averages with the bookmakers' margins taken out. Nobody could bet at them.
* The file has tours, not tournaments: 110 matches of World Cup League 2, the 2023 World Cup and its qualifiers, the Champions Trophy and the Asia Cup are
  not in it. Of the 526 held-out ODIs since 2023, 260 still have no price.

## Next

New matches. The weekly capture of exchange prices adds them for nothing; about 400 priced matches would give an even chance of an interval clear of zero.

Files: `models/intl/market/betbetter.py` (run with `--add "published model, earlier matches only=odi_base:same" --add "rebuilt model=odi_sized:base"`), `data/backtest/odi/betbetter.json`,
`data/markets/odi/betbetter.csv`.
