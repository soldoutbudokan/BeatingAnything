# Test ball-by-ball projection model: method

This page explains every step that produces the numbers on the site, what the columns mean and where the model
is weak. It is written by the build, so the figures below are this build's.

The model extends the T20 (IPL) workbook's approach to five-day cricket: one model of what happens on a single
delivery, fitted on every delivery at once, then a simulator that plays those deliveries out as whole matches.

## How the price is made, and how it stands

* **The price.** One model gives the chance of each outcome of a single delivery (dot, runs, extras, wicket) from the
  batter, the bowler, the ground, the host country and season, the era and the match situation. A simulator plays
  those deliveries out ball by ball, 6,000 times per fixture, with declarations, the follow-on and the overs the
  weather leaves, plus random shocks for what the model cannot see (pitch, weather, form on the day). The share of
  simulated matches each side wins, or drawn, is the price. Lineups are the announced XI when ESPN has it, else the
  side's last XI in similar conditions adjusted to the announced squad.
* **Elo blend.** The scheduled refresh blends each Test's two-way price with a results-only Elo rating frozen at
  the build's data cut-off: half each on the log-odds, the draw kept from the simulator. On 297 held-out Tests from
  2019 (258 decided) it beat the simulator alone by 0.016 two-way [-0.031, -0.001] and was level with Elo (section 10).
* **Weather.** The time a Test has comes from the rain at the ground: the NOAA GFS forecast when the day is within 8 days, the ground's rain record for that time of year otherwise. On 480 Tests (2015 to 2026) the rain measured during the match sorts drawn Tests from decided ones (AUC 0.64, against 0.52 for the host-country curve it replaces). The forecast is weaker evidence, and on 153 held-out Tests the build with the forecast is not clearly different from the build without weather: two-way +0.005 [-0.001, +0.012], three-way +0.002 [-0.011, +0.015] (section 6).
* **Walk-forward result.** On 153 Tests the model had not seen (136 decided, 2023 to 2026), its two-way log loss is
  0.626, against 0.607 for a results-only Elo and 0.693 for a coin. It is behind Elo by +0.019 [-0.022, +0.061] (95% interval;
  not a clear difference); against the coin it is -0.067 [-0.159, +0.032], also not a clear difference. The model published before this build scored 0.706 on the same matches.
* Against market prices it has not been shown to be better or worse: 44 priced Tests cannot separate the model, Elo and the market (section 12).
* **A simulator fault was found and fixed** (section 11): bowlers without a rating bowled almost no dot balls.
* **Tested and rejected** (section 13): shorter memories, break terms, team offsets and a home-edge walk. None
  improved held-out results by more than noise.
* **Known weaknesses** (section 15): the home edge is too large on held-out matches, draws are priced below the market
  on recent Tests, the weather input is not shown to improve prices, and the backtest knew the XIs that played.

## 1. Data

* Every men's Test on cricsheet.org with ball-by-ball data: 907 matches from 2001-12-19 to
  2026-12-09, 1,746,045 deliveries in the fit.
  Cricsheet withholds Afghanistan's matches, so Afghanistan cannot be rated or simulated.
* One row per delivery with the state before it: innings, over, wickets, score, lead, target, overs bowled in the match so far, striker,
  non-striker, bowler, balls the striker has faced, overs the bowler has bowled in the innings, outcome, extras and dismissal.
* Grounds are merged across spellings and renamings and mapped to a host country. Batting hand and bowling type come
  from the T20 workbook's curated file, then cricketdata's player table. Bowlers with no label are classed pace or
  spin by a classifier on how their deliveries behave and flagged as inferred.
* Upcoming fixtures and announced XIs come from ESPN's public cricket scoreboard API (section 9).

## 2. Outcome classes

Each delivery is one of 11 classes: wide, no-ball, bye or leg-bye, bowler wicket (bowled, caught, lbw, stumped, hit
wicket), run out, and bat runs 0, 1, 2, 3, 4, 6 (fives count as fours). How many runs a wide, no-ball, bye or run
out is worth, and which batter a run out removes, come from small tables of recent Tests.

## 3. The probability model (one model, fitted jointly)

The chance of each class is a softmax over 11 logits (the dot ball is the reference). Each logit is a **sum of
additive terms**, all estimated together in one penalised multinomial logistic regression:

