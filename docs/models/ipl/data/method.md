# IPL ball-by-ball model: method

This page is written by the build, so its figures are this build's. It says how the numbers on the site are made, how the model did on matches it
had not seen, and where it is weak. Field names are in `schema.md`.

* **The price.** One model gives the chance of each outcome of a single delivery. A simulator plays those deliveries out as whole matches, thousands of times
  a fixture. The share of simulated matches a side wins is its price.
* **How it stands.** On 534 decided matches of 2019 to 2026 that it had not seen, with the toss known, its log loss is 0.695. The model it replaced has 0.691, a
  results-only Elo 0.705 and a coin 0.693 (section 9).
* **It has not been shown to beat the market.**

## 1. Data

* Every men's 20-over match on cricsheet.org with ball-by-ball data, all leagues and internationals: 11,060 matches, 2,532,100 deliveries, 2,420,862 of them in the fit. Matches cut short are left out:
  an over means something else in them. Cricsheet withholds Afghanistan's matches.
* One row a delivery, with the state before it: innings, over, wickets, score, target, who is on strike, with whom, against whom, and what each has done so far that day.
* Coverage has gaps. The Syed Mushtaq Ali Trophy thins out after 2019 and has nothing for 2025/26, and Indian state leagues are absent, so uncapped Indian players have few deliveries.
* Birth dates, hands and bowling styles come from public player tables. A bowler without a style is classed as pace or spin by how his deliveries behave.

## 2. Outcomes

A delivery is one of 11 things: a wide, a no-ball, a bye or leg-bye, a wicket to the bowler, a run-out, or 0, 1, 2, 3, 4 or 6 off the bat (fives count as fours). How many
runs a wide, no-ball, bye or run-out brings comes from small tables of recent IPL seasons, and so do wickets off wides and no-balls.

## 3. The ball model

Each outcome has a log-odds against the dot ball, and each log-odds is a **sum of terms**, all fitted together (penalised multinomial logistic regression). A batter's rating is
therefore net of the bowlers he faced, the grounds, the leagues and the match situation; men who play in several leagues tie those leagues to one scale. The last three columns say how far a
term moves a delivery: the standard deviation of its rows, in log-odds, for a wicket, a four and a six. At 0.10 a typical row makes the outcome about a tenth likelier or less
likely. "Not limited" marks terms of a few rows, which are fitted all but freely.

