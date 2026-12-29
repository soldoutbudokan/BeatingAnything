# The rebuilt cricket models against the published ones: results

Declared in [cricket-sized-declaration-2026-12-28.md](cricket-sized-declaration-2026-12-28.md). Each format is frozen by a commit and then run once; this page grows as they are run.

## ODIs, December 29, 2026: the rebuilt model replaces the published one

Frozen at commit `604128c`. Sixteen fits, each on what was bowled before a half-year began; every men's ODI of 2019 to 2026 that followed, simulated 4,000 times by both models.

| Measure (lower is better) | On | Published | Rebuilt | Difference, 95% interval |
|---|---|---|---|---|
| First rule: log loss a delivery | 455,037 deliveries | 1.3395 | 1.3318 | −0.0077 [−0.0082, −0.0072] |
| Second rule: winner, decided matches | 901 matches | 0.636 | 0.620 | −0.015 [−0.025, −0.006] |
| Second rule: range quoted for the first innings, runs | 853 innings | 32.3 | 31.3 | −1.02 [−1.56, −0.48] |

The first is below zero and nothing in the second is above it, so the rebuilt model goes in. All three intervals lie wholly below zero: it is *better* on each. It was better on
deliveries in every one of the sixteen half-years.

**Context, which decided nothing.**

* **Where the gain is.** Two associates: 0.670 against 0.707, −0.037 [−0.056, −0.018], 322 matches. Two full members: 0.614 against 0.616, −0.003 [−0.013, +0.007], 509 matches. For
  the matches with the most betting on them the gain is not clear.
* **Other forecasts.** Elo 0.632, a coin 0.693. With half of Elo mixed in where an associate plays, as published: 0.617 against 0.623, −0.006 [−0.013, +0.001]. Beside Elo the rebuilt
  model takes a weight of 0.63 ± 0.18 and Elo 0.34 ± 0.13; the published one took 0.32 and 0.52.
* **Spread.** The best stretch of the log-odds is 1.04 ± 0.10 (published 0.86 ± 0.09). The 5-95% range held 89.9% of first innings (86.3%), and the mean forecast was 0.4 runs too high (5.7 too low).
* **Toss known:** 0.616 against 0.635, −0.018 [−0.028, −0.009].
* **Home sides** were given 56.5% by both models and won 62.0% of 669. This is the plainest fault left.
* **Favourites at 90% or more** were given 94.8% and won 88.0%, but on 25 matches.
* **Prices.** Against 250 closing prices −0.014 [−0.040, +0.011]: [not shown to beat them](cricket-odi-closing-odds-2026-12-28.md). On 82 ODIs priced by Kalshi and Polymarket three hours before
  the start, −0.017 [−0.056, +0.021].

These matches are no longer fresh. A later change to the ODI model can be looked at on them, but not confirmed by them.

Files: `data/backtest/odi/sized.json` (every number here, with the commit that made it), `sized_balls.csv`, `sized_matches.csv`, `sized_misses.csv`, `sized_calibration.json`. The scoring of
deliveries and the context ran at the same moment and one overwrote the other's entry in `sized.json`; the lost entry was put back from the run's own log, not run again.

## IPL, December 29, 2026: better on deliveries, not on winners; first held back, then put in with its men drawn in

Frozen at `604128c`. Eight fits, each on what was bowled before a season began; every full-length IPL match of 2019 to 2026, simulated 4,000 times by both models in each state.

| Measure (lower is better) | On | Published | Rebuilt | Difference, 95% interval |
|---|---|---|---|---|
| First rule: log loss a delivery | 129,413 deliveries | 1.6337 | 1.6277 | −0.0060 [−0.0068, −0.0052] |
| Second rule: winner, before the team news | 533 matches | 0.6981 | 0.7010 | +0.0029 [−0.0084, +0.0143] |
| Second rule: winner, toss known | 534 matches | 0.6914 | 0.6975 | +0.0061 [−0.0046, +0.0166] |
| Second rule: range quoted for the first innings, runs | 534 innings | 16.60 | 16.43 | −0.18 [−0.48, +0.12] |

The first is below zero, in every one of the eight seasons, and nothing in the second lies wholly above it. **By the declared rule the rebuilt model would go in. It was held back, which departs from the rule,**
for what the context showed:

