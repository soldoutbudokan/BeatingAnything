# Cricket Tests: more bookmakers, a longer backtest, an Elo blend. Declaration

December 20, 2026. Written before any forecast was scored against the new prices and before the earlier folds
were fitted. The scoring rules of [cricket-test-market-scoring-2026-12-11.md](cricket-test-market-scoring-2026-12-11.md)
stand; this lists what is added.

## 1. More bookmakers for the 2026 Tests

OddsPapi keeps every price change of a finished fixture for more bookmakers than the two captured so far
(Pinnacle, Betfair Exchange). `python -m models.intl.market.collect oddspapi-books` saves the history of 21 of them
for each finished Test fixture, three bookmakers a request, uncounted.

How a price is read:

| Market | What it is | Read as |
|---|---|---|
| 273 (1X2) | Three-way result with the draw | Three legs priced 1 / odds; margin removed proportionally. Accepted when the three sum to between 1.00 and 1.20 |
| 271 at a draw-no-bet book | Stake returned on a draw | P(side 1 given a result) = proportional split of the two 1 / odds. Accepted when they sum to between 1.00 and 1.12 |
| 271 elsewhere | Three-way book with the draw not carried, as at Pinnacle | Same split. Accepted when the two sum to between 0.45 and 1.06 |

A bookmaker's market 271 is called draw no bet when its two 1 / odds sum to more than 1 on every fixture, whatever
the draw's price elsewhere. The split is the same number either way; the label only decides how a simulated bet
settles.

* One row per bookmaker, match and state: the three-way market when it has a price, else market 271.
* A leg older than 12 hours at the state time is missing. OddsPapi polls some bookmakers a few times a day, so an
  old record cannot be told from a standing quote.
* A closing price counts as having seen the toss only if its last change is within 30 minutes of the scheduled
  start, the rule Polymarket already has.
* Bookmakers that copy one odds feed count once in the consensus: the feed's median goes into the median across
  feeds. Two bookmakers share a feed when their margin-free two-way prices differ by a median of 0.0015 or less at
  fixed times before the start. The groups are fixed from the prices alone, before scoring.

Headline, unchanged: the published build (`adopted:lofo`) against the closing consensus, two-way log loss on
decided Tests, 95% paired bootstrap interval. The consensus now takes every feed. The same comparison on the four
original sources (Kalshi, Polymarket, Pinnacle, Betfair) is reported beside it.

Bets at a bookmaker cost 1 / odds. A draw-no-bet bet bought at c pays 1 on its side and c on a draw. Stake limits
and account restrictions are not modelled, so returns at soft books are an upper bound on what could be staked.

## 2. Eight earlier folds

The walk-forward has 153 held-out Tests from 2023 on. Eight more half-year folds, cut-offs January 2019 to July
2022, are fitted with the same code and settings (`BACKTEST_FOLDS=ext`). The published tables stay on the
original eight.

* Elo for the sixteen-fold comparison is tuned on results before 2019, so no fold's window is inside its tuning.
* Shock sizes for the sixteen folds are leave-one-fold-out over all sixteen (simulation name `lofo16`).
* The half-life, penalties and simulator were chosen on 2023-26 data. The earlier folds are fresh for match
  outcomes but not for those choices.

Reported: two-way and three-way log loss of model, Elo and coin on the earlier folds, the later folds and all
sixteen; the calibration curve; draws said against draws that happened.

## 3. Test: blend the simulator with Elo

The largest ranked gap in [cricket-where-it-loses-2026-12-19.md](cricket-where-it-loses-2026-12-19.md) is the
model against Elo (+0.019 a match on 136 decided Tests, interval through zero).

Blend, with no fitted weight: two-way log-odds = half the simulator's plus half Elo's, Elo frozen at the fold's
cut-off so both use the same information. The draw chance stays the simulator's; the two sides share the rest in
the blended proportion.

* **Pass rule.** Two-way log loss of the blend minus the model's on every decided held-out Test of the sixteen
  folds: the 95% paired bootstrap interval lies below zero.
* **Also reported, no decision rests on them:** the same difference on the earlier and the later eight folds;
  the blend against Elo; three-way log loss; a weight fitted on earlier folds only (logistic regression on the two
  log-odds, no intercept, from the third fold on); the blend with Elo updated to each match day; the blend against
  the closing consensus on priced Tests.
* If the blend passes it goes into the published Test forecast as an optional step whose default reproduces
  today's numbers. If not, nothing changes.

## 4. What was already seen

* The rebuilt eight-fold forecasts were not scored before this was written. The published aggregate numbers
  (model 0.626, Elo 0.607, 34 priced decided Tests at +0.036) were known.
* Raw sums of 1 / odds per bookmaker and price differences between bookmakers were looked at to set the ranges and
  feed groups above. No bookmaker price was compared with a forecast or a result.
