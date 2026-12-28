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
batter's own score, bowlers who hardly bowl) and one in the T20 model, and the terms for them were lost. They are worked out again on 2015 to 2018, and the
design is frozen, by a commit of its settings and sizes, before the runs below. The runs refuse fits made with other settings or sizes.

Batting orders, bowling plans and new men's roles come from earlier matches, by the same rule for both models in Tests and ODIs. In the IPL each design has its
own rule for the side and its order, as each would be published.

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
