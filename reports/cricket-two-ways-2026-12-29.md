# What the line-ups are worth: the same matches forecast two ways

December 29, 2026. The owner asked for the models to be tested (1) with line-ups we guess and (2) with the line-ups known.

## Declared before the run

* **Matches.** The held-out matches of 2019 to 2026 on which the three rebuilt models have been scored: 299 Tests, 901 ODIs, 534 decided IPL matches. This is another look at them. It measures; it
  adopts nothing.
* **Guessed.** What the live build would name on the day before, from team sheets alone: the last eleven of a side that played within 30 days (Tests) or 10 (ODIs), else its usual eleven, in Tests with
  the spinners the part of the world asks for; in the IPL the men the side picked most lately. No news of injuries, rests or squads was kept, so none is used. The live page reads announced squads and should guess a little
  better than this. The rules for guessing were chosen on matches up to 2018.
* **Known.** The eleven that started. In the IPL the Impact Player stays a guess, since nobody outside knows him at the toss.
* **The rest is shared:** ratings frozen before the match, batting orders and bowling plans from earlier matches, the same random numbers. The toss is unknown in both. The forecasts with the toss known as well are shown beside them.
* **Main number.** Log loss of the winner, known minus guessed, paired by match with a 95% bootstrap interval, for each format. Below zero: knowing the line-ups helps. A tied ODI counts half; drawn Tests are left out, and
  the three-way loss has them.
* **Against prices.** Both ways against the closing price and the price about a day before, wherever one is in hand: Tests and ODIs as in the earlier reports, IPL from the prices captured here (Kalshi, Polymarket, Pinnacle, Betfair).
  The closing price has seen the line-ups and the toss, so its fair opponent is the forecast that has too; the fair opponent of the day-before price is the guessed one.

Run: `python -m models.intl.backtest.two_ways sim test|odi|ipl`, then `score`. Numbers: `data/backtest/two_ways/`.

## Result

* **Knowing the eleven has not been shown to help in any format.** The known elevens change a price by 4 points on average in Tests, 3.5 in ODIs and 2.7 in the IPL, but the winners are forecast no better.
* **In Tests the numbers lean the wrong way:** 0.600 with the elevens known, 0.591 with them guessed. The interval holds zero, and on 2015 to 2018 they lean as far the other way (below), so it reads as chance.
* **In ODIs the guess is about as good as the truth,** 0.621 against 0.620, and both do about as well as the closing price.
* **Against prices nothing is settled:** every interval holds zero, and there are 36 Tests and 70 IPL matches with a price.

| | Matches | Men right, a side | Guessed | Known | Known minus guessed | Known, and the toss |
|---|---|---|---|---|---|---|
| Tests, the model alone | 260 | 8.7 of 11 | 0.5906 | 0.6003 | +0.0098 [-0.0067, +0.0265] | 0.6054 |
| Tests as published (half Elo) | 260 | | 0.5824 | 0.5882 | +0.0058 [-0.0024, +0.0142] | 0.5890 |
| ODIs, the model alone | 896 | 8.9 of 11 | 0.6206 | 0.6200 | -0.0006 [-0.0072, +0.0059] | 0.6162 |
| ODIs between full members | 509 | 8.7 of 11 | 0.6149 | 0.6135 | -0.0013 [-0.0108, +0.0082] | 0.6075 |
| IPL | 533 | 9.8 of 12 | 0.6982 | 0.6971 | -0.0011 [-0.0074, +0.0051] | 0.6950 |

Log loss, lower is better; a coin scores 0.6931. Five ODIs and one IPL match had a side without an earlier team sheet and could not be guessed.

**Tests of 2015 to 2018,** asked again by a rule [declared first](cricket-sized-declaration-2026-12-28.md): 0.5406 with the elevens known, 0.5502 guessed, -0.0096 [-0.0281, +0.0083] on 156 decided. The step from the guessed price to the known one gets a
weight of 1.23 ± 0.69, against -0.17 ± 0.47 on 2019 to 2026. The model is right to move by about as much as it does, as far as 2015 to 2018 can tell, and nothing was changed.

**Against prices,** the forecast minus the price, below zero is better than the price:

| | Matches | Price | Guessed | Known | Known, and the toss |
|---|---|---|---|---|---|
| Tests as published, closing | 36 | 0.6904 | +0.004 [-0.059, +0.075] | +0.018 [-0.038, +0.075] | +0.011 [-0.043, +0.066] |
| Tests as published, a day before | 32 | 0.6876 | +0.004 [-0.068, +0.090] | +0.016 [-0.047, +0.083] | +0.011 [-0.051, +0.076] |
| ODIs as published, closing | 266 | 0.6495 | -0.004 [-0.026, +0.018] | -0.005 [-0.028, +0.017] | -0.013 [-0.037, +0.012] |
| ODIs as published, a day before | 78 | 0.6734 | -0.011 [-0.056, +0.033] | -0.016 [-0.061, +0.027] | -0.030 [-0.080, +0.018] |
| IPL, last price | 70 | 0.6949 | +0.016 [-0.016, +0.049] | +0.019 [-0.009, +0.047] | +0.000 [-0.032, +0.033] |
| IPL, four hours before | 78 | 0.6992 | +0.004 [-0.024, +0.032] | +0.008 [-0.016, +0.034] | -0.004 [-0.039, +0.032] |

**How much of the step to believe.** Of the change that the known elevens make to the log-odds, the results give a weight of 0.58 ± 0.33 in ODIs, 0.32 ± 0.61 in the IPL and -0.17 ± 0.47 in Tests. It would be 1 if the model valued the changes in
a side rightly and 0 if they told it nothing.

The closing prices of ODIs have been used before ([report](cricket-odi-closing-odds-2026-12-28.md)), and all of these matches have been scored before. The page of the model reads announced squads, which this test could not.
