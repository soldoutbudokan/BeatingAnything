# Cricket Tests: the top end of the forecasts

> **Correction, 22 December 2026.** The Test forecasts scored below were simulated with the overs each bowler really bowled, which no
> forecast knows. With bowling plans from earlier Tests the simulator's two-way log loss on the 258 decided Tests of 2019 to 2026 is
> 0.6073, not 0.5985, and the half-and-half blend's 0.5869, not 0.5824; the blend is still better than the simulator alone, and neither
> is better than Elo (0.5809 with ratings frozen at each cut-off). The text below is as first written. See
> [cricket-fresh-eyes-2026-12-22.md](cricket-fresh-eyes-2026-12-22.md).

December 21, 2026. The test was declared first, in
[cricket-test-top-end-declaration-2026-12-21.md](cricket-test-top-end-declaration-2026-12-21.md). Numbers come from
[cricket-test-top-end-2026-12-21.py](cricket-test-top-end-2026-12-21.py), which writes
[cricket-test-top-end-2026-12-21.json](cricket-test-top-end-2026-12-21.json). The candidate code is
`models/intl/uncertainty/topend.py`. No model changed and nothing was switched on.

The question, from section 6 of [cricket-test-books-2026-12-20.md](cricket-test-books-2026-12-20.md): on the sixteen
walk-forward folds (297 Tests, 258 decided, January 2019 to December 2026), favourites given 90% or more won about
80%. Why, and does a fix hold out of sample?

## Summary

* **No candidate passes.** A cap, a shrink of the log-odds above 80%, and larger simulator shocks were each fitted
  on earlier folds only. For each, the interval of the two-way difference against the blend includes zero. Nothing
  was implemented in the published build.
* **The gap is real in the count and weak in the evidence.** The simulator's 29 top favourites lost 6 Tests where it
  expected 1.6. Those 29 Tests come from 18 series, and losses came in pairs. With whole series as the unit the gap
  is 1.7 standard errors for the simulator, 1.4 for the blend, 1.5 for frozen Elo. The "more than 2.5 standard
  errors" in the earlier report treats Tests in one series as independent.
* **It is mostly Bangladesh away from home.** Four of the simulator's six lost top favourites, and four of the
  blend's five, lost at home to Bangladesh. Without Bangladesh as the underdog the blend's top favourites won 9 of
  10 (92.6% said).
* **The evidence does not point to the simulator's shocks.** First-innings totals at the top end are as spread as
  the simulator says. Doubling or quadrupling the match and side shock variances over-covers the first-innings
  ranges and adds draws that did not happen. The scores with larger shocks differ from the published ones by
  amounts whose intervals all include zero.
* **Elo shows the same thing, and so did the market once.** Elo's top bin won 27 of 27 in 2002-18 and 20 of 24 in
  2019-26. Its home bonus was fitted before 2019, when home sides won more often than they do now; almost every
  top favourite is a home side. The one priced upset (Australia v Bangladesh, August 2026) had a closing price of
  95.7%.

## What had been seen before the candidates were scored

These folds have been looked at a great deal. Every earlier stream scored its changes on the later eight, the blend
was chosen on all sixteen, and this question was picked because the top bin looked wrong on these same Tests. The
declaration lists what had been read. The diagnosis below was run before the declaration was written, so the
candidates were chosen knowing which favourites lost.

This work was done in two sittings. The first wrote the declaration (16:04), then the script, and ran candidates 1
and 2 (results file written 16:05). It was cut off before candidate 3 was simulated and before any report was
written. The second sitting found those results beside the declaration, re-ran the script and got the same file
byte for byte, then ran candidate 3. So the cap and shrink numbers had been seen before this report was written;
the declaration and the rule were not changed after they were seen. One diagnostic was added in the second sitting
(the closing prices of the top-end Tests, as a table in the script); it had been looked at in the first sitting
and is listed in the declaration.