* The published design with its season corrections has 0.6868 with the toss known. The rebuilt one is worse than that by 0.0107 [+0.0005, +0.0211].
* Neither has been shown to beat a coin (0.6931) at picking winners: +0.0043 [−0.0103, +0.0195] for the rebuilt one, −0.0017 for the published one. Elo has 0.7045.
* The rebuilt one's best stretch of the log-odds is 0.36 ± 0.24 (published 0.54 ± 0.22). At 60 to 70% it said 63.6% and won 56.0% of 125.

Holding back costs nothing before the 2027 season, and what the site is for is the price of a match.

### The second look, the same day, and the decision

The model was too sure of itself because its men and grounds lay too far apart for the IPL. How far to draw them in (batters 0.85, bowlers 0.77, grounds 0.81) was read off the held-out deliveries of
2015 to 2018, as the declaration's amendment sets out. The same seasons of 2019 to 2026 then gave the table below. They had been scored once already, so **this describes the change and does not confirm it.**

| Measure (lower is better) | Published | Rebuilt, drawn in | Difference, 95% interval |
|---|---|---|---|
| Log loss a delivery | 1.6337 | 1.6276 | −0.0061 [−0.0068, −0.0054] |
| Winner, before the team news | 0.6981 | 0.6977 | −0.0004 [−0.0112, +0.0105] |
| Winner, toss known | 0.6914 | 0.6951 | +0.0037 [−0.0065, +0.0138] |
| Range quoted for the first innings, runs | 16.60 | 16.43 | −0.17 [−0.45, +0.11] |

Against the first run, drawing in moved winners by −0.0033 [−0.0062, −0.0003] before the news and −0.0023 [−0.0056, +0.0008] with the toss known.

**It goes in, which is what the declared rule said the first time.** It prices deliveries better in every season and picks winners about as well as the model it replaces. What speaks against it:

* The published design with its season corrections, which the site never carried, still has the best numbers on winners: 0.6868 with the toss known, 0.0084 better [−0.0016, +0.0184].
* **It has not been shown to beat a coin at picking winners:** +0.0020 [−0.0107, +0.0152] with the toss known, +0.0046 [−0.0065, +0.0155] before the news.
* Favourites at 60 to 70% with the toss known were given 63.2% and won 54.3% of 92.
* Its mean first innings was 6.8 runs too low (4.3 for the published one): scoring rose faster than either model followed.

The decision was taken after seeing these numbers, so it rests on the first run and on 2015 to 2018, not on this table.

## Tests, December 29, 2026: the rebuilt model replaces the published one

Frozen at commit `69c78ef`, batters drawn in included. Sixteen fits, each on what was bowled before a half-year began; every men's Test of 2019 to 2026 that followed. Run once.

| Measure (lower is better) | On | Published | Rebuilt | Difference, 95% interval |
|---|---|---|---|---|
| First rule: log loss a delivery | 535,578 deliveries | 1.0351 | 1.0286 | −0.0065 [−0.0071, −0.0059] |
| Second rule: winner, decided matches | 260 matches | 0.6103 | 0.6003 | −0.0100 [−0.0258, +0.0056] |
| Second rule: win, draw or loss | 299 matches | 0.9115 | 0.8994 | −0.0121 [−0.0286, +0.0047] |
| Second rule: range quoted for the first innings, runs | 299 matches | 63.48 | 63.17 | −0.31 [−1.12, +0.54] |

The first is below zero, in all sixteen half-years, and nothing in the second lies wholly above it, so the rebuilt model goes in. On results it is *not shown to be better*: every interval of the second rule holds zero.

**Context, which decided nothing.**

* **Elo is as good.** Elo has 0.5885 on the winners. With half of Elo mixed in, as published: 0.5882 against 0.5918, −0.0036 [−0.0113, +0.0040]. Beside Elo the rebuilt model takes a weight of 0.26 ± 0.27 and Elo 0.57 ± 0.29.
* **Too sure.** The best stretch of the log-odds is 0.73 ± 0.12 (published 0.69 ± 0.11). Favourites at 90% or more were given 94.3% and won 82.8%, on 29 matches. This is the plainest fault left.
* **Toss known:** 0.6054 against 0.6174, −0.0120 [−0.0301, +0.0059]. The side batting first was given 53.7% and won 50.0%.
* **Draws** were given 14.9% and came 13.0% of the time (published 14.1%). Home sides were given 54.1% and won 52.4% of 296.
* **Spread.** The 5-95% range held 88.5% of first innings (91.0%).

