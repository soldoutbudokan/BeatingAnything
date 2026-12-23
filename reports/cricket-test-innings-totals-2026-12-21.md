# Test innings totals: Kalshi against the simulator

> **Correction, 22 December 2026.** The Test forecasts scored below were simulated with the overs each bowler really bowled, which no
> forecast knows. With bowling plans from earlier Tests the simulator's two-way log loss on the 258 decided Tests of 2019 to 2026 is
> 0.6073, not 0.5985, and the half-and-half blend's 0.5869, not 0.5824; the blend is still better than the simulator alone, and neither
> is better than Elo (0.5809 with ratings frozen at each cut-off). The text below is as first written. See
> [cricket-fresh-eyes-2026-12-22.md](cricket-fresh-eyes-2026-12-22.md).

21 December 2026. Declared first in
[cricket-test-innings-totals-declaration-2026-12-21.md](cricket-test-innings-totals-declaration-2026-12-21.md).
Revised the same day after review; the changes are listed under "Changes after review" and in the declaration's
amendments. No declared figure changed.

## Summary

* **Kalshi lists no Test innings-total market. The count is zero**: zero events, zero contracts, zero settled. The
  series `KXTESTINNINGTOTAL` is defined ("Test Cricket Innings Total Runs", settled from ESPNcricinfo and the ICC)
  but nothing has ever been listed under it and its traded volume is 0.00. The comparison with the market cannot
  be run.
* **Delivered anyway:** a resumable collector, a parser for what a contract settles on, the normalised table (header
  only today), the scoring declared for the day markets appear, and unit tests.
* **The market-free version ran** (declared as Test O). On 594 first innings in 297 held-out Tests the simulator's
  threshold chances beat a ten-year base rate: Brier 0.159 against 0.179, difference -0.020 [-0.027, -0.013]. The
  comparison is not even: the simulator has the XIs that played and the base rate does not.
* **Width against results: borderline too wide.** By the declared measure the first-innings totals are a little
  too wide: the SD of the totals' normal scores is 0.93 [0.88, 0.98], where 1 would be exact. The plain
  standardised SD from the stored mean and SD (not declared, added at review) is 0.95 [0.89, 1.00] and its
  interval includes 1. The 90% range holds 90.6% [88.0, 93.1], which includes 90. Only the central half is off:
  55.2% [51.0, 59.3] against 50.
* **This is a leave-one-fold-out check, not a walk-forward one.** The shock sizes that set the simulated width
  were fitted on the held-out residuals of the other fifteen folds, later ones included. So most of the scored
  Tests helped set the width being tested, and a width near right is what that fitting aims for.
* All of this is against results, not against a market.

## What Kalshi holds

Checked on 21 December 2026 at `api.elections.kalshi.com/trade-api/v2`:

| Query on `KXTESTINNINGTOTAL` | Result |
|---|---|
| `/series/KXTESTINNINGTOTAL?include_volume=true` | exists; last updated 16 September 2026; volume 0.00 |
| `/events` with no status, settled, closed, open, unopened | 0 events each |
| `/markets` (all, settled) | 0 markets |
| `/historical/markets` (the tier for contracts settled before 30 October 2026) | 0 markets |

The same queries on `KXTESTMATCH` return rows, so the empty answers are real. An earlier agent on this stream saw
the same before it was cut off. It left probe files only: no code, no declaration, no results.

## What had been seen before the declaration (corrected)

The declaration's list is incomplete and one figure in it is wrong. It cites bias +3.4 runs, which belongs to the
earlier eight-fold rebuild. For the same 594 innings scored here, `cricket-test-books-2026-12-20.md` had already
published bias +0.9 runs and 90.6% and 55.2% of totals inside the 90% and 50% ranges. So the two coverage rows in
the Width table below are reproductions of published numbers, and the 55.2% that carries the "too wide in the
middle" reading was known before the declaration. New here: the threshold scores, the calibration table and the SD
of normal scores.

## What a contract would settle on

No Test contract exists to read, and the contract-terms PDF sits on a host outside this environment's network
allowlist (`assets.kalshi.com`; not tried). So this is what the parser reads from each contract, not a statement
of Kalshi's terms. It is modelled on Kalshi's cricket team-total contracts, which do exist (`KXIPLTEAMTOTAL`,
`KXT20TEAMTOTAL`): binary, `strike_type` "greater", `floor_strike` at x.5, sub-title "<team> over 229.5 runs
scored", rules "If the total runs scored by <team> is above 229.5 in the ... match ... resolves to Yes". An IPL
event carries six contracts: three thresholds for each side.

| Field | Read from | If it cannot be read |
|---|---|---|
| Side | the team named before the threshold in the sub-title, else "scored by <team>" in the rules | scope "match": the innings of the match, whoever bats |
| Innings | "first / 1st / second ... innings" in title, sub-title or rules | flagged "innings not stated", not scored |
| Threshold, direction | `floor_strike` (greater) or `cap_strike` (less); "at least N" becomes over N - 0.5 | not scored |
| Outcome | `result` yes or no with a settlement of 0 or 1 | a settlement between (abandonment, "fair market price") is void |