| term | what it is for | wicket | four | six |
|---|---|---|---|---|
| innings x over | how sides bat at each point of an innings | 0.32 | 0.25 | 0.44 |
| innings x phase x wickets down | the same with wickets gone | 0.35 | 0.28 | 0.53 |
| innings x over x wickets down | departures from the two above | 0.08 | 0.06 | 0.08 |
| phase x balls the batter has faced | **settling in**: a new batter scores slower and gets out more | 0.30 | 0.32 | 0.67 |
| deliveries since a wicket x new or settled batter | the balls after a wicket | 0.25 | 0.27 | 0.39 |
| the batter's own score (from 0, 10, 30, 45, 50 ... 95, 98, 100 ...) | playing for fifty and a hundred, and otherwise past them | 0.13 | 0.08 | 0.20 |
| striker x partner, lower order | who is in with whom when the tail bats | 0.14 | 0.07 | 0.13 |
| who wants the strike x ball of the over | refusing or stealing the single | 0.06 | 0.10 | 0.05 |
| ball of the over |  | 0.05 | 0.03 | 0.05 |
| a bowler's first ball; the rest of his first over |  |  |  | not limited |
| phase x required run rate, second innings | **chase pressure** | 0.41 | 0.22 | 0.52 |
| a free hit; the last ball of a full first innings |  |  |  | not limited |
| bowling type (eight) | pace against spin, and kinds of each | 0.09 | 0.18 | 0.20 |
| bowling type x left-handed batter | the match-up of hands | 0.10 | 0.16 | 0.28 |
| bowling type x phase |  | 0.06 | 0.10 | 0.06 |
| spin x block of two overs |  | 0.04 | 0.05 | 0.06 |
| calendar year | **the era**; a walk: each year is tied to the one before | 0.45, a year 0.04 | 0.45, a year 0.03 | 0.45, a year 0.09 |
| calendar year x phase | a walk | 0.45, a year 0.02 | 0.45, a year 0.02 | 0.45, a year 0.04 |
| league | **the league**: its standard of play, its grounds | 0.07 | 0.06 | 0.05 |
| league x phase |  | 0.05 | 0.02 | 0.08 |
| league x season | how a league's scoring drifts; a walk | 0.01, a year 0.01 | 0.01, a year 0.01 | 0.01, a year 0.01 |
| league x season x spin | a walk | 0.03, a year 0.01 | 0.05, a year 0.01 | 0.03, a year 0.01 |
| ground | on top of its league | 0.06 | 0.13 | 0.28 |
| ground x spin |  | 0.04 | 0.08 | 0.05 |
| side batting at home; side bowling at home | **home advantage** |  |  | not limited |
| batter's place in the order over his last ten innings (seven roles) | **what a man starts from** before his own record counts | 0.03 | 0.30 | 0.48 |
| experience in T20s x role |  | 0.08 | 0.07 | 0.08 |
| his age |  | 0.04 | 0.17 | 0.06 |
| the leagues a batter has played in | men of a league start from each other's average | 0.10 | 0.20 | 0.38 |
| **the batter** | his own level on every outcome | 0.16 | 0.12 | 0.33 |
| batter x powerplay |  | 0.14 | 0.11 | 0.31 |
| batter x death overs |  | 0.08 | 0.10 | 0.16 |
| batter x spin |  | 0.21 | 0.20 | 0.33 |
| batter x his first 10 balls |  | 0.15 | 0.14 | 0.23 |
| batter x six bowling types |  | 0.07 | 0.06 | 0.11 |
| bowler: pace or spin x part-time, regular, front-line |  | 0.03 | 0.04 | 0.06 |
| experience x role |  | 0.02 | 0.06 | 0.05 |
| his age x pace or spin |  | 0.01 | 0.01 | 0.01 |
| the leagues a bowler has played in |  | 0.03 | 0.13 | 0.22 |
| **the bowler** | his own level on every outcome | 0.07 | 0.09 | 0.20 |
| bowler x powerplay |  | 0.10 | 0.07 | 0.12 |
| bowler x death overs |  | 0.13 | 0.12 | 0.12 |
| bowler x left-handed batter |  | 0.12 | 0.05 | 0.09 |
| league x season x phase | a walk | 0.01, a year 0.01 | 0.01, a year 0.00 | 0.01, a year 0.00 |
| ground x second innings | chasing and dew | 0.04 | 0.01 | 0.03 |
| the same from 20 and from 24 an over | hopeless chases | 0.22 | 0.26 | 0.48 |
| matches with an Impact Player, by phase | what twelve men a side change |  |  | not limited |

**How far to believe a small sample.** Each row of the table is taken as a draw from a normal distribution, with a full covariance over the ten log-odds, so a man's fours say something of
his sixes. The size of each distribution is the one that makes the deliveries before the IPL of 2019 most likely (`models/ipl/sizes.py`). No penalty was searched for on held-out matches.

**Drawn in for matches to come.** On held-out deliveries of 2015 to 2018 men lay closer together than the fit had them. So their distance from the average IPL man or ground of their kind is cut: batters to 0.85, bowlers to 0.77, grounds to 0.81 of what the
fit says (`models/intl/narrow.py`).

**Old deliveries fade**: a delivery's weight halves every 4 years. Men change as well: each has a lasting level and one that drifts, and what is known of the second is worth 1/e as much 5 years on.

**Nothing of the match looks ahead.** Role, experience and age are those of the day of each delivery. The leagues a man has played in are counted to the day of the fit.

