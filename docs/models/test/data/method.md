# Test ball-by-ball model: method

This page is written by the build, so its figures are this build's. It says how the numbers on the site are made, how the model did on matches it
had not seen, and where it is weak.

* **The price.** One model gives the chance of each outcome of a single delivery. A simulator plays those deliveries out as whole matches, thousands of times
  a fixture. The share of simulated matches a side wins is its price.
* **How it stands.** On 260 decided Tests of 2019 to 2026 that it had not seen, its log loss is 0.600. The model it replaced has 0.610, a results-only Elo
  0.588 and a coin 0.693 (section 9).
* **It has not been shown to beat the market.**
* **Weather.** The time a Test has comes from the rain at the ground: the NOAA GFS forecast when the day is within 8 days, the ground's rain record for that time of year otherwise. On 480 Tests (2015 to 2026) the rain measured during the match sorts drawn Tests from decided ones (AUC 0.64, against 0.52 for the host-country curve it replaces). The forecast is weaker evidence, and on 153 held-out Tests the build with the forecast is not clearly different from the build without weather: two-way +0.005 [-0.001, +0.012], three-way +0.002 [-0.011, +0.015] (section 6).

## 1. Data

* Every men's Test on cricsheet.org with ball-by-ball data: 909 matches from 2001-12-19 to 2026-12-17, 1,750,491 deliveries in the fit.
  Cricsheet withholds Afghanistan's matches, so Afghanistan cannot be rated or simulated.
* One row a delivery, with the state before it: innings, over, wickets, score, lead, target, overs bowled in the match and left in it, who is on strike, with whom, against whom, and what each has done so far that day.
* **Records from other cricket.** First-class, one-day and T20 records, ODI matches among them, enter as they stood on the day of the fit: a man takes the same record to every ball he has played, and the fit learns what such a record is worth.
* Birth dates, batting hands and bowling styles come from public player tables. A bowler without a style is classed as pace or spin by how his deliveries behave.
* Fixtures and announced elevens come from ESPN's public scoreboard feed (section 8).

## 2. Outcomes

A delivery is one of 11 things: a wide, a no-ball, a bye or leg-bye, a wicket to the bowler, a run-out, or 0, 1, 2, 3, 4 or 6 off the bat (fives count as fours). How many
runs a wide, no-ball, bye or run-out brings comes from small tables of recent Tests.

## 3. The ball model

Each outcome has a log-odds against the dot ball, and each log-odds is a **sum of terms**, all fitted together (penalised multinomial logistic regression). A batter's rating is
therefore net of the bowlers he faced, the grounds, the years and the match situation. The last three columns say how far a term moves a delivery: the standard deviation of its
rows, in log-odds, for a wicket, a four and a six. At 0.10 a typical row makes the outcome about a tenth likelier or less likely. "Not limited" marks terms of a few rows, which
are fitted all but freely.

