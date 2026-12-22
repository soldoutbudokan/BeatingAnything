# Fresh reviewers' findings: what is tested, and how it is decided

Declared 22 December 2026, each part before its test ran. Three reviewers who had not seen the earlier work each read
one model from raw delivery to published price. They could open the 2023 to 2026 held-out matches, not the ODIs of 2019 to
2022 or the unscored IPL forecasts of 2015 to 2022. Their findings are leads; this file fixes the tests.

"Better" and "worse" are used only when a 95% interval excludes zero.

## A. The line-up used before a squad is named (ODIs and Tests)

**Fault.** Until a squad or an XI is announced, a fixture uses the side's last XI in the same part of the world, up to 24 months
old, even when the side has played since. The published England v Pakistan ODIs of May 2027 use Pakistan's XI of April 2025.

**New rule.** The last XI when the side played within 10 days (ODIs) or 30 days (Tests) of the fixture. Otherwise the eleven it
picked most over its last 30 matches, each selection counting half as much for every two matches back, with at least five
regular bowlers (four in Tests). The half-life and the day limits were read off 2010 to 2018.

**What was already seen.** Names right out of eleven, by rule, for 2010-18 and 2019-26: the old rule names fewer than the last
XI in both periods and both formats. So the names decide the rule, and the price test below is a check that it does no harm.

* **A1.** ODIs of 2019 to 2022, line-ups as known 30 days before the start, 2,000 simulations a match, the same random
  numbers for both rules: log loss with the new rule minus the old. The new rule is adopted unless the 95% interval lies
  wholly above zero.
* **A2.** The same at 120 days. **A3.** The same at 30 days on the Tests of all sixteen folds. Reported, and the same veto.
* **Context.** The reviewer's own figure: on 275 ODIs of 2023-26 between full members, the old rule scored 0.660 at 30 days
  and the last XI 0.609.

## B. A results rating for Tests that reads the margin and the conditions

Declared at 02:50 UTC. Nothing below had been looked at on a Test from 2019 on.

**Lead.** With the backtest's look-ahead gone (reviewer's first finding), the simulator adds nothing beside Elo on the 258 decided
Tests of the sixteen folds, so the partner in the blend matters more than was thought. On the 373 decided Tests of 2008 to 2018:

* home sides won by far more when the visitors came from other conditions (Asian sides outside Asia and the reverse): a margin of
  0.186 against 0.064 in log runs per wicket;
* a rating that learns from margins and gives an edge to the side playing in its own kind of conditions scored 0.026 (0.011) better
  than Elo, both with their slope fitted. The conditions edge alone took Elo from 0.5575 to 0.5418.

On the ODIs of 2008 to 2018 neither helped (margins +0.007 (0.005), conditions 0.000), so ODIs stay as they are.

**The rating.** Settings fixed on 2008 to 2018:

* margin: the log of the ratio of the two sides' runs per wicket in the match, after giving each 12 wickets at 32 runs;
* a side's strength moves by 0.05 of the difference between the margin and what was expected; draws count;
* expected margin: strength gap + 0.05 for the host + 0.15 for a side in its own conditions (Asia, or elsewhere) when the other is
  not. The second needs no host: Pakistan had it in the Emirates;
* Bangladesh, Zimbabwe, Ireland and Afghanistan start 0.7 below the rest;
* chance of winning, given a winner: logistic(5.5 x expected margin). A result counts from the day after the match's last day.

**Tests**, on the 297 Tests of the sixteen folds (258 decided), two-way log loss, paired by match:

| # | Quantity |
|---|---|
| B1 (primary) | new rating minus Elo, both knowing every earlier result |
| B2 | the simulator blended half and half with the new rating, minus the same with Elo; ratings frozen at each cut-off, as published; bowling plans from earlier matches |
| B3 | context: the simulator's and Elo's weight beside the new rating; each fold; the 34 Tests with a closing price |

**Decision.** The new rating takes Elo's place in the published blend if B1 and B2 both come out below zero. With about 0.013 of
noise on either, neither may exclude zero; the earlier years supply the evidence and these check it. If the interval of either lies
wholly above zero, it is dropped.
