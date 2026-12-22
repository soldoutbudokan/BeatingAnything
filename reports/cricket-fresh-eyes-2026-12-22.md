# Fresh reviewers' findings: results

22 December 2026. Three reviewers who had not seen the earlier work each read one cricket model from raw delivery to published
price. What was tested and how each part is decided was written first, in `cricket-fresh-eyes-declaration-2026-12-22.md`. Differences
are new minus old, so below zero favours the change; brackets hold 95% intervals from resampling matches. "Better" and "worse" are used only
when the interval excludes zero.

## The Test backtest looked ahead

The walk-forward simulated each Test with the overs every bowler really bowled in it. No forecast knows those, and the result shapes
them: a side being beaten turns to its part-timers. Bowling plans now come from each side's earlier Tests, by the rule the live
build uses (`models/intl/plans.py`).

| Two-way log loss, 258 decided Tests of 2019 to 2026 | With the look-ahead | Corrected |
|---|---|---|
| Simulator | 0.5985 | 0.6073 |
| Half simulator, half Elo (published) | 0.5824 | 0.5869 |
| Elo, ratings frozen at each cut-off | 0.5809 | 0.5809 |
| Coin | 0.6931 | 0.6931 |

* Simulator, corrected minus uncorrected: +0.0089 [-0.0028, +0.0206].
* The blend is still better than the simulator, -0.0204 [-0.0355, -0.0056].
* It is not better than Elo: +0.0078 [-0.0100, +0.0252] against Elo with every earlier result.
* Side by side with Elo in one regression the simulator's weight is 0.02 (0.25) and Elo's 0.84 (0.27).
* With draws, 0.8969 against 0.8853 before: +0.0117 [0.000, +0.0232].

## A. The line-up used before a squad is named

| # | Forecasts | Old rule | New rule | Difference | Names right of 11 |
|---|---|---|---|---|---|
| A1 | 347 ODIs, 2019 to 2022, 30 days out | 0.6202 | 0.6155 | -0.0047 [-0.0195, +0.0105] | 6.56 to 6.92 |
| A2 | 346 ODIs, 2019 to 2022, 120 days out | | | -0.0002 [-0.0146, +0.0139] | 6.19 to 6.39 |
| A3 | 254 decided Tests, 2019 to 2026, 30 days out | 0.6140 | 0.5977 | -0.0163 [-0.0354, +0.0021] | 7.24 to 7.50 |

No veto was met, so the new rule is adopted, as declared: it names more of the men who play. None of the price differences excludes zero.

## B. A Test rating that reads margins and conditions

| # | Quantity | Result |
|---|---|---|
| B1 | new rating minus Elo, both with every earlier result | +0.0097 [-0.0191, +0.0404] |
| B2 | simulator blended with the new rating, minus the same with Elo | +0.0037 [-0.0121, +0.0204] |
| | new rating minus Elo, both frozen at the cut-off | +0.0135 [-0.0173, +0.0468] |

Both primary differences came out above zero, so it misses its declared rule and Elo stays. On the years it was built on, 2008 to 2018,
it had scored 0.026 (0.011) better.