| term | what it is for | wicket | four | six |
|---|---|---|---|---|
| innings x age of the innings in overs | how sides bat at each point of an innings | 0.05 | 0.06 | 0.17 |
| innings x phase x wickets down | the same with wickets gone | 0.01 | 0.01 | 0.01 |
| innings x age of the innings in overs x wickets down | departures from the two above | 0.06 | 0.02 | 0.07 |
| wickets down | what the wickets have in common over innings and phases | 0.13 | 0.07 | 0.43 |
| phase x balls the batter has faced | **settling in**: a new batter scores slower and gets out more | 0.07 | 0.17 | 0.25 |
| deliveries since a wicket x new or settled batter | the balls after a wicket | 0.08 | 0.22 | 0.53 |
| the batter's own score (from 0, 10, 30, 45, 50 ... 95, 98, 100 ...) | playing for fifty and a hundred, and otherwise past them | 0.37 | 0.15 | 0.20 |
| striker x partner, lower order | who is in with whom when the tail bats | 0.15 | 0.12 | 0.26 |
| who wants the strike x ball of the over | refusing or stealing the single | 0.09 | 0.15 | 0.23 |
| ball of the over |  | 0.02 | 0.02 | 0.03 |
| a bowler's first ball; the rest of his first over |  |  |  | not limited |
| overs already bowled in the match | **pitch wear** | 0.01 | 0.01 | 0.01 |
| the same x spin | what wear adds for spinners | 0.10 | 0.03 | 0.09 |
| first innings: score x wickets; second: lead x wickets | sides bat otherwise at 450 for 3 than at 150 for 3 | 0.19 | 0.07 | 0.35 |
| third innings: lead x wickets | setting a target | 0.16 | 0.16 | 0.30 |
| third innings: lead x overs left in the match | swinging before a declaration, blocking when behind | 0.22 | 0.14 | 0.51 |
| first innings: put in, or chose to bat x overs bowled | what the captain who won the toss saw in the pitch | 0.11 | 0.03 | 0.10 |
| fourth innings: runs needed x wickets | **the chase or the block** | 0.19 | 0.20 | 0.46 |
| fourth innings: runs needed an over x overs left | batting out time | 0.07 | 0.06 | 0.15 |
| pace or spin x overs the bowler has already bowled | tiredness | 0.04 | 0.05 | 0.14 |
| last over, five and fifteen of a day of 90 overs; first five of the next | playing for the close | 0.07 | 0.07 | 0.07 |
| a recognised batter with 7, 8 or 9 wickets down |  | 0.20 | 0.20 | 0.20 |
| bowling type (eight) | pace against spin, and kinds of each | 0.07 | 0.16 | 0.39 |
| bowling type x left-handed batter | the match-up of hands | 0.10 | 0.11 | 0.28 |
| bowling type x phase |  | 0.02 | 0.06 | 0.06 |
| calendar year | **the era**; a walk: each year is tied to the one before | 0.32, a year 0.03 | 0.32, a year 0.02 | 0.32, a year 0.02 |
| calendar year x phase | a walk |  |  | not limited |
| calendar year x spin | a walk |  |  | not limited |
| host country | **conditions** | 0.12 | 0.14 | 0.15 |
| host country x spin |  | 0.02 | 0.01 | 0.01 |
| host country x phase |  | 0.06 | 0.05 | 0.08 |
| host country x season | how a country's conditions drift; a walk | 0.02, a year 0.01 | 0.01, a year 0.00 | 0.01, a year 0.01 |
| host country x season x spin | a walk | 0.04, a year 0.05 | 0.02, a year 0.01 | 0.02, a year 0.01 |
| ground | on top of its country | 0.04 | 0.07 | 0.16 |
| ground x third and fourth innings |  | 0.13 | 0.05 | 0.17 |
| ground x spin |  | 0.09 | 0.04 | 0.04 |
| side at home (one edge, for bat and ball alike); the same x spin | **home advantage** |  |  | not limited |
| a side in its own kind of conditions (Asia, or elsewhere) against one that is not; the same x spin |  |  |  | not limited |
| batter's place in the order over his last ten innings (seven roles) | **what a man starts from** before his own record counts | 0.24 | 0.01 | 0.01 |
| his experience in the format |  | 0.03 | 0.01 | 0.03 |
| experience x role |  | 0.02 | 0.01 | 0.01 |
| his age |  | 0.04 | 0.02 | 0.08 |
| his side |  | 0.11 | 0.03 | 0.07 |
| his record in the other format, by balls |  | 0.18 | 0.20 | 0.60 |
| his runs and dismissals in other cricket against men of his kind | first-class, one-day and T20 records | 0.51 | 0.64 | 1.77 |
| **the batter** | his own level on every outcome | 0.12 | 0.17 | 0.46 |
| batter x new ball |  | 0.06 | 0.02 | 0.04 |
| batter x old ball |  | 0.08 | 0.07 | 0.14 |
| batter x spin |  | 0.15 | 0.24 | 0.49 |
| batter x his first 30 balls |  | 0.05 | 0.07 | 0.27 |
| batter away from home |  | 0.03 | 0.01 | 0.01 |
| batter x six bowling types |  | 0.15 | 0.07 | 0.29 |
| bowler: pace or spin x part-time, regular, front-line |  | 0.10 | 0.03 | 0.07 |
| his experience in the format |  | 0.01 | 0.01 | 0.01 |
| experience x role |  | 0.03 | 0.03 | 0.03 |
| his age x pace or spin |  | 0.04 | 0.03 | 0.04 |
| his side |  | 0.11 | 0.03 | 0.12 |
| his record in the other format, by balls |  | 0.04 | 0.04 | 0.03 |
| his runs and wickets in other cricket against men of his kind |  | 0.16 | 0.45 | 0.65 |
| **the bowler** | his own level on every outcome | 0.06 | 0.10 | 0.17 |
| bowler x new ball |  | 0.05 | 0.02 | 0.16 |
| bowler x old ball |  | 0.12 | 0.04 | 0.06 |
| bowler x left-handed batter |  | 0.11 | 0.07 | 0.25 |
| bowler away from home |  | 0.02 | 0.01 | 0.02 |

