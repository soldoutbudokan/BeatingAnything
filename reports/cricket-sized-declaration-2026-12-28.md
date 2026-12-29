# The rebuilt cricket models against the published ones: declaration

December 28, 2026. Written before any delivery or match of 2019 to 2026 was scored under the rebuilt models.

## Why there is a new text

[cricket-fresh-eyes-declaration-2026-12-22.md](cricket-fresh-eyes-declaration-2026-12-22.md) declared, in part C, how repairs to the Test ball model would be
chosen on 2015 to 2018 and confirmed once on the sixteen half-year folds of 2019 to 2026. The design grew after that, and the same was wanted for ODIs (part D)
and the IPL. An amendment with those rules was drafted and never committed; it was lost with the machine it was on. This text replaces it. Its rules follow what
survived in the committed code (`models/intl/backtest/confirm.py`). It cannot be shown that they are word for word the rules of the lost draft.

**What has been seen.** Nothing in the repository or in the record of the earlier work says that a rebuilt model was scored on 2019 to 2026. Two things
qualify that. A reviewer rehearsed the pipeline on a copy, and whatever numbers it met are not on record. The *published* models' results on these
matches are known, and some faults that the rebuild repairs were found there: a bowler's role read from the match itself, day-night Tests, unrated bowlers.
So the matches are fresh for the size of the gain, not for every idea behind it.

## The models

| | New | Old |
|---|---|---|
| Tests (C) | `sized` in `backtest/variants.py` | the published fit of 20 December, refitted on the repaired data (`lab` base), shocks sized on 2015 to 2018 |
| ODIs (D) | `odi_sized` in `backtest/odi.py` | the same for ODIs (`odi_base`) |
| IPL (E) | `ipl/design.py` with `static/hyper_t20.json` | the published fit, with the match process as repaired on 22 December |

