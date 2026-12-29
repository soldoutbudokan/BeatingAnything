# ODI ball-by-ball model: method

This page is written by the build, so its figures are this build's. It says how the numbers on the site are made, how the model did on matches it
had not seen, and where it is weak.

* **The price.** One model gives the chance of each outcome of a single delivery. A simulator plays those deliveries out as whole matches, thousands of times
  a fixture. The share of simulated matches a side wins is its price.
* **How it stands.** On 901 decided ODIs of 2019 to 2026 that it had not seen, its log loss is 0.620. The model it replaced has 0.636, a results-only Elo
  0.632 and a coin 0.693 (section 9).
* **It has not been shown to beat the market.**

## 1. Data

* Every men's ODI on cricsheet.org with ball-by-ball data: 2,660 matches from 2002-06-27 to 2026-12-21, 1,300,852 deliveries in the fit (399 shortened or abandoned matches are left out: an over means something else in them).
  Cricsheet withholds Afghanistan's matches, so Afghanistan cannot be rated or simulated.
* One row a delivery, with the state before it: innings, over, wickets, score, target, who is on strike, with whom, against whom, and what each has done so far that day.
* **Records from other cricket.** First-class, one-day and T20 records, Test matches among them, enter as they stood on the day of each delivery.
* Birth dates, batting hands and bowling styles come from public player tables. A bowler without a style is classed as pace or spin by how his deliveries behave.
* Fixtures and announced elevens come from ESPN's public scoreboard feed (section 8).

## 2. Outcomes

A delivery is one of 11 things: a wide, a no-ball, a bye or leg-bye, a wicket to the bowler, a run-out, or 0, 1, 2, 3, 4 or 6 off the bat (fives count as fours). How many
runs a wide, no-ball, bye or run-out brings comes from small tables of recent ODIs.

## 3. The ball model

Each outcome has a log-odds against the dot ball, and each log-odds is a **sum of terms**, all fitted together (penalised multinomial logistic regression). A batter's rating is
therefore net of the bowlers he faced, the grounds, the years and the match situation. The last three columns say how far a term moves a delivery: the standard deviation of its
rows, in log-odds, for a wicket, a four and a six. At 0.10 a typical row makes the outcome about a tenth likelier or less likely. "Not limited" marks terms of a few rows, which
are fitted all but freely.