Only first-innings contracts can be scored: the simulator stores no second-innings distribution.

**Who bats first.** The price is read three hours before the start, before the toss. The pre-toss simulation draws
the toss, so its first-innings total for a side is already a mixture over batting first and second: the same
quantity a "side X first innings" contract prices at that hour. A contract on "the first innings of the match"
would get the even mixture of the two sides' chances and is flagged approximate, because the stored summaries do
not hold the totals split by who batted first.

**Which forecast (amended after review).** The walk-forward simulations are built from the XI that played, the
batting order used and the overs each bowler bowled. The market knows none of that three hours before the start.
So the market test now uses the published projection (`t1_q` in `schedule.json`) from the last sheet built at or
before the price time with no toss recorded. The walk-forward row is used only where no such sheet exists, and
those contracts are counted apart. A walk-forward reading of every contract is reported as secondary and labelled.
The series was created in September 2026, so any real contract should fall where published sheets exist.

## The collector and the table

`python -m models.intl.market.innings_totals collect | build | score`

* Raw responses go verbatim, with fetch time and URL, to `data/raw/markets/innings_totals/<series>/` (ignored by
  git): the event list, one file per event and one per contract (one-minute candles from 30 hours before the
  start to an hour after).
* It reuses the back-off in `collect.get` (429 and server errors, up to ten tries). If a request is still refused,
  the run stops and keeps what it saved. The next run asks only for files it does not hold. Unsettled events and
  contracts whose match has not begun are fetched again.
* A request the server rejects outright (any other 4xx) no longer ends the run. A 404 on a contract's candles is
  tried once on the other tier (live or historical). If that fails too, the contract is skipped, the rejection is
  listed in the summary and in `errors.json.gz` beside the raw files, and the run goes on.
* `build` writes `data/markets/test/innings_totals.csv`, one row per contract: sides, team, scope, innings,
  threshold, direction, match id, start (the earlier of Kalshi's and ESPN's), outcome, volume, and the chance of
  "over" three hours before the start and at the start. Today it holds the header and no rows.
* **Checked on a live series.** `collect --series=KXIPLTEAMTOTAL --limit=2` captured two settled IPL events
  (12 contracts, 15 files) through three 429s. The parser read side, threshold and outcome for all 12.
* **A warning from those 12.** Three hours before the start only 1 of the 12 had a quote with a spread of 0.10 or
  less (spreads ran from 0.03 to 0.39; those markets open about six hours before the start). At the start, 2 of 12.
  Two events prove nothing, but if Test innings markets are as thin, the declared price rule will drop most
  contracts.

## Test M: simulator against the market

Not run: 0 contracts. `score` returns "no markets". The pass rule stands as declared: fewer than 20 Tests with a
scored contract is a record, not a test. The choice of forecast was amended (above): published projection first.

## Test O: simulator thresholds against results

Run once, as declared, with `reports/cricket-test-innings-totals-2026-12-21.py`. Sixteen folds, `adopted:lofo16`,
297 Tests, 594 first innings. Intervals are 95% paired bootstrap over Tests (4,000 resamples). The script was run
again after review with one added measure; every declared figure came out the same.

Read these as held-out, not strictly walk-forward. The models are fitted before each fold's cut-off. The shock
sizes that set the simulated width are leave-one-fold-out: fitted on the other fifteen folds' held-out residuals,
later folds included. The simulations also use the XIs that played.

| Pooled over eight thresholds | Simulator | Ten-year base rate | Difference |
|---|---|---|---|
| Brier | 0.1586 | 0.1786 | -0.0200 [-0.0270, -0.0127] |
| Log loss | 0.4826 | 0.5359 | -0.0533 [-0.0712, -0.0346] |

The simulator is better than the base rate, with the two advantages just named (real XIs, leave-one-fold-out
sizes) that the base rate lacks. It holds in both halves: 2019-22 (143 Tests) -0.026 [-0.036, -0.015];
2023-26 (154 Tests) -0.015 [-0.025, -0.005].

| Over | Happened | Simulator said | Simulator minus actual | Brier, simulator minus base rate |
|---|---|---|---|---|
| 149.5 | 89.9% | 88.3% | -1.6 [-3.9, +0.7] | -0.005 [-0.011, +0.000] |
| 199.5 | 77.3% | 75.8% | -1.4 [-4.8, +2.0] | -0.021 [-0.032, -0.010] |
| 249.5 | 64.5% | 62.0% | -2.4 [-6.3, +1.3] | -0.033 [-0.046, -0.020] |
| 299.5 | 48.0% | 49.0% | +1.0 [-2.9, +4.9] | -0.039 [-0.052, -0.027] |
| 349.5 | 37.0% | 37.5% | +0.5 [-3.4, +4.2] | -0.031 [-0.043, -0.018] |
| 399.5 | 27.1% | 27.9% | +0.8 [-2.8, +4.4] | -0.019 [-0.031, -0.008] |
| 449.5 | 17.7% | 19.9% | +2.2 [-1.0, +5.2] | -0.009 [-0.018, -0.001] |
| 499.5 | 10.6% | 13.2% | +2.6 [-0.1, +5.0] | -0.002 [-0.009, +0.004] |