That order is as stated, not proven. The first results file was overwritten by the re-run, and
`models/intl/uncertainty/topend.py` (16:01) is three minutes older than the declaration (16:04). The scratch
diagnosis scripts from before the declaration compute no cap or shrink score. For a null result the order matters
little.

A third sitting followed a review. It added a five-day gap to the parameter fit (see "The candidates"), intervals
for the fixed-k table and the Elo home-bonus table, and a tracked file of candidate 3's per-Test chances. The gap
moved one shrink parameter in one fold and the shrink row by 0.0002. No verdict changed and the pass rule was not
touched.

## Diagnosis

Exploratory. These are descriptions, not tests.

### Which Tests

Decided Tests where the two-way favourite had 90% or more.

| Forecaster | Tests | Said | Won | Lost / expected to lose | z, Tests independent | Series | z, whole series |
|---|---|---|---|---|---|---|---|
| Simulator | 29 | 94.6% | 79.3% | 6 / 1.6 | -3.6 | 18 | -1.7 |
| Blend | 26 | 93.9% | 80.8% | 5 / 1.6 | -2.8 | 16 | -1.4 |
| Elo frozen at cut-off | 22 | 93.2% | 77.3% | 5 / 1.5 | -3.0 | 13 | -1.5 |
| Elo updated to match day | 24 | 93.1% | 83.3% | 4 / 1.7 | -1.9 | 15 | -1.3 |

The favourites that lost:

| Test | Favourite | Lost to | Simulator | Blend | Frozen Elo |
|---|---|---|---|---|---|
| 21 February 2019 | South Africa (home) | Sri Lanka | 90.9% | under 90% | under 90% |
| 1 January 2022 | New Zealand (home) | Bangladesh | 97.9% | 96.8% | 95.1% |
| 25 January 2024 | Australia (home) | West Indies | 92.6% | 92.6% | 92.7% |
| 21 August 2024 | Pakistan (home) | Bangladesh | 90.6% | 90.3% | 90.1% |
| 30 August 2024 | Pakistan (home) | Bangladesh | 90.8% | 90.5% | 90.1% |
| 13 August 2026 | Australia (home) | Bangladesh | 97.6% | 96.7% | 95.5% |

Every one was a home favourite. That says little by itself: 27 of the simulator's 29 top favourites were at home
(25 of 26 for the blend).

The next bin down is close to right for the blend (80-90%: 57 Tests, 83.9% said, 82.5% won) and for live Elo
(84.9% said, 85.7% won). The simulator is short there too (53 Tests, 85.0% said, 79.2% won, z -1.2).

### Which sides

Underdogs facing a favourite of 80% or more, blend: upsets against the number expected.

| Underdog | Tests | Upsets | Expected |
|---|---|---|---|
| Bangladesh | 24 | 5 | 2.1 |
| West Indies | 20 | 3 | 2.7 |
| Sri Lanka | 13 | 3 | 2.0 |
| Zimbabwe | 9 | 1 | 1.2 |
| New Zealand | 4 | 3 | 0.7 |
| Ireland, Pakistan, South Africa, England | 13 | 0 | 2.1 |

Away sides over all decided Tests with a home side: Bangladesh won 6 of 25 where the simulator expected 2.8 and
frozen Elo 3.3 (z +2.2 against the simulator). No other side is more than 1.3 standard errors from the simulator's
count in either direction. With Bangladesh taken out as the underdog, the top bin reads 13 Tests, 93.1% said, 84.6%
won for the simulator, and 10 Tests, 92.6% said, 90.0% won for the blend.

So one side accounts for most of the gap. Both the ball model and Elo rate Bangladesh away from home too low, or
Bangladesh had four good Tests. Eight years of data cannot tell these apart.

### The simulator's shocks

If the shocks were too small, totals at the top end would be more spread than the simulator says. They are not.

| First innings, simulator favourite 90% or more (29 Tests) | Underdog | Favourite |
|---|---|---|
| Runs, actual | 231 | 417 |
| Runs, expected | 225 | 441 |
| Standard deviation of (actual - expected) / simulated sd | 1.06 | 0.98 |

