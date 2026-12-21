# Declaration: Test innings totals, simulator against Kalshi and against results

Written 21 December 2026, before any of the numbers below were computed.

## What had been seen when this was written

* **Kalshi lists no Test innings-total market.** The series `KXTESTINNINGTOTAL` exists (created by 16 September
  2026, traded volume 0.00). Its event list is empty under every status filter (none, settled, closed, open,
  unopened), and so are `/markets` and `/historical/markets` for the series. The same queries on `KXTESTMATCH`
  return rows, so the queries work. An earlier agent on this stream saw the same thing on its probe before it
  was cut off; it left no code, no declaration and no results.
* The shape of Kalshi's cricket team-total markets, from one settled IPL event (`KXIPLTEAMTOTAL-26MAY311000RCBGT`):
  six binary contracts, three thresholds per side, `strike_type` "greater", `floor_strike` at x.5.
* From earlier reports, on first-innings totals of the walk-forward simulator: bias +3.4 runs, 90.6% of totals
  inside the 5-95% range, SD ratio 0.95 (`cricket-test-books-2026-12-20.md`, `cricket-test-uncertainty-2026-12-11.md`).
  So the width against results was already known to be about right. No threshold score had been computed.

## Test M: simulator against the market (cannot run today)

Declared now so that it can be run unchanged when markets exist.

* **Markets.** Every finalized `KXTESTINNINGTOTAL` contract on a men's Test between two Test nations that
  (a) parses to a side, an innings and a threshold, (b) settled at 0 or 1 (a contract settled at "fair market
  price" after an abandonment is left out) and (c) matches a Test with a simulator forecast.
* **Market chance.** The mid of the closing yes bid and ask of the last one-minute candle that ended at or before
  three hours ahead of the start. The start is the earlier of Kalshi's and ESPN's (`models/intl/market/starts.py`).
  Three hours is before the toss, so the market does not know who bats first either. A quote with a spread above
  0.10, or no two-sided quote in the 24 hours before that time, is not a price and the contract is left out. A
  "less than" contract is turned into its "greater than" complement.
* **Simulator chance.** P(total > threshold) from the pre-toss simulation of that side's first innings: the five
  stored quantiles (5, 25, 50, 75, 95%) joined by straight lines on the normal-score scale, with the outer
  segments carried on into the tails. The pre-toss simulation draws the toss, so each side's first-innings total
  is already a mixture over batting first and batting second. If a contract is on "the first innings of the
  match" (whoever bats), the simulator's chance is the even mixture of the two sides' chances and the row is
  flagged as approximate. Contracts on second innings are listed and not scored: the simulator stores no
  second-innings distribution.
  Forecasts: the walk-forward `sim_lofo16.parquet` of the Test's fold; for a Test after the last fold, the last
  `schedule.json` published before the start (`t1_q`).
* **Scores.** Brier and log loss per contract (chances clipped to [0.01, 0.99]), averaged over contracts.
  Simulator minus market with a 95% paired bootstrap interval, resampling Tests (all contracts of a Test stay
  together), 4,000 resamples.
* **Width.** For each side with two or more priced thresholds, a normal is fitted to the market's ladder (least
  squares of normal score on threshold) and to the simulator's chances at the same thresholds. Reported: the
  median over sides of log(simulator SD / market SD) with a bootstrap interval. Above zero: simulator wider.
* **Rule.** Fewer than 20 Tests with a scored contract: report the count and the record, call nothing. With 20 or
  more: the simulator is "worse" or "better" than the market only if the interval on the difference excludes
  zero; "wider" or "narrower" only if the interval on the log SD ratio excludes zero.

## Test O: simulator thresholds against results (runs today)

A market-free version of the same question, on thresholds a Kalshi ladder would plausibly use.

* **Data.** Each side's first-innings total in every held-out Test of the sixteen-fold walk-forward
  (`adopted:lofo16`, 297 Tests, two innings each where the side batted). Whatever was scored counts, declared or
  all out, as a contract would settle on recorded runs.
* **Thresholds.** 149.5, 199.5, 249.5, 299.5, 349.5, 399.5, 449.5, 499.5. Fixed here; none is chosen on results.
* **Simulator chance.** As in Test M.
* **Baseline.** For each fold, the share of first-innings totals above the threshold among all Tests in the ten
  years before the fold's cut-off (both sides, no home or team split). It uses nothing from the scored window.
* **Scores.** Brier and log loss pooled over thresholds and per threshold. Simulator minus baseline with a 95%
  paired bootstrap interval, resampling Tests, 4,000 resamples, seed 20261221.
* **Width.** The probability-integral transform of each total under the simulator's distribution, turned into a
  normal score z. SD(z) with a bootstrap interval: above 1 means the simulated totals are too narrow, below 1 too
  wide. Also the share of totals above the simulator's own chance, per threshold (calibration table).
* **Rule.** The simulator "beats" the baseline only if the interval on the pooled Brier difference excludes zero.
  It is "too narrow" or "too wide" only if the interval on SD(z) excludes 1. Otherwise: the interval includes it.
* No parameter is fitted. Nothing is tuned after seeing the result.

## Also delivered whatever the count

A resumable collector for the series, a normalised table (empty today), a parser tested on the IPL team-total
contract above and on synthetic Test contracts, and unit tests.

## Amendments after review (21 December 2026)

Made after Test O had been run and reviewed, and before any Test innings-total market exists. The text above is
left as first written. No pass rule is loosened.

1. **Test M, simulator chance (changed).** As first declared, Test M would have used the walk-forward
   `sim_lofo16` row whenever one existed. That simulation is built from the XI that played, the batting order
   used and the overs each bowler bowled in that match. The market, three hours before the start, knows none of
   these. The rule is now: use the projection published in `schedule.json` (`t1_q`), from the last sheet built
   **at or before the price time** (three hours before the start) with no toss recorded. Only where no such sheet
   exists is the walk-forward row used, and those contracts are counted apart (`by_source`). The verdict is read
   on all scored contracts; the Brier difference on published-only contracts is shown beside it, and a
   walk-forward reading of every contract is reported as secondary and labelled as knowing the XI. This makes the
   test harder for the simulator, not easier.
2. **Test O is held-out, not strictly walk-forward (wording corrected).** The models are fitted before each
   fold's cut-off. But the shock sizes that set the simulated width in `adopted:lofo16` are fitted on the held-out
   residuals of the other fifteen folds, later ones included. So "No parameter is fitted" and "uses nothing from
   the scored window" are true of this stream's own code and of the base rate, and not of the simulator's width:
   about fifteen sixteenths of the scored Tests helped set the width being tested. The width result is a
   leave-one-fold-out check. The simulations also use the XIs that played; the base rate has neither advantage.
   No strictly sized sixteen-fold simulation exists in the cache; the width figure should be repeated on one if
   it is run.
3. **What had been seen (corrected).** The list above cites bias +3.4, which belongs to the earlier eight-fold
   rebuild. For the same 594 innings scored here, `cricket-test-books-2026-12-20.md` had already published bias
   +0.9 runs and 90.6% and 55.2% of totals inside the 90% and 50% ranges. Those two coverage figures in the
   report are therefore reproductions, not new results, and the 55.2% was known before this declaration.
4. **Width from the stored mean and SD (added, not declared).** The report now also gives the SD of
   (actual - mean) / sd. It was added at review, after the declared figure was seen, and carries no verdict.