**How far to believe a small sample.** Each row of the table is taken as a draw from a normal distribution, with a full covariance over the ten log-odds, so a man's fours say something of
his sixes. The size of each distribution is the one that makes the deliveries before 2019 most likely (`models/intl/priors.py`). No penalty was searched for on held-out matches.

**Drawn in for matches to come.** On held-out deliveries of 2015 to 2018 men lay closer together than the fit had them. So their distance from the average man of their kind in Tests between full members is cut: batters to 0.85 of what the
fit says (`models/intl/narrow.py`).

**Old deliveries fade**: a delivery's weight halves every 9 years. Men change as well: each has a lasting level and one that drifts, and what is known of the second is worth 1/e as much 5 years on.

**Nothing looks ahead.** Role, experience, age and side are those of the day of each delivery. Outside records stop at the day of the fit, which in every test comes before the matches it is scored on.

**Men without a record here** start from their role, age, side and records in other cricket, sized on the newcomers who came before them.

## 4. What the model cannot see

Pitch, weather, and a man's form on the day are unknown before a match. The simulator draws a swing for each, on every outcome at once. Their sizes come from the likelihood
of whole matches before 2019 (`models/intl/swings.py`). Standard deviations in log-odds:

| who swings | for how long | wicket | four | six |
|---|---|---|---|---|
| the match | both sides: pitch, ball, weather | 0.12 | 0.11 | 0.21 |
| a side in the match | both its innings | 0.10 | 0.07 | 0.18 |
| the innings | all of it | 0.05 | 0.04 | 0.10 |
| a third or fourth innings | all of it, in place of the one above | 0.18 | 0.14 | 0.38 |
| a stage of the innings | every 20 overs | 0.14 | 0.10 | 0.28 |
| a stage of a third or fourth innings | every 20 overs | 0.23 | 0.17 | 0.49 |
| a short stage | every 5 overs | 0.18 | 0.17 | 0.46 |
| the batter's day | his innings | 0.18 | 0.16 | 0.48 |
| the bowler's day | his bowling in an innings | 0.14 | 0.10 | 0.29 |
| a spell | until he has rested more than three overs | 0.18 | 0.14 | 0.37 |

What the fit does not know of a match's setting, a side and a man is drawn on top. The model has one home edge, for bat and ball alike: Tests are almost never played on neutral ground.
India, Australia, New Zealand, England against each other in average conditions, 3,000 simulated matches a pairing and setting: the same two XIs with one side at home, on neutral ground, and away.