The gap between the two first innings was 186 runs against 216 expected. Its residual has a standard deviation of
173 runs; the simulator's own spread implies 181 if the two innings were independent. The 30-run shortfall in the
gap is under one standard error (173 / sqrt(29) = 32). At 80% or more (82 Tests) the gap was 166 against 164
expected.

So the weak side's first innings is not underrated on average, and the spread is right. Candidate 3 tests the
shocks on match results directly.

### Elo's home bonus

Elo's settings (K 32, 120 home points) were tuned on Tests before 2019.

| Elo, updated to match day | 80-90% said / won (n) | 90%+ said / won (n) |
|---|---|---|
| 2002-18 | 84.5% / 85.5% (76) | 92.5% / 100% (27) |
| 2019-26 | 84.9% / 85.7% (49) | 93.1% / 83.3% (24) |

Home sides won 69.5% of decided Tests in 2013-18, 63.6% in 2019-22 and 58.2% in 2023-26. With 120 home points Elo
gave home sides 65.1% in 2019-26 and they won 60.8%. In hindsight 80 points scores 0.574 against 0.579 on 2019-26
(difference -0.0050 [-0.0182, +0.0075], 258 Tests) and 0.566 against 0.559 on 2008-18 (+0.0068 [-0.0028, +0.0159],
373 Tests). Both intervals include zero. That is an in-sample reading. Chosen again before each fold, the bonus does
not pass either ([home-edge report](cricket-test-home-edge-2026-12-21.md)). A smaller bonus would lower every home favourite a little. It cannot explain
six losses in 29 by itself: 40 points fewer moves a 93% favourite to about 91%.

### The market

Of the 36 decided Tests with a closing price, eight had a blend favourite of 80% or more. One lost: Australia v
Bangladesh on 13 August 2026 (simulator 97.6%, blend 96.7%, frozen Elo 95.5%, closing price 95.7%). On the Tests
where each forecaster's own favourite had 80% or more: market 9 Tests, 89.3% said, 8 won; blend 8, 90.5%, 7 won;
simulator 11, 90.2%, 8 won. Too few to say more than that the market was just as sure on the upset.

## The candidates

Each has one parameter. For a fold it is chosen by lowest two-way log loss on the decided Tests of folds that ended
on or before that fold's cut-off. The first three folds have fewer than 40 such Tests and take "no change".

One tightening after review. A Test belongs to a fold by its first day, so a Test that starts on 28 or 29 June
sits in a fold that "ended" on 1 July and can finish after that cut-off. Its result must not feed the next fold's
parameter. The fit now uses only Tests that started at least five days before the cut-off. That drops four Tests
from the next fold's fit (they stay in later fits and are still scored): Sri Lanka v Australia (29 June 2022),
England v Australia (28 June 2023), Zimbabwe v South Africa (28 June 2025), Zimbabwe v Bangladesh (28 June 2026).
The effect: the shrink for fold `f2025` goes from 0.20 to 0.15, and nothing else changes for any candidate. The
shrink row as first run, without the gap, was -0.0045 [-0.0183, +0.0058] two-way and -0.0039 [-0.0157, +0.0053]
three-way. The cap and shock rows are the same with and without it. The json keeps both (`as_first_run`).

Pass rule (both): the two-way difference against the blend on 258 decided Tests has a 95% paired bootstrap interval
wholly below zero; the three-way difference on 297 Tests does not have an interval wholly above zero.

| Candidate, applied to the blend | Two-way, 258 decided | Three-way, 297 | Two-way, whole series resampled | Passes |
|---|---|---|---|---|
| 1. Cap on the favourite's chance | -0.0024 [-0.0155, +0.0059] | -0.0021 [-0.0134, +0.0052] | -0.0024 [-0.0154, +0.0063] | No |
| 2. Shrink of log-odds above 80% | -0.0043 [-0.0181, +0.0060] | -0.0037 [-0.0156, +0.0055] | -0.0043 [-0.0195, +0.0071] | No |
| 3. Match and side shock variances times k | -0.0016 [-0.0056, +0.0020] | +0.0019 [-0.0092, +0.0115] | -0.0016 [-0.0058, +0.0021] | No |