The size of every prior comes from deliveries before 2019. Terms are chosen on held-out 2015 to 2018: a term stays if it lowers the held-out log loss per delivery
summed over those seasons. The choice is still open: the earlier work found gaps in the ODI model (how a wicket's price moves through an innings, a stretch of a
batter's own score, bowlers who hardly bowl) and one in the T20 model, and the terms for them were lost. They are worked out again on 2015 to 2018 (the next section says what came of it), and the
design is frozen, by a commit of its settings and sizes, before the runs below. The runs refuse fits made with other settings or sizes.

**Frozen.** ODIs: December 29, 2026, with the commit that brings this paragraph; `odi_sized` with `static/priors_odi.json` as it stands there. One rehearsal came before it, on
the ODIs of 2018: 101 decided matches, two-way log loss 0.575 new and 0.601 old before the toss (new minus old -0.026, interval -0.049 to -0.004). The sizes had seen 2018, so this
flatters the new model a little. Both models are simulated 4,000 times a match. The IPL: December 29, 2026, with the commit that brings this sentence; `ipl/design.py` with
`static/hyper_t20.json` and `static/priors_t20.json`. Its rehearsal, the season of 2018: log loss a delivery -0.0089 (interval -0.0114 to -0.0063) new minus old; winners before the team news
0.713 and 0.714, with the toss known 0.710 and 0.725, on 57 matches that cannot tell them apart. Tests: the same
commit; `sized` with `static/priors_test.json`. Rehearsal: the Tests of 2018, of which 15 were decided; two-way log loss 0.632 new and 0.614 old, new minus old +0.018 (-0.044 to +0.075), which says
nothing either way. (The old model's swings were sized on 2015 to 2018, so its side of that rehearsal had seen the year too.) On the deliveries of 2015 to 2018 the new Test model lost less in every year: by 0.0063, 0.0069, 0.0086 and 0.0062.

Batting orders, bowling plans and new men's roles come from earlier matches, by the same rule for both models in Tests and ODIs. In the IPL each design has its
own rule for the side and its order, as each would be published.

## Before the freeze: what the first reviewers led to

Two fresh reviewers read the data and the designs on December 28, before anything of 2019 to 2026 was scored. No result of those years was looked at for what follows.

**Wrong inputs, corrected for both models.** The IPL build read ages, countries and playing roles from a file that nothing made, and went on without it: 98.6% of the
deliveries had no age, and overseas players without an international record in the archive passed for Indians. The overs a Test had room for were set, for a match that was
won, at ten more than it used; so with less than ten overs left the fourth innings had only draws in it. A side in the IPL lost its home ground in a season when other sides'
matches were moved there.

**Terms tried and left out.** On top of the finished fits, with everything else held, judged on the held-out deliveries of the next year
(log loss per 1,000 deliveries, new minus old, z by match; spreads of 0.03 and 0.10 were tried and the better one is shown):

| Term | ODIs 2015 to 2017 | Tests 2015 to 2018 |
|---|---|---|
| Bowlers by how much they bowl | +0.065 (2.0) | +0.027 (0.9) |
| A batter's own score, by innings | -0.057 (-2.2), the other spread +0.124 | -0.011 (-0.6) |
| His score from 80 to 99 | +0.012 (3.3) | +0.003 (1.4) |
| The same, first innings only | 0.000 (-0.1) | 0.000 (0.0) |
| His score from 30 to 39, first innings | +0.010 (2.2) | 0.000 (0.2) |
| Price of a wicket: innings by five overs by wickets | -0.005 (-0.3) | |
| First five overs, by year | -0.001 (-0.1) | |
| The bowler's overs so far | -0.018 (-0.8) | |
| Second innings, by what the toss winner chose | | +0.006 (0.8) |
| Third and fourth innings, the same | | +0.011 (0.9) |
| Day-night Tests, all and spin | | +0.001 (0.6) |
| Day-night Tests, by innings | | -0.001 (-0.9) |
| Day-night Tests, by the age of the ball | | 0.000 (0.3) |

In the T20 model (summed over 2015 to 2018, all T20s of the year after each cut-off, then the IPL season alone):

| Term | All T20s | IPL |
|---|---|---|
| Runs an over so far, by blocks of five overs, both innings | -0.255 (-6.5) | -0.005 (-0.1) |
| The same, first innings only, with one row a block of overs | -0.107 (-4.2) | +0.028 (0.5) |
| A batter's own score, by innings | -0.016 (-2.0) | -0.020 (-0.8), the other spread -0.056 (-1.2) |
| Bowlers by how much they bowl | -0.017 (-1.6) | +0.020 (0.7) |
| Price of a wicket: innings by five overs by wickets | +0.008 (1.6) | +0.013 (0.9) |
| The bowler's balls so far, by innings | -0.016 (-2.2) | +0.024 (1.1) |
| Internationals between associates, by innings | -0.004 (-0.6) | 0.000 |

How fast an innings has gone so far says something of T20s at large, in 2015 and 2018 and not in the two years between, and nothing of the IPL, whose matches are the ones this model
prices. It is left out, and is the first thing to look at again.

One of the terms for ODIs reaches z = -2.2, at one of its two spreads, and is worse at the other. Out of some fifty tries that is what chance gives, so none is taken. This stands in for the
terms that were lost: the designs of Tests and ODIs go into the runs without them.

## The runs, each made once

Differences are new minus old, paired by match, with 95% intervals from 10,000 resamples of matches.

**First rule (C-a, D-a, E-a): deliveries.** Log loss per held-out delivery: Tests and ODIs over the sixteen folds, the IPL over its eight seasons 2019 to 2026.

**Second rule (C-b, D-b, E-b): matches.** Any one of these stops the new model if its interval lies wholly above zero:

| Measure | Tests | ODIs | IPL |
|---|---|---|---|
| Two-way log loss of decided matches, simulator alone | yes | yes | before the team news, and with the toss known |
| Three-way log loss of all matches | yes | | |
| Loss of the range quoted for the first innings (5, 25, 50, 75 and 95% points) | yes | yes | with the toss known |

**Decision.** A new model replaces the old one if its difference in the first rule is below zero and nothing in the second stops it. It is called *better* only on a
measure whose interval lies wholly below zero. Each format is decided by itself.

**Context, which decides nothing.** The prices as published (half Elo in Tests, and in ODIs with an associate); Elo and a coin; weights beside Elo; prices after
the toss; draws; home sides; favourites; kinds of match; in the IPL the old design with its season corrections.

**Prices.** The rebuilt ODI model meets the closing odds once, after its sixteen folds, by rules N1 and N3 of the amendment of 28 December in
[cricket-odi-closing-odds-declaration-2026-12-21.md](cricket-odi-closing-odds-declaration-2026-12-21.md).

## Reviewers

Fresh reviewers look for faults before the runs and after them. A change they lead to is judged on 2015 to 2018, by the rule for terms above, except that a wrong
input is corrected whatever the scores say. After the runs, 2019 to 2026 is no longer fresh: a later change can be reported on those matches, labelled as a second
look, and never as confirmed by them.

### What two fresh reviewers said of the Test and IPL designs, 29 December, before either was scored on 2019 to 2026

None of it changes a design; both go into their runs as frozen on 29 December.

* **Tests, the fourth innings.** Simulated with what was known before 2018, the Tests of 2015 to 2018 end their fourth innings with all out 49% of the time (62% did), and the side
  batting first wins 59% of the decided ones (69% of 156 did). Eleven terms were tried on top of the fits of 2015 to 2018, at two spreads each: the innings by spin, the fourth innings by spin,
  by wickets, by overs gone, by phase, and by the last four or eight years. Every one but the last four years raises the held-out log loss, by 0.002 to 0.090 per 1,000 deliveries,
  and that one lowers it by 0.004 to 0.006 (z = -0.8 and -0.5). Earlier Tests do not have the gap either: the side batting first won 53%, 46%, 58% and 54% of the
  decided ones in 2001-05, 2006-08, 2009-11 and 2012-14. So 2015 to 2018 were far from usual, and nothing was found to take from them.
* **Tests, draws.** 22% simulated against 14% drawn in the same four years, and 20 to 30% in the periods before. It follows from the fourth innings, and is left alone with it.
* **IPL, the first-innings range.** It holds 93.8% where it says 90. The part of it that stands for what the fit does not know (`doubt`) is worked out over all T20s, the IPL being the part it knows best.
  Without that part altogether the range holds 91.1%, the loss of the range moves by -0.021 [-0.091, +0.059] a match on 2015 to 2018, and the winner's log loss
  by +0.003 [-0.001, +0.007]. No gain, so it stays.
* **IPL, a small look ahead, left in and stated.** A newcomer's listed role (batter, bowler, all-rounder) comes from today's player table. It enters the new design only, for men without T20 deliveries on record.

### Amendment of 29 December, after the IPL's run and before that of Tests: men and grounds drawn in

The rebuilt IPL model prices deliveries better than the published one and winners no better, and it is too sure of itself. Asked on the held-out IPL deliveries of 2015 to 2018, four fits,
by how much to multiply what it says of a man or a ground beyond the average of his kind, the answer is 0.85 ± 0.04 for batters, 0.77 ± 0.05 for bowlers and 0.81 ± 0.09 for grounds (standard errors between
matches), and below one for batters and bowlers in each of the four years. Its sizes come from all T20s, and the IPL's men are closer to one another than that. The same question of the frozen Test
design, on Tests of 2015 to 2018 between full members, gives 0.85 ± 0.03 for batters (0.89, 0.82, 0.85, 0.83 by year), 0.94 ± 0.03 for bowlers, 0.87 ± 0.10 for grounds. The ODI design is right as it is:
0.97 ± 0.03, 0.91 ± 0.05 and 0.97 ± 0.11 on 2015 to 2017.

So, by the rule for terms (judged on 2015 to 2018), `models/intl/narrow.py` draws in, on the saved fit:

* **IPL:** batters 0.85, bowlers 0.77, grounds 0.81, toward the average of the IPL's last two years. On 2015 to 2018 the held-out loss falls by 0.5 per 1,000 deliveries, that of winners by 0.0035
  [-0.0087, +0.0014] with the toss known and 0.0022 [-0.0076, +0.0029] before the news, and that of the first innings' range from 14.16 to 14.04. The sizes were read off the same four years, which flatters
  the deliveries. The IPL of 2019 to 2026 has been met once already, so what this does there is a second look.
* **Tests:** batters 0.85, toward the average of the full members' last two years. Bowlers and grounds stay: they are within two standard errors or so of one. The held-out loss falls by 0.17 per 1,000 deliveries.
  The fits themselves are the same as before. The rules of parts C-a and C-b stand and Tests of 2019 to 2026 have not been scored.

In-season corrections (`models/ipl/form.py`) were tried on the rebuilt IPL design first: a batter's own misses since the season began help on the deliveries of 2015 to 2018 (z = 2.2) and not on winners (+0.004 [-0.016, +0.025]),
so they are not used.

### Declared 29 December, after the fourth round of reviewers and before the runs: 2015 to 2017 fitted as well

The rebuilt designs had been simulated before 2019 on the matches of 2018 only (81 ODIs between full members, 47 Tests), too few to judge a change of prices on. So both are fitted on what was known before
2015, 2016 and 2017 too and simulated on the matches of those years. The sizes of the priors were chosen on all of 2015 to 2018, as before. Three questions:

* **ODIs between two full members: a quarter Elo?** The reviewer found -0.0128 [-0.026, +0.000] on 2018 with a weight of 0.25 on the log-odds. It is taken up if the difference before the toss is below zero on 2015 to
  2017, which nobody has looked at, and its 95% interval on 2015 to 2018 together lies wholly below zero. The weight stays 0.25: no other is tried for adoption. Elo's own settings were tuned on ODIs from 2008 to 2018, which
  flatters it a little.
* **Tests: the balance of spin and pace on prices.** The reviewer found more names right and no better price (2019 to 2026, 72 decided: +0.017 [-0.010, +0.047]). On 2015 to 2018, for sides back from a break: it stays unless
  the price is worse there with an interval wholly above zero.
* **Tests: favourites late in the match.** Given the lead after two innings, the favourite of 2019 to 2026 won less than the simulator said: a weight of -0.43 ± 0.14 on the pre-match log-odds beside the simulator's chance given the lead.
  Asked again on 2015 to 2018. Something is looked for only if the weight is below zero by two standard errors there.
* **Tests: what a known eleven is worth.** On 2019 to 2026 the known elevens forecast winners no better than the guessed ones ([report](cricket-two-ways-2026-12-29.md)); the results gave the step from one price to the other a weight of -0.17 ± 0.47.
  Both ways again on 2015 to 2018. If the weight is below one by two standard errors there, the differences between the men of a side are looked at; otherwise nothing is changed.

### Declared 29 December, after the fifth round of reviewers and before the runs

* **Tests: a side that has just played, but in another part of the world.** It is expected to keep its last eleven, whatever the pitches it flies to. The reviewer found the balance of spin and pace of the new region to name 0.35 ± 0.15 more of
  the eleven on 29 such sides of 2008 to 2018, and the number of spinners off by 0.28 in place of 1.10; for sides that stay in the region it names fewer. The rule is taken up for sides that change region if my own count agrees: more names and fewer
  spinners wrong on matches up to 2018. No size is chosen.
* **IPL: is the edge between two sides quoted too large?** The part of the log-odds that is the sides (not the toss) gets a weight of 0.38 ± 0.40 from the winners of 2015 to 2018 and 0.24 ± 0.32 from those of 2019 to 2026, which have been seen too often to adopt anything on. The
  same ball model rates the men of the other leagues, and nobody has scored it on their winners. So the Big Bash, the Pakistan, Caribbean and Bangladesh leagues of April 2015 to 2026 are priced with the elevens known and the toss not, each match by the last IPL
  fit made before it. Half the edge is taken up for the IPL if the weight of the sides there is below one by two standard errors, and half the edge beats the whole with a 95% interval wholly below zero. If the weight there is near one,
  the IPL's is taken for chance or for the way its sides are made, and nothing is changed.

## Round 6: the T20 captain and the two lead bowlers (declared 29 December, before the test)

A reviewer measured the simulator giving a side's two men of most usual overs 0.27 ± 0.05 of an over an innings too few on the IPL of 2015 to 2018.
Two candidates, each fitted season by season on what came before: (a) a term for being one of those two men, one a phase; (b) the captain's weights from
the IPL alone. A candidate goes in only if the choices of 2015 to 2018 cost less by more than two standard errors, taken by match, **and** the
one-step-ahead gap of the two men at least halves. If both pass, the one that costs least. Otherwise nothing changes. 2019 to 2026 is a second look.

## Round 7: ODI men and grounds drawn in a little (declared 29 December, before any simulation)

A reviewer applied `models/intl/narrow.py` to the saved ODI fits: batters 0.95, bowlers 0.90, grounds 0.90 lower the held-out loss of 2015 to 2018 by 0.087 per 1,000 deliveries (z = -3.25, 388 matches, all four years).
The amendment above had left the ODI design alone on three years. Prices decide: the matches of 2015 to 2018 are simulated again from the drawn-in fits, everything else the same, random numbers included. Those three sizes, no others, go in
only if the winners' log loss before the toss **and** the loss of the first innings' range are both no higher than today's. If either is higher, ODIs stay as they are.
2019 to 2026 has been scored and decides nothing.