At every threshold the interval on "simulator minus actual" includes zero. The signs form a pattern all the same:
low thresholds are passed a little more often than the simulator says, high ones a little less. That is what a
distribution that is slightly too wide would look like, but no single threshold shows it.

**Width.**

| Measure | Value | Exact would be |
|---|---|---|
| SD of normal scores, all 594 | 0.93 [0.88, 0.98] | 1 |
| 2019-22 | 0.91 [0.83, 0.97] | 1 |
| 2023-26 | 0.96 [0.87, 1.04] | 1 |
| Totals inside the 5-95% range (reproduced; already published) | 90.6% [88.0, 93.1] | 90% |
| Totals inside the 25-75% range (reproduced; already published) | 55.2% [51.0, 59.3] | 50% |
| Below the 5% point / above the 95% point | 3.5% / 5.9% | 5% / 5% |
| *Not declared, added at review:* SD of (actual - mean) / sd, all 594 | 0.95 [0.89, 1.00] | 1 |
| 2019-22 | 0.92 [0.84, 0.99] | 1 |
| 2023-26 | 0.97 [0.89, 1.06] | 1 |

By the declared rule the simulated first-innings totals are too wide: the interval on the SD of normal scores
excludes 1. The size is small, about 7%. **The verdict is borderline.** It holds on the declared measure and on
the central-half coverage. It does not hold on the plain standardised SD from the simulator's own stored mean and
SD (0.947 [0.887, 1.000]; the interval includes 1) or on the 90% range (includes 90). The declared measure rests
on five stored quantiles joined on the normal scale with the tails carried on from the outer segments, so it is an
approximation, and the verdict depends on it. On either measure the early folds carry it; on 2023-26 alone both
intervals include 1. The mean is right: mean normal score +0.00 [-0.08, +0.09]; bias +0.9 runs [-10.8, +12.1].

Limits. This is not a walk-forward test of the width. The shock sizes were fitted on the held-out residuals of the
other fifteen folds, later ones included, so about fifteen sixteenths of the scored Tests helped set the width
tested here. That breaks "fit on earlier folds only" as far as the width claim goes. A strict mode exists
(`models/intl/uncertainty/sizing.py`, `edit_strict`) but no strictly sized sixteen-fold simulation is in the
cache. The width figure should be repeated on one if it is run.

## What this says about the question asked

Whether the simulator's totals are too wide or too narrow **against the market** cannot be answered: there is no
market. Against results they are slightly too wide on the declared measure and about right on two others, in a
leave-one-fold-out check. Nothing firm follows about how a market's width would compare.

## Files

| File | What |
|---|---|
| `models/intl/market/innings_totals.py` | collector, parser, table, simulator threshold chance, scoring |
| `tests/test_intl_innings_totals.py` | 25 tests: parsing, price rule, threshold chance, forecast choice, scores, a collector that resumes and skips rejected requests |
| `data/markets/test/innings_totals.csv` | normalised table (header only) |
| `reports/cricket-test-innings-totals-2026-12-21.py`, `.json` | Test O and its numbers |
| `reports/cricket-test-innings-totals-declaration-2026-12-21.md` | the declaration, with amendments after review |
| `data/raw/markets/innings_totals/` | raw captures (ignored): the empty Test event list; two IPL team-total events |

## Unfinished or uncertain

* Kalshi's real contract wording for this series is unknown. The parser flags anything it cannot read instead of
  guessing; check the first real contract by hand.
* Nothing runs the collector on a schedule. Adding `python -m models.intl.market.innings_totals collect` to the
  capture job would pick the series up when it opens (five requests while it is empty).
* The published `t1_q` path (`published()`) has unit tests on synthetic sheets; no real Test needed it today. It
  is now the primary forecast for the market test. Whether a published sheet's line-up was announced or guessed
  is carried in its `xi` field and not yet used.
* The width has not been tested with strictly walk-forward shock sizes.
* No heavy compute was used; nothing was cut.

## Changes after review

1. The market test now prefers the published pre-start projection to the walk-forward row, which knows the XI,
   order and bowling shares. Declaration amended and marked as amended. No number changed (no market exists).
2. Test O is labelled leave-one-fold-out, not walk-forward, in the Summary, the test section and the declaration.
3. The width verdict is called borderline; the mean-and-SD version (0.947 [0.887, 1.000]) is shown beside the
   declared one (0.934 [0.876, 0.984]). The declared verdict "too wide" stands under the declared rule.
4. The list of what had been seen is corrected: bias +0.9 and coverage 90.6% and 55.2% were already published.
5. The collector records and skips a request the server rejects outright instead of stopping with a traceback.