* Win probability at home / neutral / away: 48.5% / 42.1% / 35.9%
* Total batting first at home / neutral / away: 355 / 343 / 329
* Draw at home or away / neutral: 15.6% / 15.8%

**Pitch dials.** The simulator's pitch options are scenarios, not forecasts. *Flat* and *hard to bat on* are one standard deviation of a match either way, *green seamer* and *dry, turning* the
gap between the ground types that help pace or spin most and the average ground.

## 5. Time, declarations and the follow-on

Cricsheet does not say which ball was bowled on which day, so the model counts time in overs.

* **Overs available.** A drawn Test shows how many overs it had room for; one with a result shows only that it had at least so many. A Kaplan-Meier estimate by host country, shrunk toward
  the pooled one, turns that into a distribution. Each simulated match draws from it and is drawn when the overs run out.
* **Weather.** The overs available depend on the rain at the ground. Rain is counted as wet playing hours (09:00
  to 19:00 local) at the nearest weather station, summed over the five days. The overs available given that total
  are a Kaplan-Meier curve of the 832 Tests since 2001 with weather, weighted toward Tests with a
  similar total (a draw shows the overs a match had, a result only a lower bound). A dry match has a median of
  431 overs and a 2.8% chance of fewer than 350; with 15 wet hours the median is
  342 and the chance 61%. Drawn share of Tests by wet hours measured during the match:

  | Wet playing hours | Tests | Drawn |
  |---|---|---|
  | 0 | 189 | 12% |
  | 0-2 | 78 | 8% |
  | 2-5 | 61 | 8% |
  | 5-10 | 58 | 17% |
  | 10-15 | 27 | 26% |
  | over 15 | 15 | 47% |

  Before a match the wet hours are not known, so each day's are drawn at random: from what was measured on past
  Test days with a similar forecast when the day is within 8 days (NOAA GFS runs, archived for
  1,785 Test days since 2021), and from the ground's rain record for that half-month otherwise.
  The forecast is weak evidence. Up to six days ahead, a day forecast dry had a wet hour 3% of the time and a day
  forecast wet (over 5 mm in playing hours) 42% of the time. Each fixture's row shows what was used.
* **Weather, tested.** Walk-forward over 480 Tests (2015 to 2026, 66 drawn), scoring the draw chance
  that time alone implies, as log loss against the host-country curve (negative is better, 95% interval): the
  rain measured during the match, which is not known beforehand, -0.015 [-0.036, +0.006]; the rain record alone
  +0.002 [-0.007, +0.010]. On the 238 Tests since 2021 with an archived forecast, the forecast against the rain record:
  -0.003 [-0.018, +0.014]. None is a clear difference. In the simulator, on 153 held-out Tests (11.1% drawn):

  | Time available from | Two-way | Three-way | Draws quoted | Two-way against no weather | Three-way against no weather |
  |---|---|---|---|---|---|
  | Host-country curve (no weather) | 0.626 | 0.883 | 12.0% |  |  |
  | Rain record | 0.632 | 0.880 | 11.7% | +0.006 [+0.000, +0.012] | -0.003 [-0.020, +0.013] |
  | Forecast, 24 h before (published method) | 0.631 | 0.885 | 11.2% | +0.005 [-0.001, +0.012] | +0.002 [-0.011, +0.015] |
  | Rain measured during the match (look-ahead) | 0.632 | 0.878 | 11.7% | +0.006 [-0.001, +0.014] | -0.005 [-0.029, +0.018] |

  The forecast version quotes fewer draws when the forecast is dry and more when it is wet:

  | Forecast wet hours (mean) | Tests | Drawn | No weather | Forecast |
  |---|---|---|---|---|
  | 0-1 | 48 | 8.3% | 11.5% | 8.8% |
  | 1-2.5 | 25 | 8.0% | 11.0% | 8.9% |
  | 2.5-4.5 | 41 | 14.6% | 13.3% | 12.2% |
  | over 4.5 | 39 | 12.8% | 12.1% | 14.7% |

  10 of the 17 draws in the backtest went 350 overs or more, so they lost little time. A weather input
  cannot find those.