These matches are no longer fresh either: **all three formats have now met 2019 to 2026.**

Files: `data/backtest/test/sized.json`, `sized_balls.csv`, `sized_matches.csv`, `sized_misses.csv`, `sized_calibration.json`.

## Who is expected to play, December 29, 2026

Two fresh reviewers went over the live Test and IPL models. Neither found a fault in the ball models or the simulators. Both found one in the elevens a price rests on before they are named. Tests of 2019 to 2026
above were priced with the elevens that played, so nothing there changes. Rules were chosen on matches up to 2018; 2019 to 2026 is a second look.

**Tests: the balance of spin and pace.** The usual eleven is close to a side's last two team sheets, wherever those were played, so India were priced at home to Australia with one spinner. Now the least picked regular bowler of one kind
makes way for the most picked of the other until the eleven is within half a man of the spinners that side is expected to need in that part of the world (`models/intl/team.py`, `balanced`).
Sides that had not played for 30 days (`python -m models.intl.backtest.lineups balance`):

| | sides | men named right of 11 | change | spinners: mean miss | change |
|---|---|---|---|---|---|
| 2008 to 2018 | 294 | 8.26 to 8.30 | +0.04 ± 0.03 | 0.60 to 0.34 | −0.26 ± 0.04 |
| of them come from elsewhere | 145 | 7.92 to 7.99 | +0.07 ± 0.05 | 0.77 to 0.37 | −0.41 ± 0.07 |
| 2019 to 2026, second look | 188 | 7.61 to 7.73 | +0.12 ± 0.05 | 0.89 to 0.46 | −0.43 ± 0.06 |

(± one standard error.) Counting team sheets from the same part of the world twice, as the reviewer proposed, named fewer men right on matches up to 2018 (−0.18 ± 0.04). In ODIs the balance named no more men right (−0.02 ± 0.01), so they keep the usual eleven.

**IPL: the twelve between seasons.** The page took each side as it stood in its last match, which left out Bumrah, Marsh and Markram. That rule is right within a season and wrong before a new one. Of the eleven in a side's first match it named
5.64 right over 69 sides of 2010 to 2018, and counting the whole last season, later matches more, names 5.94 (+0.30 ± 0.11). Second look, 72 sides of 2019 to 2026: 6.03 and 6.44. On prices it shows nothing either way: before the news the winners' loss goes from 0.7003 to 0.6988 on 2015 to 2018 (12 of 220 matches change) and from 0.6977 to 0.6982 on 2019 to 2026 (36 of 533).
`data/backtest/ipl/sized.json` and the method page hold the forecasts with this rule; the table of the second look above is from before it.

**Tried and left out.**

* *Drawing in what whole Test sides are worth*, as was done for batters: held-out deliveries of 2015 to 2018 ask for 1.06 ± 0.08 of it, so there is nothing to draw in.
* *A term for Indian batters new to the IPL*, who beat their forecasts by 18 runs per 120 balls in 2015 to 2018. Learnt on the seasons before and scored on the next, it gains 3.8 ± 3.2 nats over 2016 to 2018, under a hundredth of a per cent of the loss, and nothing on winners.
* *Shrinking the final price.* The IPL's slope is 0.54 ± 0.35 on 2015 to 2018 with the toss known, and that of the Tests of 2018 1.27 ± 0.49. Neither can be told from one.

## The fourth round of reviewers, December 29, 2026

One read the ODIs and the shared code, one the Tests and the IPL. The rebuilt designs were fitted on what was known before 2015, 2016 and 2017 as well, so that their ideas could be judged on more than one
year before 2019. The questions and rules were [declared first](cricket-sized-declaration-2026-12-28.md).

**Put right, whatever the scores say:** a Test being played did not change the elevens expected in the sides' next match, though both were known; and a side that lost an ODI to Afghanistan, of which Cricsheet has no matches, would for a while have
been docked as if it had lost to a newcomer (no such match was waiting, so no price was wrong).