| term | what it is for | wicket | four | six |
|---|---|---|---|---|
| innings x over | how sides bat at each point of an innings | 0.23 | 0.17 | 0.30 |
| innings x phase x wickets down | the same with wickets gone | 0.38 | 0.30 | 0.46 |
| innings x over x wickets down | departures from the two above | 0.10 | 0.07 | 0.13 |
| phase x balls the batter has faced | **settling in**: a new batter scores slower and gets out more | 0.17 | 0.35 | 0.59 |
| deliveries since a wicket x new or settled batter | the balls after a wicket | 0.25 | 0.26 | 0.59 |
| the batter's own score (from 0, 10, 30, 45, 50 ... 95, 98, 100 ...) | playing for fifty and a hundred, and otherwise past them | 0.53 | 0.21 | 0.42 |
| striker x partner, lower order | who is in with whom when the tail bats | 0.11 | 0.11 | 0.12 |
| who wants the strike x ball of the over | refusing or stealing the single | 0.07 | 0.06 | 0.07 |
| ball of the over |  | 0.05 | 0.04 | 0.06 |
| a bowler's first ball; the rest of his first over |  |  |  | not limited |
| phase x required run rate, second innings | **chase pressure** | 0.43 | 0.26 | 0.55 |
| a free hit; the last ball of a full first innings |  |  |  | not limited |
| overs under field restrictions that no longer hold | keeps matches before July 2015 from teaching today's rates; never simulated | 0.18 | 0.32 | 0.33 |
| bowling type (eight) | pace against spin, and kinds of each | 0.13 | 0.09 | 0.07 |
| bowling type x left-handed batter | the match-up of hands | 0.08 | 0.10 | 0.20 |
| bowling type x phase |  | 0.07 | 0.07 | 0.08 |
| spin x block of five overs |  | 0.06 | 0.05 | 0.05 |
| calendar year | **the era**; a walk: each year is tied to the one before | 0.32, a year 0.02 | 0.32, a year 0.04 | 0.32, a year 0.07 |
| calendar year x phase | a walk | 0.32, a year 0.02 | 0.32, a year 0.04 | 0.32, a year 0.03 |
| calendar year x spin | a walk | 0.32, a year 0.02 | 0.32, a year 0.03 | 0.32, a year 0.03 |
| calendar year x block of five overs | how the shape of an innings has moved; a walk | 0.39, a year 0.02 | 0.30, a year 0.02 | 0.58, a year 0.02 |
| host country | **conditions** | 0.01 | 0.01 | 0.01 |
| host country x spin |  | 0.02 | 0.01 | 0.01 |
| host country x phase |  | 0.03 | 0.03 | 0.03 |
| host country x season | how a country's conditions drift; a walk | 0.02, a year 0.01 | 0.09, a year 0.03 | 0.13, a year 0.03 |
| host country x season x spin | a walk | 0.03, a year 0.01 | 0.02, a year 0.01 | 0.02, a year 0.01 |
| ground | on top of its country | 0.08 | 0.06 | 0.21 |
| ground x second innings |  | 0.07 | 0.02 | 0.03 |
| ground x spin |  | 0.08 | 0.09 | 0.15 |
| side at home; the same x spin | **home advantage** |  |  | not limited |
| batter's place in the order over his last ten innings (seven roles) | **what a man starts from** before his own record counts | 0.10 | 0.24 | 0.44 |
| his experience in the format |  | 0.08 | 0.03 | 0.04 |
| experience x role |  | 0.02 | 0.01 | 0.01 |
| his age |  | 0.02 | 0.02 | 0.02 |
| his side |  | 0.07 | 0.11 | 0.11 |
| a side outside the ten that have always played Tests | their men start from each other's average, not from the ten's |  |  | not limited |
| his runs and dismissals in other cricket against men of his kind | first-class, one-day and T20 records | 0.60 | 0.76 | 1.99 |
| **the batter** | his own level on every outcome | 0.15 | 0.14 | 0.47 |
| batter x powerplay |  | 0.17 | 0.10 | 0.37 |
| batter x death overs |  | 0.15 | 0.11 | 0.24 |
| batter x spin |  | 0.20 | 0.27 | 0.45 |
| batter x his first 15 balls |  | 0.10 | 0.09 | 0.21 |
| batter away from home |  | 0.02 | 0.01 | 0.01 |
| batter x six bowling types |  | 0.10 | 0.06 | 0.12 |
| bowler: pace or spin x part-time, regular, front-line |  | 0.09 | 0.04 | 0.06 |
| his experience in the format |  | 0.01 | 0.01 | 0.01 |
| experience x role |  | 0.01 | 0.01 | 0.01 |
| his age x pace or spin |  | 0.05 | 0.05 | 0.05 |
| his side |  | 0.11 | 0.02 | 0.08 |
| a side outside the ten that have always played Tests |  |  |  | not limited |
| a bowler still new to the format (two spans of experience) | what new men share, which an unrated man starts from |  |  | not limited |
| his runs and wickets in other cricket against men of his kind |  | 0.21 | 0.40 | 0.69 |
| **the bowler** | his own level on every outcome | 0.04 | 0.08 | 0.18 |
| bowler x powerplay |  | 0.09 | 0.12 | 0.21 |
| bowler x death overs |  | 0.11 | 0.13 | 0.15 |
| bowler x left-handed batter |  | 0.12 | 0.06 | 0.12 |
| bowler away from home |  | 0.02 | 0.01 | 0.01 |

**How far to believe a small sample.** Each row of the table is taken as a draw from a normal distribution, with a full covariance over the ten log-odds, so a man's fours say something of
his sixes. The size of each distribution is the one that makes the deliveries before 2019 most likely (`models/intl/priors.py`). No penalty was searched for on held-out matches.

**Old deliveries fade**: a delivery's weight halves every 9 years. Men change as well: each has a lasting level and one that drifts, and what is known of the second is worth 1/e as much 5 years on.

**Nothing looks ahead.** Role, experience, age, side and outside records are those of the day of each delivery.

**Men without a record here** start from their role, age, side and records in other cricket, sized on the newcomers who came before them.

## 4. What the model cannot see

Pitch, weather, and a man's form on the day are unknown before a match. The simulator draws a swing for each, on every outcome at once. Their sizes come from the likelihood
of whole matches before 2019 (`models/intl/swings.py`). Standard deviations in log-odds:

| who swings | for how long | wicket | four | six |
|---|---|---|---|---|
| the match | both sides: pitch, ball, weather | 0.14 | 0.10 | 0.21 |
| the innings | all of it | 0.20 | 0.10 | 0.22 |
| a short stage | every 5 overs | 0.26 | 0.11 | 0.29 |
| the batter's day | his innings | 0.30 | 0.12 | 0.36 |
| the bowler's day | his bowling in an innings | 0.16 | 0.11 | 0.24 |
| a spell | until he has rested more than three overs | 0.19 | 0.13 | 0.29 |

What the fit does not know of a match's setting, a side and a man is drawn on top. ODIs are played on neutral grounds often enough to fit a side batting at home and one bowling at home apart.
Australia, India, England, South Africa against each other in average conditions, 10,000 simulated matches a pairing and setting: the same two XIs with one side at home, on neutral ground, and away.

* Win probability at home / neutral / away: 57.6% / 49.6% / 41.7%
* Total batting first at home / neutral / away: 298 / 290 / 280

**Pitch dials.** The simulator's pitch options are scenarios, not forecasts. *Flat* and *hard to bat on* are one standard deviation of a match either way, *green seamer* and *dry, turning* the
gap between the ground types that help pace or spin most and the average ground.

## 5. The chase

The second innings knows its target. The required rate moves every outcome by phase, and the chase stops when it is won. A tie stands as a tie. Rain is not simulated.

## 6. Player ratings

Every delivery between full members since 2023-01-01 is worked out again with the player put in as batter or bowler, against the real opponent and in the real situation, and the chances are
averaged. That gives rates free of context: `avg` is runs a dismissal (or a wicket), `sr` runs per 100 balls, `econ` runs an over. **Value** is runs against the average player on the same deliveries, with a
dismissal priced in runs. The ± on a rating comes from the curvature of the fit at that man's own rows and is somewhat too small.

## 7. Sides

* Before a squad is named, a side that played in the last 10 days is expected to keep its last eleven. Any other gets the eleven it picked most over its last 30 matches, recent ones
  counting more, with at least 5 regular bowlers.
  For sides idle longer than that it named 7.3 of the eleven who played since 2019 (502 cases); the last XI in the same
  part of the world, used until December 2026, named 6.8.
* The batting order goes by each man's usual place, mostly where he went in last time.
* **Who bowls.** Each bowler has his usual overs by phase over the last 30 matches, at most ten in all. Over by over a captain then chooses: a rule fitted on
  every over of past matches weighs who has overs or wickets behind him, how long he has bowled and who is batting (`models/intl/captain.py`).
* The Teams sheet plays every pair of the 23 sides on neutral ground; strength is not a sum of ratings.

## 8. Simulator and schedule

One engine, `docs/models/cricket/sim.js`, runs in the browser and in the build, so a published number and one you run yourself come from the same code. A no-ball gives a free hit.

Fixtures, squads and elevens are read from ESPN's feed. Each side gets its announced eleven once there is one, else the one it is expected to pick. A match in play keeps the view from before it. Sides without data are listed and not priced.

When an associate side plays, the scheduled refresh (`INTL_ODI_ELO_BLEND=0.5`) averages the log-odds of each side's chance
with a results-only Elo rating frozen at the build's data cut-off (`elo.json`); a tie keeps the simulator's chance.
`proj.elo_blend` keeps the simulator's own chances. Declared and scored in
`reports/cricket-odi-walkforward-2019-2022-2026-12-22.md`. Between full members the price is the simulator's alone, and the
Match sheet always shows the simulator alone.

## 9. How it did on matches it had not seen

The model was fitted at sixteen half-year cut-offs and forecast the matches that followed each, 2019 to 2026. The rules were written down and the model
frozen before the run, and it was run once (`reports/cricket-sized-declaration-2026-12-28.md`, `reports/cricket-sized-2026-12-29.md`). "Old" is the model published until then,
fitted on the same data. Batting orders, bowling plans and new men's roles came from earlier matches for both. The elevens are the ones that played.

| measure (lower is better) | on | old model | this model | difference, 95% interval |  |
|---|---|---|---|---|---|
| Log loss a delivery | 455,037 deliveries | 1.3395 | 1.3318 | -0.0077 [-0.0082, -0.0072] | better |
| Winner, decided matches | 901 matches | 0.636 | 0.620 | -0.015 [-0.025, -0.006] | better |
| Range quoted for the first innings, runs | 853 matches | 32.33 | 31.31 | -1.02 [-1.56, -0.48] | better |