* **Declarations.** A logistic model on the ends of overs in the first three innings: runs or lead, wickets, overs left and what the target would ask an over.
* **Follow-on.** A logistic model on the lead, the overs the bowlers have just bowled and the time left.

* Innings 1: declared / all innings: 172 / 909 (model expects 170.0)
* Innings 2: declared / all innings: 94 / 905 (model expects 92.8)
* Innings 3: declared / all innings: 272 / 706 (model expects 269.3)
* Follow-on enforced when available (since 2010): 63 of 132
* Mean spell, pace / spin (overs): 4.3 / 6.3

## 6. Player ratings

Every delivery between full members since 2022-01-01 is worked out again with the player put in as batter or bowler, against the real opponent and in the real situation, and the chances are
averaged. That gives rates free of context: `avg` is runs a dismissal (or a wicket), `sr` runs per 100 balls, `econ` runs an over. **Value** is runs against the average player on the same deliveries, with a
dismissal priced in runs. The ± on a rating comes from the curvature of the fit at that man's own rows and is somewhat too small.

## 7. Sides

* Before a squad is named, a side that played in the last 30 days is expected to keep its last eleven. Any other gets the eleven it picked most over its last 30 matches, recent ones
  counting more, with at least 4 regular bowlers.
  For sides idle longer than that it named 7.6 of the eleven who played since 2019 (191 cases); the last XI in the same
  part of the world, used until December 2026, named 7.2. That eleven then takes on the balance of the part of the world it plays in: where the side
  has lately needed more spinners there, or fewer, the least picked regular bowler of one kind makes way for the most picked of the other.
  So does the last eleven of a side that has just played, if it now plays in another part of the world.
* The batting order goes by each man's usual place, mostly where he went in last time.
* **Who bowls.** Each bowler has a share of the overs with the new, middle and old ball over the last 30 matches. Over by over a captain then chooses: a rule fitted on
  every over of past matches weighs who has overs or wickets behind him, how long he has bowled and who is batting (`models/intl/captain.py`).
* The Teams sheet plays every pair of the 11 sides on neutral ground; strength is not a sum of ratings.

## 8. Simulator and schedule

One engine, `docs/models/cricket/sim.js`, runs in the browser and in the build, so a published number and one you run yourself come from the same code. An innings ends all out, on a declaration, at the target or when time runs out.

Fixtures, squads and elevens are read from ESPN's feed. Each side gets its announced eleven once there is one, else the one it is expected to pick. A match in play keeps the view from before it. Sides without data are listed and not priced.

The scheduled refresh sets `INTL_TEST_ELO_BLEND=0.5`: each Test's two-way price is then blended with a results-only
Elo rating frozen at the build's data cut-off (`elo.json`). The two log-odds are averaged and the draw stays the
simulator's; `proj.elo_blend` keeps the simulator's own chances. Declared and scored in
`reports/cricket-test-books-2026-12-20.md`. The Match sheet shows the simulator alone.

## 9. How it did on matches it had not seen

The model was fitted at sixteen half-year cut-offs and forecast the matches that followed each, 2019 to 2026. The rules were written down and the model
frozen before the run, and it was run once (`reports/cricket-sized-declaration-2026-12-28.md`, `reports/cricket-sized-2026-12-29.md`). "Old" is the model published until then,
fitted on the same data. Batting orders, bowling plans and new men's roles came from earlier matches for both. The elevens are the ones that played.