| term | what it captures |
|---|---|
| innings (1-4) x over bucket, innings x ball phase x wickets, innings x over bucket x wickets | match situation: new ball, old ball, second new ball, top order or tail, in each innings of the match |
| overs already bowled in the match; the same x spin | **pitch wear**: batting changes as the surface ages, and spin gains more than pace |
| first innings: runs on the board x wickets; second innings: lead x wickets | **position**: sides bat differently at 450 for 3 than at 150 for 3 |
| third innings: lead x wickets | setting a target, including the push before a declaration |
| fourth innings: runs needed x wickets; runs needed per over left x overs left | **the chase or the block**: going for a target, or batting out time |
| pace / spin x overs the bowler has already bowled in the innings | **spell length** |
| a recognised batter with 7, 8 or 9 wickets down | batting with the tail |
| phase x balls-faced bucket | the **settling curve**: a new batter scores slower and gets out more |
| bowling type; type x phase; type x left-handed batter | pace against spin overall and by phase, and the hand match-up |
| calendar year; year x phase; year x spin | the **era**: how the game as a whole has moved (more attacking batting, shorter matches). A random walk: each year is tied to the one before |
| host country; country x spin; country x phase | the **conditions** of a country: its pitches, its ball, its climate |
| host country x season; the same x spin | how a country's conditions drift. A random walk from that country's previous season |
| ground; ground x third and fourth innings; ground x spin | ground effects on top of the country, late in the match, and for spin |
| batting side at home; bowling side at home; each x spin | **home advantage** (a neutral ground is the reference) |
| batter: overall, v the new ball, v the old ball, v spin, first 30 balls, away from home; v each of six bowling types | batter skill and its splits. The by-type split is shrunk hardest |
| bowler: overall, new ball, old ball, v left-handers, away from home | bowler skill and its splits |
| batter role, role x experience, age, team, other-format record; the same for bowlers | the **prior** a small sample shrinks toward |

Phases are the new ball (the ball's first 20 overs), middle (21-55) and old ball (56-80); the second new ball at 80 overs starts the cycle again.

Because batter, bowler, ground, country, season and era terms are fitted at the same time, each is measured net of
the others. A batter's rating is adjusted for the bowlers he faced, where he faced them and when.

**Shrinkage.** Every term carries a ridge penalty. A player with few balls is pulled toward players like him: the
same batting role (from his batting position) or bowling role (pace or spin, by workload), the same experience, the
same age band and the same national side. The team term matters in internationals: an unknown Australian is a
better bet than an unknown player from a side that loses more. A player new to Tests also inherits a prior from his ODI record.

**Nothing looks ahead.** Role, experience, age and team are measured as of each delivery (role from the innings he
has played so far, experience from the balls he has faced or bowled so far). The holdout therefore never sees a
player's future, and "inexperienced" is not defined by players who failed and were dropped.

**Recency.** Each delivery is weighted by 0.5^(age / 14 years).

**Inactivity.** A player with no international in either format for over a year has his individual rating decayed
toward his prior by exp(-(gap - 1) / 2), gap in years.

**Uncertainty.** A diagonal Laplace approximation gives a posterior SD for every coefficient. The ± on a player's
rating redraws his own coefficients from it. It ignores the other terms, so it is somewhat too small.

## 4. How the settings were chosen

Two walk-forward folds: train on everything before a cut-off, score per-ball log loss on the window after it
(2024-07-01 to 2025-06-28: 82,621 balls, 51 matches; 2025-07-01 to 2026-12-09: 97,797 balls, 55 matches). An unseen
season takes its country's latest training season, which is what a projection does. Each variant is compared with
the base ball by ball, with a standard error clustered by match. This is a check of fit quality, not a betting
backtest. Settings are now judged on match outcomes in the walk-forward backtest (section 11).

| variant | half-life | log loss | v base | SE | verdict |
|---|---|---|---|---|---|
| base | 6 | 1.09787 | | | |
| no player terms | 6 | 1.10071 | +0.00284 | 0.00048 | worse |
| half-life 9 | 9 | 1.09767 | -0.00020 | 0.00006 | better |
| half-life 14 | 14 | 1.09760 | -0.00027 | 0.00011 | better |
| season walk tighter | 6 | 1.09687 | -0.00100 | 0.00019 | better |
| no other-format prior | 6 | 1.09800 | +0.00013 | 0.00019 | no clear difference |
| team prior tighter | 6 | 1.09773 | -0.00014 | 0.00004 | better |
| venue tighter | 6 | 1.09792 | +0.00005 | 0.00007 | no clear difference |
| match-state tighter | 6 | 1.09790 | +0.00003 | 0.00006 | no clear difference |
| match-state looser | 6 | 1.09785 | -0.00002 | 0.00004 | no clear difference |
| round 2: combined | 14 | 1.09660 | -0.00127 | 0.00024 | better |
| round 2: combined, season walk 3000 (adopted) | 14 | 1.09639 | -0.00148 | 0.00033 | better |

Adopted: half-life 14 years; penalties bat 40, bat_split 100, bat_type 150, bowl 100, bowl_split 100, cell 30, comp 5, cov 2, cs 200, gs 20, l0 1, rw 3000, sit 3, team 30, venue 300, venue2 600, xf 2.

On the holdout the adopted model scores 1.0912 nats per ball against 1.1130 for outcome
frequencies alone. It expected 267.9 runs and 9.09 wickets per innings; the innings
produced 269.1 and 8.84.

## 5. Conditions the model cannot see

Both sides of a match share a pitch and weather. The model measures that as the covariance between the two sides'
residual runs and wickets (actual minus expected, summed over each innings), on recent matches between full members.
It becomes a match-level shock on two axes of the logits, scoring shots and wickets, drawn once per simulated match
and applied to every ball. What is left of an innings' residual variance after sampling noise and the shared part
becomes an innings-level shock. The sizes come from held-out matches: each walk-forward fold's residuals on the six months after its cut-off, pooled over the eight folds, which also adds a shock per batting side. In-sample sizes were smaller (fitted ground and season terms absorb part of a match's conditions) and made the model too sure. This build:

* Match shock, scoring axis (SD, log-odds): 0.095 (about +0.21 runs per over)
* Match shock, wicket axis (SD, log-odds): 0.123 (wicket rate x 1.13 at +1 SD)
* Batting-side shock, scoring axis (SD): 0.093
* Batting-side shock, wicket axis (SD): 0.225 (wicket rate x 1.25 at +1 SD)
* Innings shock, scoring axis (SD): 0.172
* Innings shock, wicket axis (SD): 0.022
* In-sample estimate, no side shock (match scoring / match wicket / innings scoring / innings wicket SD): 0.053 / 0.023 / 0.137 / 0.076 from 1088 innings since 2019 (not used)

**Home advantage.** Tests are almost never played on neutral ground, so a batting-at-home and a bowling-at-home term cannot be told apart from the overall level. The model carries one signed home edge instead (plus its spin part): it helps the home side with bat and ball by the same amount on the logit scale, and a neutral ground sits half-way. Each player also has his own shrunk away-from-home split.
India, England, Australia, New Zealand against each other in average conditions, 3,000 simulated matches a pairing and setting: the same two XIs with one side at home, on neutral ground, and away.

* Win probability at home / neutral / away: 49.0% / 41.8% / 35.3%
* Total batting first at home / neutral / away: 350 / 333 / 321
* Draw at home or away / neutral: 15.7% / 16.3%

**Pitch dial.** The simulator's pitch options move along those axes: *flat* is one match SD easier to score on and
harder to take wickets on, *hard to bat on* the reverse, *green seamer* adds the pace-wicket gap between the most
seam-friendly fifth of grounds and the average, *dry, turning* the same for spin. These are scenario
dials, not forecasts for a match.

## 6. Time, declarations and the follow-on

A Test is a race against time, and cricsheet does not say which ball was bowled on which day. The model therefore
works in overs.

* **Overs available.** A drawn Test shows how many overs the match had room for; a Test with a result only shows
  that it had at least that many. A Kaplan-Meier estimate by host country (shrunk toward the pooled curve) turns
  that into a distribution of overs available, which carries the country's weather and over rates. Each simulated
  match draws from it and is drawn when the overs run out. For a scheduled fixture the weather at the ground replaces this curve (next point); the curve remains for a custom match. The **time** dial replaces the draw with a full 450
  overs, or removes half a day, a day or two days.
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
* **Declarations.** A logistic model on over-end states of the first three innings: runs or lead, wickets, overs
  left and, in the third innings, the runs per over the target would ask.