| Idea | On 2015 to 2018 | Decision |
|---|---|---|
| ODIs between full members: a quarter Elo | 2015 to 2017: -0.0021 [-0.0075, +0.0034] on 275. With 2018: -0.0046 [-0.0097, +0.0006] on 356 | Left out. The rule asked for an interval wholly below zero; it misses by little |
| Tests: spinners by region, on prices | -0.0028 [-0.0284, +0.0243] on 38 decided, three-way -0.021 [-0.046, +0.003] on 44 | Stays: no sign that it hurts |
| Tests: favourites fade late in the match | Weight on the pre-match odds given the lead +0.15 ± 0.23 on 156 (2019 to 2026: -0.43 ± 0.14) | Nothing to change. Before 2019 favourites were not overrated: the pre-match slope is 1.20 ± 0.20 |
| Tests: what a known eleven is worth | The step from the guessed price to the known one gets a weight of 1.23 ± 0.69 on 156 ([report](cricket-two-ways-2026-12-29.md)) | Nothing to change |

Looked at and left alone, with the reviewers' evidence: home advantage in ODIs (home sides won 51% of 77 in 2018 and 62% since), New Zealand's expected ODI eleven, rain-shortened ODIs, ties, the toss.

## The fifth round of reviewers, December 29, 2026

One read the Tests and ODIs, one the IPL and the data under all three formats. The [rules came first](cricket-sized-declaration-2026-12-28.md).

**Tests, put right: a side that flies to another part of the world within thirty days of a match.** It was expected to keep its last eleven, so Australia went to India on 21 January with one spinner. Its last eleven now takes on the balance of spin and pace of
the region it flies to. A side that stays in its region keeps its eleven: balancing that one names fewer of the men who play.

| Sides that had just played | Sides | Men named right of 11 | Spinners wrong |
|---|---|---|---|
| Changed region, 2008 to 2018 | 29 | 8.52 to 8.86 (+0.35 ± 0.15) | 1.10 to 0.28 |
| Changed region, 2019 to 2026, second look | 25 | 7.48 to 7.92 (+0.44 ± 0.14) | 1.48 to 0.64 |
| Same region, 2008 to 2018 (left alone) | 628 | 9.58 to 9.51 (-0.07 ± 0.01) | 0.41 to 0.34 |

Prices were not tested: 29 sides are too few. The guessed line-ups of [the two-way test](cricket-two-ways-2026-12-29.md) were made before this change.

**The IPL, left as it is: is the edge between two sides quoted too large?** The winners of 2015 to 2018 give that part of the price a weight of 0.38 ± 0.40, those of 2019 to 2026 0.24 ± 0.32. To learn more from matches nobody had scored, the same fits priced four other leagues, elevens
known and toss not, each match by the last IPL fit before it (April 2015 to December 2026, 2,000 simulations a match):

| League | Matches | Weight the winners give the edge | Loss (a coin: 0.6931) | Half the edge instead |
|---|---|---|---|---|
| Big Bash | 503 | 0.30 ± 0.33 | 0.6966 | -0.0039 [-0.0100, +0.0023] |
| Bangladesh | 411 | 1.32 ± 0.27 | 0.6637 | +0.0100 [+0.0011, +0.0187] |
| Caribbean | 358 | 0.95 ± 0.30 | 0.6789 | +0.0031 [-0.0062, +0.0121] |
| Pakistan | 343 | 0.12 ± 0.40 | 0.7001 | -0.0058 [-0.0128, +0.0014] |
| **All four** | **1,615** | **0.81 ± 0.16** | **0.6851** | **+0.0008 [-0.0031, +0.0046]** |

Forecasts: `data/backtest/ipl/other_leagues.csv`, made by `tools/cricket_other_leagues.py`.

* The rule asked for a weight two standard errors below one and a clear gain from halving. There is neither, so nothing changes.
* Over the four leagues the T20 model beats a coin at picking winners: 0.6851 against 0.6931, a gain of 0.0081 [0.0004, 0.0158]. That is the first sign of it in any T20 league, and it rests on Bangladesh and the Caribbean. In the IPL it has still not been shown.
* The weights differ by league more than one would like. Low ones in the IPL, the Big Bash and Pakistan may mean that sides there are closer than the men's ratings say. It was seen after the fact and is not a finding.

**Clean:** every innings total of the raw files against the processed ones (30,583 innings), winners and super overs, grounds, home sides, ages, hands and bowling types, how Tests flow from innings to innings, and home advantage in Tests and ODIs.

## The sixth round of reviewers, December 29, 2026

One read the Tests and ODIs as a bettor would, one the T20 model and its simulator. They tried 8 and about 12 ideas on matches up to 2018, and neither found a change that makes the forecasts better. **The model did not change.**