| measure (lower is better) | on | old model | this model | difference, 95% interval |  |
|---|---|---|---|---|---|
| Log loss a delivery | 535,578 deliveries | 1.0351 | 1.0286 | -0.0065 [-0.0071, -0.0059] | better |
| Winner, decided matches | 260 matches | 0.610 | 0.600 | -0.010 [-0.026, +0.006] | no clear difference |
| Win, loss or draw, all matches | 299 matches | 0.911 | 0.899 | -0.012 [-0.029, +0.005] | no clear difference |
| Range quoted for the first innings, runs | 299 matches | 63.48 | 63.17 | -0.31 [-1.12, +0.54] | no clear difference |

* **Beside others.** On the 260 decided matches a coin loses 0.693 and a results-only Elo 0.588. The price as published, which takes half of Elo
  in every Test, loses 0.588 (old model, priced the same way: 0.592; difference -0.004 [-0.011, +0.004]).
* **Too sure or not sure enough?** The best stretch of its log-odds is 0.73 ± 0.12 (1 is right, below 1 is too sure); the old model's was 0.69 ± 0.11.
* **Beside Elo**, the weight that serves best is 0.26 ± 0.27 on the model and 0.57 ± 0.29 on Elo.
* **First innings.** 88.5% of 598 totals fell inside the quoted 5-95% range and 51.7% inside the 25-75% range. The mean forecast was 1.3 runs below the mean total.
* **Home sides** were given 54.1% and won 52.4% of 296.
* **Draws** were given 14.9% and came 13.0% of the time. Matches lasted 296 overs on average, simulated ones 304.

Favourites, decided matches:

| quoted | matches | said | won |
|---|---|---|---|
| 50-60% | 53 | 55.5% | 52.8% |
| 60-70% | 68 | 64.8% | 66.2% |
| 70-80% | 46 | 75.5% | 73.9% |
| 80-90% | 64 | 84.7% | 81.2% |
| 90-100% | 29 | 94.3% | 82.8% |

## 10. The simulator against the matches it was fitted on

In sample: a check that simulated cricket looks like cricket, not evidence of skill. 199 matches since 2022-01-01, 300 simulations each.

| quantity | real | simulated |
|---|---|---|
| First innings of the match: mean total | 325.5 | 332.0 |
| First innings of the match: SD of totals | 140.3 | 142.2 |
| First innings: wickets lost | 9.5 | 9.5 |
| First innings: all out (%) | 84.9 | 84.3 |
| First innings: overs | 91.9 | 94.7 |
| Side batting first wins (%) | 43.2 | 46.8 |
| Match runs | 1022.1 | 1035.8 |
| Match runs: SD | 259.7 | 277.0 |
| Second side's first innings: mean total | 316.3 | 312.8 |
| First innings: declared (%) | 15.1 | 15.5 |
| Draw (%) | 12.6 | 12.6 |
| Overs bowled in the match | 290.9 | 298.8 |
| Follow-on enforced (%) | 8.0 | 9.1 |
| Second-innings totals (third and fourth innings of the match) | 214.4 | 221.1 |

## 11. Tried and left out

Some fifty further terms were tried on held-out matches of 2015 to 2018 and left out, for want of a gain that held from year to year. The declaration lists them. Settings: half-life 9 years; every prior sized by marginal likelihood (static/priors_test.json).

## 12. Known weaknesses

* **Not shown to beat the market**, where few Tests have a price on file.
* **The surest favourites win less often than it says:** at 90% or more, 94.3% said and 82.8% won, on 29 matches.
* **Weather is in, but not shown to improve prices.** Measured rain separates draws from results; the forecast carries part of that. On 153 held-out Tests the build with the forecast is within noise of the build without weather, and 10 of the 17 draws went 350 overs or more, so they lost little time to rain.
* **The backtest knew who played.** A price before the elevens are named carries an error of selection that the figures above do not have.
* Afghanistan is missing from the data. Associates play few matches and lean on what their men start from.
* No ball tracking, fielding or captaincy beyond the choice of bowler.
* Day-night Tests are not told apart: a term for them did not help.
* Injuries, rest and retirements since a side last played are unknown until a squad is named.