* **Follow-on.** A logistic model on the lead, the overs the bowlers have just bowled and the time left.
* **Bowling.** No fixed schedule exists in a Test. Each bowler has a share of the side's overs with the new, middle
  and old ball. Two bowlers operate at a time, one from each end; a spell ends with a chance that depends on its
  length and on pace or spin, and the next bowler is drawn by share. The second new ball at 80 overs resets both
  ends. Spell length feeds back into the per-ball model.

* Innings 1: declared / all innings since 2010: 126 / 690 (model expects 126.4)
* Innings 2: declared / all innings since 2010: 70 / 687 (model expects 74.7)
* Innings 3: declared / all innings since 2010: 205 / 680 (model expects 205.4)
* Follow-on enforced when available (since 2010): 63 of 132
* Mean spell, pace / spin (overs): 4.3 / 6.3

## 7. Player ratings ("true" stats)

Ratings are stated in **reference conditions**: every delivery between full members since 2022-01-01 is
re-evaluated with the player swapped in (as batter or bowler), keeping the real opponent, ground, era and match
state, and the model's probabilities are averaged. That gives context-neutral, opposition-adjusted rates.

* Batters: `avg` (runs per dismissal), `sr` (runs per 100 balls), balls per dismissal, boundary and dot rates.
  Bowlers: `avg` (runs per wicket), `econ`, balls per wicket.
* **Value** is runs against the average player on the same deliveries, with a dismissal priced in runs:
  the reference runs per wicket.
* Splits: *all* uses the player's own recency-weighted mix of phases; phase columns use every reference delivery of
  that phase; pace / spin, right / left-hander and home / away restrict to those deliveries.

## 8. Teams

* The default XI is a side's most recent XI. Sides pick differently by conditions, so each also carries its most
  recent XI in Asia, in SENA-type conditions and elsewhere, used for fixtures there when it is under two years old.
  The batting order is each player's mean order of appearance over his last ten innings.
* Bowling shares are each bowler's share of the side's overs by ball phase over its last 30 matches, weighted to the recent ones.
* Team strength is not a sum of player ratings: the Teams sheet plays every pair of the 11 sides on neutral
  ground.

## 9. Simulator

One engine, `docs/models/cricket/sim.js`, runs in the browser and in the build (under node), so a published number
and a number you re-run come from the same code. Ball by ball: the class probabilities are the softmax of the sum of
the tables above for the current striker, bowler, over, wickets and match state, plus the match, batting-side and innings shocks
and any dials. Strikers rotate on odd runs and at the end of each over; a wicket brings in the next batter.
An innings ends all out, on a declaration, when the target is reached or when time runs out; the follow-on, innings victories, ties and draws follow the laws.

Outputs: win, draw and tie probabilities, first-innings totals and lead, second-innings totals, match runs, overs and the day the match ends, fall of the first wicket, fours and sixes, and for every player the distribution of
runs, boundaries, wickets and runs conceded, plus the chance of being his side's top scorer or top wicket-taker in
its first innings.

## 10. Schedule

Fixtures are read from ESPN's cricket scoreboard API: series are found by scanning the calendar ahead, then each
match is read from its series. A fixture is mapped to the model's sides and ground (by name, then by city), the home
side is the one whose country hosts, and each side gets the announced XI once ESPN has it (within three days of the
start) or its most recent XI in comparable conditions. Each fixture is simulated before play; a match in progress
keeps its pre-match view. Sides without data are listed and not simulated.

The scheduled refresh sets `INTL_TEST_ELO_BLEND=0.5`: each Test's two-way price is then blended with a results-only
Elo rating frozen at the build's data cut-off (`elo.json`). The two log-odds are averaged and the draw stays the
simulator's; `proj.elo_blend` keeps the simulator's own chances. Declared and scored in
`reports/cricket-test-books-2026-12-20.md`. The Match sheet shows the simulator alone.

## 11. Walk-forward backtest

