# The IPL model against Polymarket's prices, 2025

December 30, 2026.

## Declared before the run

* **Forecasts.** The design on the site (`data/backtest/two_ways/ipl.csv`), fitted for 2025 on deliveries bowled before the season.
* **Prices.** [Polymarket's traded prices](cricket-odds-sources-2026-12-20.md#30-december-a-second-search) of IPL 2025. Decided matches only.
* **Main number.** Log loss of the winner, model minus price, ten minutes before the start: the forecast with the elevens and the toss
  known, against prices that traded after the toss. Paired by match, 95% bootstrap interval. Wholly below zero: the model beats the
  price. Wholly above: it is behind. Otherwise they cannot be told apart.
* **Second.** The same three hours before the start, with the forecast that guesses the elevens.
* **Context, no rule:** each against a coin; the weight the model gets beside the price; calibration slopes; the design the live one replaced.
* **What it can show.** About 65 matches. In earlier IPL tests the gap varied by about 0.2 a match, so the interval will be some 0.05
  either side. Only a very large difference would show.
* **It changes nothing in the model,** whatever it says.

**How independent 2025 is: not very.**

* The forecasts use nothing from 2025 or later: ratings stop before the season, and the sizes and the drawing-in come from 2018 and before.
* The season's winners have been scored many times, on the first build, the repaired process and the rebuilt design. The live design was put
  in on December 29 after its numbers on 2019 to 2026 had been seen, 2025 among them.
* The market is not new either. An earlier process met OddsPortal's closing odds for these matches, and these prices sit about
  0.01 from that file. The live design met a few coarse Polymarket prices of 2025 in the [two-ways report](cricket-two-ways-2026-12-29.md).
* What is new is the live design against a near-complete season of closing prices. That describes; it does not confirm.
* Known when this was written: the prices agree with the closing file and the markets paid the right winners. No loss had been
  computed on these prices.

Run: `python -m models.ipl.market.poly_2025`, once.

## Result

Run once, after the text above was committed (`c3aa407`).

**The model has not been shown to be behind the price, but everything leans that way.** With the toss known it loses 0.7292 against the
price's 0.6994: +0.030 [-0.009, +0.072] on 63 matches. A coin loses 0.6931, less than both, though neither gap is clear of zero.

| Log loss, lower is better | Matches | Price | Model | Model minus price | Model minus a coin | Weight beside the price |
|---|---|---|---|---|---|---|
| **Ten minutes before, toss known** | 63 | 0.6994 | 0.7292 | **+0.030 [-0.009, +0.072]** | +0.036 [-0.008, +0.082] | -0.63 [-2.26, 0.89] |
| Three hours before, elevens guessed | 59 | 0.6838 | 0.7104 | +0.027 [-0.008, +0.061] | +0.017 [-0.022, +0.057] | -0.97 [-3.06, 0.95] |

* **The model was too sure of itself.** The best multiple of its log-odds with the toss known is -0.59 [-2.27, +0.75]. That interval leaves
  out 1, so in 2025 its favourites did worse than it said. The price's is 0.22 [-1.49, +2.01].
  Three hours before, the model's is -0.21 [-2.06, +1.44], which says nothing.
* **The price did not beat a coin either:** +0.006 [-0.031, +0.043] with the toss known, -0.009 [-0.047, +0.031] three hours before.
* The design the live one replaced loses 0.7167 on the same 63 matches, +0.017 [-0.032, +0.069] against the price.
* 2025 is one season of eight. On all of 2019 to 2026 the live design loses 0.695 with the toss known, level with a coin.

**What follows.** Nothing changes in the model, as declared. This agrees with what the earlier tests said: the IPL model has not been
shown to pick winners better than a coin, and nothing here supports betting its match prices. Numbers: `data/backtest/ipl/poly_2025.json`.

## Corrections after a fresh review, the same day

A reviewer who had not seen the work got every number again with other code. The declared text above is left as it was; four things in it need
correcting. None changes the result.

* **"The forecasts use nothing from 2025 or later" is too strong.** Ratings do stop before the season, and the sizes and the drawing-in come from
  2018 and before. But line-ups, batting orders and usual overs come from each side's earlier matches of 2025, as they would on the day. And two
  settings had seen later data: the four-year half-life was chosen on deliveries after June 2025, and the bowling types of unlisted bowlers
  come from a classifier trained on deliveries to 2026.
* **Two of the 63 prices are mostly from before the toss** (matches 1473439 and 1473455). Each has a trade after it, but the $25 behind
  the price reach further back. Without them: +0.027 [-0.014, +0.070] on 61. The price table now has `oldest_min`, which shows this.
* **The market had been met more often than said.** Earlier builds of the model were scored on some of Polymarket's 2025 prices, and found level.
* **Which matches are missing.** Cricsheet has 71 decided matches in 2025. Two shortened ones have no forecast, four have no price ten minutes
  before the start and two only a price from before the toss, which leaves 63.
