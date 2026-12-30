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