Walk-forward backtest: each fold is fitted on data before its cut-off and scores the Tests in the six months after it. Shock sizes for a fold come from the other folds' held-out matches (strict: earlier folds only). The XIs are the ones that played. Written by models/intl/backtest/snapshot.py from the backtest cache.

| forecaster | two-way log loss | rescaled | best scale | three-way log loss | favourite said / won % | draw said / was % |
|---|---|---|---|---|---|---|
| Model as published (walk-forward) | 0.626 | 0.625 | 0.68 | 0.883 | 71.5 / 69.9 | 12.0 / 11.1 |
| Same, shocks sized on earlier folds only | 0.626 | 0.624 | 0.66 | 0.886 | 72.2 / 69.1 | 11.3 / 11.1 |
| Model before this build (published until December 2026) | 0.706 | 0.636 | 0.41 | 1.016 | 75.5 / 64.0 | 5.4 / 11.1 |
| Elo (results only) | 0.607 | 0.607 | 0.73 |  | 72.8 / 69.1 |  |
| Elo frozen at each cut-off | 0.602 | 0.606 | 0.76 |  | 72.4 / 70.6 |  |
| Coin (50/50) | 0.693 |  |  |  |  |  |

Two-way log loss scores the winner of decided matches (a coin scores 0.693; lower is better). "Rescaled" applies a
log-odds scale fitted on the other folds; a best scale below 1 means the forecasts are too sure. Paired differences
(mean over the same matches, 95% bootstrap interval; negative favours the published model):

* Against Elo (results only), two-way: +0.019 [-0.022, +0.061]
* Against Coin (50/50), two-way: -0.067 [-0.159, +0.032]
* Against Same, shocks sized on earlier folds only, two-way: +0.000 [-0.007, +0.007]
* Against Same, shocks sized on earlier folds only, three-way: -0.003 [-0.014, +0.008]
* Against Model before this build (published until December 2026), two-way: -0.080 [-0.135, -0.027]
* Against Model before this build (published until December 2026), three-way: -0.133 [-0.240, -0.045]

Favourites by quoted chance, decided matches:

| quoted | matches | model said | won | Elo matches | Elo said | won |
|---|---|---|---|---|---|---|
| 50-60% | 40 | 55.5% | 65.0% | 29 | 55.4% | 62.1% |
| 60-70% | 23 | 65.2% | 56.5% | 30 | 65.2% | 53.3% |
| 70-80% | 29 | 75.4% | 79.3% | 32 | 75.3% | 71.9% |
| 80-90% | 34 | 84.4% | 73.5% | 32 | 84.6% | 84.4% |
| 90-100% | 10 | 94.7% | 80.0% | 13 | 93.4% | 76.9% |

Draws by quarter of the quoted draw chance:

| group | matches | said | drawn |
|---|---|---|---|
| all | 153 | 12.0% | 11.1% |
| quarter 1 by quoted draw chance | 36 | 4.7% | 2.8% |
| quarter 2 by quoted draw chance | 40 | 8.5% | 7.5% |
| quarter 3 by quoted draw chance | 38 | 12.3% | 7.9% |
| quarter 4 by quoted draw chance | 39 | 22.2% | 25.6% |

* Home sides were quoted 54.1% to win and won 51.7% (151 matches): the home edge is too large out of sample.
* First-innings totals: 90.8% fell inside the simulated 5-95% range and 54.2% inside the 25-75% range
  (306 innings); mean forecast minus actual +4.4 runs.
* Match length: 286 overs and 1,017 runs simulated per match against 284 and 1,017.
* With shock sizes from earlier folds only (no later fold used): +0.000 [-0.007, +0.007] against the leave-one-fold-out sizes.

**The simulator fault that was found and fixed.** A bowler the model had no rating for (a debutant, or a part-timer
who had never bowled in a Test) was given the fit's "type unknown" bowling term. In the fit that term belongs to a
handful of bowlers whose type is not recorded and sits near zero, while every real bowling type is about -1 on
every outcome against the dot ball. Such bowlers therefore bowled almost no dot balls: on held-out deliveries they
conceded 1.6 times the model's runs and took 2.5 times its wickets. In the backtest, simulated Tests were too short
(256 overs against 284 actual) and drew too rarely (5.4% quoted, 11.1% drawn). An unrated bowler now bowls as the average real type of
his group (pace or spin, weighted by how often each type bowled in the last four years), or as his own known type
when the exports hold it. With the fix and held-out shocks, simulated Tests last 286 overs.