* **Beside others.** On the 901 decided matches a coin loses 0.693 and a results-only Elo 0.632. The price as published, which takes half of Elo
  in matches with an associate side, loses 0.617 (old model, priced the same way: 0.623; difference -0.006 [-0.013, +0.001]).
* **Too sure or not sure enough?** The best stretch of its log-odds is 1.04 ± 0.10 (1 is right, below 1 is too sure); the old model's was 0.86 ± 0.09.
* **Beside Elo**, the weight that serves best is 0.63 ± 0.18 on the model and 0.34 ± 0.13 on Elo.
* **First innings.** 89.9% of 853 totals fell inside the quoted 5-95% range and 47.7% inside the 25-75% range. The mean forecast was 0.4 runs above the mean total.
* **Home sides** were given 56.5% and won 62.0% of 669.

Favourites, decided matches:

| quoted | matches | said | won |
|---|---|---|---|
| 50-60% | 374 | 54.9% | 54.8% |
| 60-70% | 271 | 64.6% | 64.6% |
| 70-80% | 161 | 74.4% | 75.8% |
| 80-90% | 60 | 84.1% | 90.0% |
| 90-100% | 25 | 94.8% | 88.0% |

By who played:

| matches of | n | this model | old model | Elo | this model minus old |
|---|---|---|---|---|---|
| two full members | 509 | 0.614 | 0.616 | 0.629 | -0.003 [-0.013, +0.007] |
| one full member | 70 | 0.439 | 0.449 | 0.532 | -0.009 [-0.047, +0.030] |
| two associates | 322 | 0.670 | 0.707 | 0.657 | -0.037 [-0.056, -0.018] |

**Against closing odds.** Bookmakers' closing chances exist for 250 of these ODIs (Bet Better, 2023 on). The model with the toss known loses 0.6395 on them and
the closing price 0.6537: -0.0142 [-0.0397, +0.0108], no clear difference. Set beside the price, the weight that serves best on the model is 0.87 [0.22, 1.58]. A coin gets
0.23 there, which only says the prices were a little too sure on these matches, and the model's interval does not clear that. An older version had met the
same prices before. **The model has not been shown to beat the closing price.** New matches have to settle it (`reports/cricket-odi-closing-odds-2026-12-28.md`).

## 10. The simulator against the matches it was fitted on

In sample: a check that simulated cricket looks like cricket, not evidence of skill. 359 matches since 2023-07-01, 300 simulations each.

| quantity | real | simulated |
|---|---|---|
| First innings of the match: mean total | 258.3 | 259.0 |
| First innings of the match: SD of totals | 69.8 | 73.7 |
| First innings: wickets lost | 8.4 | 8.2 |
| First innings: all out (%) | 43.7 | 40.7 |
| First innings: overs | 47.8 | 48.0 |
| Side batting first wins (%) | 47.4 | 47.2 |
| Match runs | 478.3 | 482.4 |
| Match runs: SD | 117.1 | 127.5 |
| Tie (%) | 0.8 | 0.8 |
| First innings: runs in overs 1-10 | 48.2 | 47.0 |

## 11. Tried and left out

Some fifty further terms were tried on held-out matches of 2015 to 2018 and left out, for want of a gain that held from year to year. The declaration lists them. Settings: half-life 9 years; every prior sized by marginal likelihood (static/priors_odi.json).

## 12. Known weaknesses

* **Not shown to beat the market**, on 250 closing prices or against the exchanges.
* **The home edge is too small** on the held-out matches: 56.5% said, 62.0% won. The old model had the same gap.
* **The surest favourites win less often than it says:** at 90% or more, 94.8% said and 88.0% won, on 25 matches.
* **Between full members the gain over the old model is not clear:** -0.003 [-0.013, +0.007] on 509 matches. Most of it came where associates play.
* **The backtest knew who played.** A price before the elevens are named carries an error of selection that the figures above do not have.
* Afghanistan is missing from the data. Associates play few matches and lean on what their men start from.
* No ball tracking, fielding or captaincy beyond the choice of bowler.
* Rain is not simulated: every match runs its 50 overs. Day and day-night matches are not told apart beyond a ground's second-innings term.
* Injuries, rest and retirements since a side last played are unknown until a squad is named.