**Men without a T20 on record** start from the average man of their age new to the place. The player table's word for them (opener, all-rounder, bowler) says where they go in and how much they bowl. That table is today's, so in
the test of section 9 the word may rest on what a man did later. Such men hold 3% of the places.

## 4. What the model cannot see

Pitch, weather, dew, and a man's form on the day are unknown before a match. The simulator draws a swing for each, on every outcome at once. Their sizes come from the likelihood of whole
matches before 2019 (`models/intl/swings.py`). Standard deviations in log-odds:

| who swings | for how long | wicket | four | six |
|---|---|---|---|---|
| the match | both sides: pitch, ball, weather | 0.05 | 0.04 | 0.08 |
| a match of a franchise league | both sides | 0.05 | 0.04 | 0.07 |
| an innings of a franchise league | all of it | 0.08 | 0.06 | 0.10 |
| the innings | all of it | 0.15 | 0.17 | 0.26 |
| a short stage | every 5 overs | 0.19 | 0.10 | 0.19 |
| the batter's day | his innings | 0.20 | 0.11 | 0.25 |
| the bowler's day | his bowling in an innings | 0.10 | 0.08 | 0.13 |
| a spell | until he has rested more than three overs | 0.14 | 0.13 | 0.24 |

What the fit does not know of a match's setting, a side and a man is drawn on top.

**Dials.** Pitch (`flat`, `normal`, `slow_low`, `seaming`) and dew (`none`, `normal`, `heavy`) are scenarios, not forecasts: a standard deviation of a match either way, with the gap between the grounds
that help pace or spin most and the average ground, and for dew the spread between the two innings of a match.

## 5. Player ratings

Every IPL delivery of 2024 to 2026 is worked out again with the player put in as batter or bowler, against the real opponent and in the real situation, and the chances are averaged. That gives rates free of context.

* `sr` runs per 100 balls, `avg` runs a dismissal, `econ` runs an over, `out_pct` and `wkt_pct` dismissals and wickets per 100 balls.
* **Run value** (`rv100`, `rv_over`): runs, with a dismissal priced by what a wicket costs in that situation. Losing one in the third over costs far more than in the nineteenth. `vs_avg` is the same against the average IPL player on the same deliveries.
* `obs_*` is what he actually did since 2024, beside what an average player would have done on those deliveries. No shrinkage.
* `wpa` is win probability added, from a separate model of the match state.
* The ± comes from the curvature of the fit at that man's own rows and is somewhat too small. Ratings of men who have not played for over a year fade toward what they started from.

**Value above replacement (VARP).** His run value less that of a fringe IPL player of his role, times the balls he faces or the overs he bowls a match. `varp_wp` turns runs into win probability by
the slope the simulator gives between even sides. A side's strength is not a sum of these: it comes from simulating the twelve.

## 6. Grounds, leagues, seasons

* Ground multipliers are the model's ground terms on IPL deliveries, against an average ground.
* League strength is the average batter and bowler of each league since 2023, worked out in IPL conditions.
* The season to come is played at the level of IPL 2026, the last one in the data.

## 7. Sides

* The squads are those of IPL 2026. Trades, retentions and the next auction are not in the model.
* The default twelve are the men the side picked most over the season, later matches counting more, with at most four from overseas.
* **Who bats next.** At the fall of a wicket the next man is drawn, by his usual place and time and by the state of the innings (`models/ipl/nextin.py`).
* **Who bowls.** Over by over a captain chooses: a rule fitted on every over of past franchise matches weighs a man's usual overs by phase, how he has gone so far, who has rested and who is batting
  (`models/ipl/captain.py`). Nobody bowls more than four.

## 8. Simulator

`docs/models/ipl/sim.js` runs in the browser and `models/ipl/sim.py` in the build. They are the same engine and agree within the error of simulation (`meta.json`). A no-ball gives a free hit, a chase stops when it is won,
and a tie goes to a simplified super over.

## 9. How it did on seasons it had not seen