**The IPL's captain gives his two lead bowlers too little.** Against the matches of 2015 to 2018 the simulator has a side's two men of most usual overs bowl 0.27 ± 0.05 of an over too few. The [rule came first](cricket-sized-declaration-2026-12-28.md):

| Captain's choices, IPL 2015 to 2018, each season from what came before | Cost of a choice, nats | Against today's | The two men, actual less given, overs an innings |
|---|---|---|---|
| Today's | 1.1152 | | +0.21 ± 0.08 |
| A term for the two men | 1.1145 | -0.0007 ± 0.0005 | -0.04 ± 0.08 |
| Weights from the IPL alone | 1.1166 | +0.0013 ± 0.0009 | +0.17 ± 0.08 |

The term closes the gap, but the choices cost less by only 1.4 standard errors where the rule asked for two, so it stays out. A second look at 2019 to 2024 reads the same (-0.0004 ± 0.0004). By the reviewer's estimate it is worth about a tenth of a run an innings and nothing on winners. It would
count in markets on a lead bowler's overs or wickets, whose means are about 4% low.

**Looked at and left alone:**

* **Home sides in ODIs** win more than they are given: 60.6% against 56.6% on 315 to 2018 (+0.195 ± 0.124 on the log-odds), 62.1% against 56.5% on 660 since. Ball by ball there is no missing home edge, and before 2019 the miss is not clear of chance.
* **Expected elevens after a rest:** the memory of two matches is the right one in Tests; in ODIs three would name 0.02 ± 0.03 more men.
* **New Zealand's ODIs from 16 January** are priced with the side of November, which rested several regulars: 59% at home to Sri Lanka, where Elo alone says 74%. The rule is right on average, but this price is probably low until the squad is named.
* **IPL scoring since 2019** runs above the first-innings mean given, by about 7 runs. The fit does not fully take up the last season's level. Before 2019 the sign was the other way, so there is nothing to adopt; it is the first thing to look at before totals are quoted.

## The seventh round of reviewers, December 29, 2026

One followed the path from held-out forecast to published number and price, one the ball-by-ball model under Tests and ODIs. They tried 2 and about 40 ideas. One was worth a full test, and it failed. **The model did not change.** That makes five reviewers in a row whose
findings led to no better model.

**ODI men and grounds, drawn in a little?** On the deliveries of 2015 to 2018 the reviewer found a gain from cutting the distance to the average man or ground: batters to 0.95 of it, bowlers and grounds to 0.90 (-0.087 per 1,000 deliveries, z = -3.25). The
[rule](cricket-sized-declaration-2026-12-28.md) left it to prices, simulated again with the same random numbers:

| ODIs of 2015 to 2018, lower is better | Matches | Today's | Drawn in | Difference, 95% interval |
|---|---|---|---|---|
| Winner, before the toss | 407 | 0.5623 | 0.5633 | +0.0010 [-0.0020, +0.0038] |
| Range quoted for the first innings, runs | 384 | 30.87 | 30.96 | +0.09 [-0.03, +0.20] |

Both are higher, so ODIs stay as they are.

**The numbers in this report** come out the same when worked out again from the files of single matches, for Tests, ODIs and the IPL. Intervals are as wide when matches are drawn by series. The fits, tables and sizes that were looked at hold nothing from after their cut-offs, and the
Test and ODI pages run the design that was scored. The IPL page was looked at only lightly this time.

**Tests, half of Elo mixed in:** that rests on 2019 to 2026 (0.5882 against 0.6003 without it, 260 decided). On 2015 to 2018 the rebuilt model does as well or better alone: half of Elo costs +0.0088 [-0.0076, +0.0241] on 156. Both together: -0.0043 [-0.0155, +0.0068] on 416.
So the half stays, but whether it helps the rebuilt model is not settled, and it moves live prices more than anything else: India at home to Australia on 21 January go from 78% in the simulator to 71% of the decided matches. The page also moves Elo after every result with K = 28, where the sixteen folds used
K = 32 frozen at each cut-off. On the same 260 Tests the page's way has 0.5860, a difference of -0.0021 [-0.0071, +0.0028].

**Tried on held-out deliveries and found to be nothing beyond chance:** age, workload, rest, day-night, bowling type by batter's hand, left-right pairs, wear of the pitch for spin, the month in a country, the match's place in a series, World Cups, and strong bowlers against strong batters.