**Shock sizes are now held out.** The shocks were sized in sample, where the fitted ground and season terms soak up
part of each match's conditions, which made the forecasts too sure. They are now sized on the held-out matches of the
eight folds (153 Tests, 2023-01-02 to 2026-11-27), with a new shock per batting side. In the
backtest each fold uses sizes from the other seven folds only.

**Debutant prior.** A batter without a rating starts from the average of real debutants' age and other-format
record, not from the "age unknown" level, which overstated a newcomer's chance of getting out by about 15%. It
passed its own test on debutants' innings. On match outcomes it makes no clear difference: against the same build
without it, two-way +0.004 [-0.004, +0.012], three-way +0.004 [-0.010, +0.017] (the backtest's paired test; positive is worse). The
prior is not used for bowlers, where it failed its test.

## 12. Against the market

Prices exist for 44 of the backtest Tests (36 decided), all from mid-2025 on: Kalshi, Polymarket,
Pinnacle and Betfair, combined as the median of the sources. The model's forecasts are the walk-forward ones above. Two-way
log loss on decided matches; "minus market" is the mean difference from the consensus with a 95% interval (negative
would favour the model):

| price | forecaster | matches | log loss | minus market [95%] |
|---|---|---|---|---|
| close | Market (consensus) | 34 | 0.677 |  |
| close | Model as published | 34 | 0.713 | +0.036 [-0.053, +0.131] |
| close | Elo | 34 | 0.664 | -0.013 [-0.079, +0.062] |
| h24 | Market (consensus) | 31 | 0.675 |  |
| h24 | Model as published | 31 | 0.692 | +0.017 [-0.088, +0.134] |
| h24 | Elo | 31 | 0.654 | -0.021 [-0.088, +0.058] |

* **The model has not been shown to beat the market**, and it has not been shown to lose to it. Every interval is about
  0.2 wide and includes zero. The same holds for Elo.
* 44 priced Tests cannot separate the model, Elo and the market. At the model's present disagreement with the market a
  difference of 0.13 in log loss is the smallest these Tests would find (80% power); about 300 priced Tests would find 0.05.
* Calibration slope on the closing prices (1 is calibrated, below 1 too sure): model 0.31 (SE 0.29), market 0.42 (SE 0.34).
  The model was too sure on these matches, by more than two standard errors. The market's slope is within two standard errors of 1.
* Betting the model's disagreements 24 hours out (edge above 3 points, flat stakes, costs included): 34 bets, return
  +36% [-17%, +97%]. Closing-line value of the same bets -4.0%
  [-8.5%, +0.3%]: the prices did not move toward the model.
* The backtest's forecasts use the XIs that played, which the market only learns at the toss. That favours the model
  against prices taken 24 hours out.

## 13. What was tested and rejected

Each change was scored on the same held-out Tests (two-way log loss against the model it was added to, 95% interval;
positive is worse) or, where marked, on a per-ball outcome screen of three folds. None was adopted.

| change | held-out result | verdict |
|---|---|---|
| Half-life 8 years instead of 14 | +0.008 [+0.001, +0.014] | worse |
| Half-life 5 years, penalties rescaled | screen: gap MSE -0.0012 (SE 0.0037) | no clear difference; not simulated |
| Half-life 3 years, penalties rescaled | screen: gap MSE +0.0024 (SE 0.0066) | worse on the screen |
| Second, 3-year memory for players | +0.008 [-0.004, +0.019] | no gain |
| Break steps: England batting from June 2022, Pakistan pitches from October 2024 | +0.020 [-0.001, +0.041] | worse |
| Home edge on a yearly random walk | screen: gap MSE +0.0035 (SE 0.0100) | worse on the screen |
| Heavy-tailed (Huber) season walk | screen: gap MSE +0.0003 (SE 0.0020) | no gain |
| Team-by-year walk in the fit | screen: gap MSE +0.0017 (SE 0.0047) | no gain |
| Team offsets from recent residuals, plus a home-edge scale | -0.019 [-0.048, +0.008] | gain inside noise; not adopted |
| Home-edge scale alone | -0.008 [-0.021, +0.004] | gain inside noise; not adopted |
| Run and wicket offsets by wickets fallen | +0.006 [+0.000, +0.012]; three-way +0.012 [+0.003, +0.023] | worse; removed |

The per-ball log loss that chose the original settings barely depends on who is playing, and several of these
changes improved it while making match forecasts no better or worse. Settings are now judged on match outcomes.

## 14. Simulator replay (in sample)

In sample. Each match is re-simulated with the real XIs, batting order of appearance, each bowler's real share of the bowling by phase, the ground and the side that batted first. The ratings were fitted on these same matches, so this checks that the simulator turns per-ball probabilities into realistic matches. It is not evidence of predictive skill, and the win-probability table flatters the model for the same reason.

197 matches since 2022-01-01, 300 simulations each:

| quantity | real | simulated |
|---|---|---|
| First innings of the match: mean total | 325.0 | 335.0 |
| First innings of the match: SD of totals | 140.9 | 152.9 |
| First innings: wickets lost | 9.5 | 9.2 |
| First innings: all out (%) | 84.8 | 80.2 |
| First innings: overs | 91.7 | 93.9 |
| Side batting first wins (%) | 42.6 | 44.6 |
| Match runs | 1019.6 | 1021.0 |
| Match runs: SD | 259.7 | 284.5 |
| Second side's first innings: mean total | 316.8 | 315.5 |
| First innings: declared (%) | 15.2 | 19.6 |
| Draw (%) | 12.7 | 13.5 |
| Overs bowled in the match | 290.1 | 290.3 |
| Follow-on enforced (%) | 8.1 | 10.7 |
| Second-innings totals (third and fourth innings of the match) | 213.3 | 214.0 |

Pre-match win probability of the side batting first, in fifths:

| model said | matches | mean prediction | won |
|---|---|---|---|
| 3-22% | 40 | 15% | 15% |
| 23-37% | 40 | 30% | 18% |
| 37-51% | 38 | 44% | 45% |
| 51-67% | 39 | 58% | 54% |
| 68-92% | 40 | 76% | 82% |

## 15. Known weaknesses

* **The home edge is too large on held-out matches.** Home sides were quoted 54.1% to win and won 51.7% of 151 walk-forward Tests. The edge is one fixed term fitted over 14 years of data; the raw edge has fallen since 2023. A walk on the edge and a scale on it were tested and did not help beyond noise (section 13).
* **Draws are underpriced against the market on recent Tests.** On 36 priced Tests (2025-26) the model quoted draws at 9.4%, the market at 15.7%; 19.4% were drawn. Over all 153 walk-forward Tests the model's draw rate matches the outcome (section 11).
* **Weather is in, but not shown to improve prices.** Measured rain separates draws from results; the forecast carries part of that. On 153 held-out Tests the build with the forecast is within noise of the build without weather, and 10 of the 17 draws went 350 overs or more, so they lost little time to rain.
* **The backtest knew the XIs.** Walk-forward forecasts use the XIs that played. Published forecasts before the toss use the announced squad or the last XI, so they carry selection error the backtest did not.
* **Not shown to beat the market or Elo.** The model is behind a results-only Elo on held-out Tests (not a clear difference) and level with the market within very wide intervals.
* Afghanistan is missing from the data. Associates play few matches and lean on their priors.
* No ball tracking: "expected" means expected given the situation, opposition, ground and era, not line and length.
* Fielding, keeping and captaincy are not modelled separately.
* Day-night Tests are not flagged in the data and are treated like any other.
* The time model is in overs, not clock time: no sessions, no bad light, no new-day effect. A captain is taken to know how many overs the match has left.
* Bowling changes follow shares and spell lengths, not the match: a captain does not turn to his best bowler when a stand builds. Batting orders do not flex (no nightwatchman).
* Default XIs are the last XI a side picked. Injuries, rest and retirements since then are not known until an
  announced XI arrives.
* A player's rating in a format rests on that format alone plus a prior from his ODI record. T20 form is not used.
* The season and year environments are frozen at their latest values for projections.
* Uncertainty bands understate the true uncertainty.