Every interval includes zero. The blend scores 0.5824 two-way and 0.8713 three-way without any of them.

### Beside the rule

| | Cap | Shrink | Shocks |
|---|---|---|---|
| Two-way, the thirteen folds with a fitted parameter (217 Tests) | -0.0028 [-0.0190, +0.0069] | -0.0051 [-0.0221, +0.0072] | -0.0019 [-0.0066, +0.0023] |
| Two-way, 2019-22 folds (122) | +0.0004 [0.0000, +0.0013] | +0.0025 [+0.0004, +0.0052] | +0.0008 [-0.0010, +0.0026] |
| Two-way, 2023-26 folds (136) | -0.0049 [-0.0299, +0.0110] | -0.0105 [-0.0368, +0.0093] | -0.0037 [-0.0112, +0.0028] |
| Tests changed | 27 | 63 | all |
| Top bin after: Tests, said, won | 15, 93.3%, 86.7% | 10, 94.5%, 90.0% | 22, 94.1%, 81.8% |
| On the simulator alone, two-way | -0.0068 [-0.0277, +0.0080] | -0.0123 [-0.0336, +0.0045] | -0.0039 [-0.0122, +0.0033] |
| On the simulator alone, three-way | -0.0059 [-0.0242, +0.0070] | -0.0107 [-0.0292, +0.0040] | -0.0002 [-0.0125, +0.0111] |

The shrink is worse in the 2019-22 folds (its interval there lies above zero): the early folds asked for a shrink
that the next ones did not want. The cap's 2019-22 interval has its lower end at zero to four places, so it is not
called worse.

Parameter chosen for each fold, in order (`h2019a` to `h2026b`):

| Candidate | Value by fold |
|---|---|
| Cap c | none x 7, 0.90, 0.90, 0.92, 0.92, 0.88, 0.82, 0.82, 0.86, 0.86 |
| Shrink s | 1, 1, 1, 0.85, 0.75, 1, 1, 0.30, 0.45, 0.50, 0.55, 0.30, 0.10, 0.15, 0.30, 0.30 |
| Shock k | 1 x 7, 4, 2, 1, 1, 2, 4, 4, 4, 4 |

No parameter settles. The cap is first wanted after New Zealand lost to Bangladesh in January 2022, and tightens
after each later upset. Each upset is paid for in full before the fix that it prompts arrives, and that fix then
costs a little on every big favourite that wins. That is why a correction that looks worth 0.009 in hindsight
(the best single cap on all sixteen folds, 0.86, scores 0.5735) is worth 0.002 walk-forward.

### What larger shocks do

The same k on every fold. Not a declared comparison.

| k (variance multiplier) | Simulator two-way | Blend two-way | Blend three-way | Draws said (13.1% happened) | First innings inside the 90% range | Inside the 50% range | Simulator top bin: Tests, said, won |
|---|---|---|---|---|---|---|---|
| 1 (as published) | 0.5985 | 0.5824 | 0.8713 | 13.2% | 90.6% | 55.2% | 29, 94.6%, 79.3% |
| 2 | 0.5930 | 0.5802 | 0.8722 | 15.2% | 92.3% | 57.4% | 23, 94.3%, 78.3% |
| 4 | 0.5924 | 0.5801 | 0.8822 | 18.2% | 94.6% | 61.8% | 17, 93.9%, 88.2% |

Difference from k = 1, with 95% paired bootstrap intervals:

| k | Simulator two-way (258) | Blend two-way (258) | Blend three-way (297) |
|---|---|---|---|
| 2 | -0.0054 [-0.0133, +0.0014] | -0.0022 [-0.0060, +0.0012] | +0.0009 [-0.0071, +0.0084] |
| 4 | -0.0060 [-0.0198, +0.0063] | -0.0023 [-0.0091, +0.0038] | +0.0109 [-0.0064, +0.0273] |