The model was fitted before each season from 2019 to 2026, on what had been bowled by then, and forecast that season's matches. The rules were written down and the model frozen before the
run. **The numbers below are a second look, not that run.** The first run said to put the model in, but it was too sure of itself, so men and grounds were drawn
together by amounts read off 2015 to 2018 and a side's
first match of a season is forecast with the men it picked most in the last one. The same seasons were scored again. They describe this model and do not confirm it (`reports/cricket-sized-declaration-2026-12-28.md`, `reports/cricket-sized-2026-12-29.md`). "Old" is the model published until then, fitted on the same deliveries. Below, the winner
is priced with the toss and the elevens known.

| measure (lower is better) | on | old model | this model | difference, 95% interval |  |
|---|---|---|---|---|---|
| Log loss a delivery | 129,413 deliveries | 1.6337 | 1.6276 | -0.0061 [-0.0068, -0.0054] | better |
| Winner, decided matches | 534 matches | 0.691 | 0.695 | +0.003 [-0.007, +0.014] | no clear difference |
| Range quoted for the first innings, runs | 534 matches | 16.60 | 16.43 | -0.17 [-0.45, +0.11] | no clear difference |

Winners, log loss (lower is better):

| what is known | matches | this model | old model | old, corrected in season | Elo | coin |
|---|---|---|---|---|---|---|
| before the team news | 533 | 0.6982 | 0.6981 | 0.6911 | 0.7045 | 0.6931 |
| toss and elevens | 534 | 0.6949 | 0.6914 | 0.6868 | 0.7045 | 0.6931 |

* **Before the team news** this model minus the old one is +0.0001 [-0.0105, +0.0108]: no clear difference.
* **Against a coin**, with the toss known, it is +0.0017 [-0.0109, +0.0150]: no clear difference. IPL sides are close to one another, and one match says little.
* **First innings.** The mean forecast was 6.8 runs below the mean total; its typical error is 33 runs.

Favourites, with the toss known:

| quoted | matches | said | won |
|---|---|---|---|
| 50-60% | 438 | 54.3% | 54.6% |
| 60-70% | 92 | 63.2% | 54.3% |
| 70-80% | 4 | 71.8% | 50.0% |

The older walk-forward, with bookmakers' closing odds, is in `reports/cricket-ipl-walkforward-2026-12-21.md`: that model could not be told from the closing odds.

## 10. The simulator against the matches it was fitted on

In sample: a check that simulated cricket looks like cricket, not evidence of skill. 141 matches of 2025 to 2026, 400 simulations each.

| quantity | real | simulated |
|---|---|---|
| 1st-innings total | 194.11 | 194.77 |
| 1st-innings wickets | 6.33 | 6.22 |
| 1st-innings powerplay runs | 58.74 | 56.98 |
| 2nd-innings total | 178.18 | 177.52 |
| 2nd-innings wickets | 5.64 | 5.75 |
| 2nd-innings powerplay runs | 59.78 | 60.50 |
| Chasing side win rate | 0.57 | 0.55 |
| Wides per innings | 5.17 | 5.06 |
| Sixes per innings | 9.40 | 9.51 |
| Fours per innings | 15.79 | 15.68 |

## 11. Known weaknesses

* **Not shown to beat the market.** The rebuilt model has not met closing odds.
* **Not shown to beat a coin at picking winners** (+0.0017 [-0.0109, +0.0150] on 534 matches). What it does better than the old one is price a delivery.
* **First innings were forecast 6.8 runs too low** over the eight seasons. A season's level is only known once it is played, and scoring has risen.
* The page's squads are last season's until the next one starts, and injuries are not known.
* No ball tracking, fielding or captaincy beyond who bowls and who bats next.
* A ground that changed its surface or its boundaries is only partly followed: old deliveries fade, and that is all.
* Leagues that share few players with others have less certain strengths. Uncapped Indian players lean on what they start from.
* The super over is simplified.