Larger shocks pull the two-way price toward even. The point estimates are lower two-way and higher three-way;
every interval includes zero, so the scores do not separate the three settings. The descriptive figures do: at
k = 4 the 50% first-innings range covers 62% of totals, and the simulator says 18.2% draws where 13.1% happened.
The residual spread and the draw rate support the shock sizes in the build and do not support larger ones. That is
evidence against a shock-size fault at the top end, not proof.

Both re-simulations ran (3,000 simulations a run, seeds and settings of `lofo16`), so the grid was not cut.

## What this means

* The published blend stays as it is. No optional step was added, because the rule says to add one only for a
  candidate that passes.
* The overreach above 90% is five or six Tests in three or four series. A test on used data with this few events
  cannot confirm a fix. All three point estimates are on the helpful side and none is distinguishable from zero.
* The forward ledger is the place to watch it. About 2 of the next 30 favourites at 90% or more should lose if the
  price is right; 6 or more would repeat what the folds showed.
* The two leads that are not about the top end as such: Bangladesh away from home (both the ball model and Elo
  were short by about three wins in 25), and Elo's home bonus against a home edge that has fallen since 2018. The
  second was tested afterwards and does not pass (home-edge report).

## Not done, and limits

* Three candidates were tried with no correction for that. It does not matter here because none passed.
* Candidate 3 scaled the match and side shocks together and left the innings shock alone. Other shapes (a heavy
  tail, a shock per series) were not tried. A per-series shock is suggested by the losses coming in pairs, but it
  would be a fourth candidate chosen after seeing the results.
* The shock sizes behind `lofo16` are leave-one-fold-out, so later folds contribute to them, as in the published
  backtest. The choice of k is strictly from earlier folds.
* The Bangladesh reading is one side picked out after the fact from eleven.
* The five-day gap in the parameter fit was added after the results had been seen, following review. It is
  stricter than the rule as declared and changes no verdict. The forecasts being adjusted (the simulator and
  frozen Elo) are taken as published; whether their own cut-offs handle a Test in play on the cut-off day was not
  examined here.
* The first-innings coverage and overs figures of the fixed-k table need the te_k2 and te_k4 simulations, which
  sit in the git-ignored cache and take about 22 minutes of machine time to rebuild. The chances themselves are
  tracked in `reports/cricket-test-top-end-2026-12-21-shocks.csv` (297 Tests at k = 1, 2, 4), so the candidate 3
  row, its parameters and the fixed-k scores and intervals can be rebuilt without the cache.
* Machine time under the shared lock: 22 minutes (two re-simulations of sixteen folds). Everything else runs in a
  few seconds.

## Files

| File | What |
|---|---|
| `reports/cricket-test-top-end-declaration-2026-12-21.md` | The declaration |
| `reports/cricket-test-top-end-2026-12-21.py`, `.json` | Diagnosis and candidates; `BACKTEST_FOLDS=ext python reports/cricket-test-top-end-2026-12-21.py` |
| `models/intl/uncertainty/topend.py` | Cap, shrink, walk-forward choice of a parameter, shock scaling. Read by nothing in the published build |
| `reports/cricket-test-top-end-2026-12-21-shocks.csv` | Per-Test chances from the simulations at k = 1, 2, 4. Written by the script when the cache is present, read by it when the cache is absent |
| `tests/test_intl_top_end.py` | 27 tests: the transforms, the walk-forward choice (no fold sees its own results, and the gap keeps out a Test that could finish after the cut-off), the shock scaling, and that the json's cap, shrink and shock numbers come from the tracked forecasts and chances |

Candidate 3 is rebuilt with:

    BACKTEST_FOLDS=ext UNC_VARIANT=adopted python -m models.intl.backtest sim adopted --name te_k2 --edit models.intl.uncertainty.topend:edit_k2
    BACKTEST_FOLDS=ext UNC_VARIANT=adopted python -m models.intl.backtest sim adopted --name te_k4 --edit models.intl.uncertainty.topend:edit_k4
