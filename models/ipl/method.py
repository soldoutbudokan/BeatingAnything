"""The method page of the IPL model with sized priors (docs/models/ipl/data/method.md), written from the build's own numbers and from the confirmation on
the seasons 2019 to 2026 (data/backtest/ipl/sized.json).

    python -m models.ipl.method
"""
# %% imports
import json
import pickle

import pandas as pd

from models.intl.method_sized import REPORT, drawn_in, gap, pct, table, verdicts, word
from models.intl.terms import swing_rows, term_rows
from models.ipl.config import EXPORT, PROC, ROOT

SIZED = ROOT / "data" / "backtest" / "ipl" / "sized.json"
WORDS = dict(over="over", late="second innings", signed="", early="powerplay", late_phase="death overs", early_bf=10)
LEAGUE = {"comp": ("league", "**the league**: its standard of play, its grounds"), "comp_ph": ("league x phase", ""), "cs": ("league x season", "how a league's scoring drifts; a walk"),
          "cs_ph": ("league x season x phase", "a walk"), "cs_spin": ("league x season x spin", "a walk"), "venue": ("ground", "on top of its league"), "venue_i2": ("ground x second innings", "chasing and dew"),
          "spin_ov": ("spin x block of two overs", ""), "chase_hi": ("the same from 20 and from 24 an over", "hopeless chases"), "twelve": ("matches with an Impact Player, by phase", "what twelve men a side change"),
          "ha": ("side batting at home; side bowling at home", "**home advantage**"),
          "bat_tier": ("the leagues a batter has played in", "men of a league start from each other's average"), "bat_exp": ("experience in T20s x role", ""), "bowl_tier": ("the leagues a bowler has played in", "")}


# %% what the confirmation said
def shaped(S):
    """The IPL's results under the names method_sized.verdicts goes by."""
    M = S["matches"]
    return {"balls": S["balls"], "matches": {"two_way": M["post_toss"], "first_innings": M["first_innings"]}}


def again(S):
    """What has to be said if the numbers are not those of the first run."""
    if not S.get("earlier"):
        return ", and it was run once"
    return """. **The numbers below are a second look, not that run.** The first run said to put the model in, but it was too sure of itself, so men and grounds were drawn
together by amounts read off 2015 to 2018 and a side's
first match of a season is forecast with the men it picked most in the last one. The same seasons were scored again. They describe this model and do not confirm it"""


def evidence(S, no):
    M, C = S["matches"], S["context"]
    t, p, n = C["post_toss"], C["pre_news"], M["pre_news"]
    f = C["first_innings"]["new"]
    fav = table(("quoted", "matches", "said", "won"), [(r["bin"], r["n"], pct(r["said"]), pct(r["won"])) for r in t["favourites"] if r["n"]])
    row = lambda name, c: (name, c["matches"], *(f"{c[k]:.4f}" for k in ("new", "old", "old_with_season_corrections", "elo", "coin")))
    return f"""## {no}. How it did on seasons it had not seen

The model was fitted before each season from 2019 to 2026, on what had been bowled by then, and forecast that season's matches. The rules were written down and the model frozen before the
run{again(S)} (`reports/cricket-sized-declaration-2026-12-28.md`, `{REPORT}`). "Old" is the model published until then, fitted on the same deliveries. Below, the winner
is priced with the toss and the elevens known.

{verdicts(shaped(S))}

Winners, log loss (lower is better):

{table(("what is known", "matches", "this model", "old model", "old, corrected in season", "Elo", "coin"), [row("before the team news", p), row("toss and elevens", t)])}

* **Before the team news** this model minus the old one is {gap(n['new_minus_old'], 4)}: {word(n['new_minus_old'])}.
* **Against a coin**, with the toss known, it is {gap(t['new_minus']['coin'], 4)}: {word(t['new_minus']['coin'])}. IPL sides are close to one another, and one match says little.
* **First innings.** The mean forecast was {abs(f['bias']):.1f} runs {'above' if f['bias'] > 0 else 'below'} the mean total; its typical error is {f['rmse']:.0f} runs.

Favourites, with the toss known:

{fav}
"""


# %% the page
def page(MD, m, n_balls, dg, S):
    lam, pri = MD["lam"], MD["priors"]
    rows, nothing = term_rows(MD["blocks"], pri, WORDS, LEAGUE)
    free = lambda r: r[2:] if len(set(r[2:])) > 1 else ("", "", "not limited")
    t = S["context"]["post_toss"]
    rp, last = dg["replay"], int(m.loc[m["comp"] == "IPL", "date"].dt.year.max())
    return f"""# IPL ball-by-ball model: method

This page is written by the build, so its figures are this build's. It says how the numbers on the site are made, how the model did on matches it
had not seen, and where it is weak. Field names are in `schema.md`.

* **The price.** One model gives the chance of each outcome of a single delivery. A simulator plays those deliveries out as whole matches, thousands of times
  a fixture. The share of simulated matches a side wins is its price.
* **How it stands.** On {t['matches']} decided matches of 2019 to 2026 that it had not seen, with the toss known, its log loss is {t['new']:.3f}. The model it replaced has {t['old']:.3f}, a
  results-only Elo {t['elo']:.3f} and a coin 0.693 (section 9).
* **It has not been shown to beat the market.**

## 1. Data

* Every men's 20-over match on cricsheet.org with ball-by-ball data, all leagues and internationals: {len(m):,} matches, {n_balls:,} deliveries, {MD['n']:,} of them in the fit. Matches cut short are left out:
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

{table(("term", "what it is for", "wicket", "four", "six"), [(*r[:2], *(free(r) if r[2] and float(r[2].split(",")[0]) >= 0.3 else r[2:])) for r in rows])}
{f"{chr(10)}The data gave nothing to these, so they move no delivery: {'; '.join(nothing)}.{chr(10)}" if nothing else ''}
**How far to believe a small sample.** Each row of the table is taken as a draw from a normal distribution, with a full covariance over the ten log-odds, so a man's fours say something of
his sixes. The size of each distribution is the one that makes the deliveries before the IPL of 2019 most likely (`models/ipl/sizes.py`). No penalty was searched for on held-out matches.
{drawn_in(MD, "the average IPL man or ground of their kind")}
**Old deliveries fade**: a delivery's weight halves every {MD['half_life']:g} years.{f" Men change as well: each has a lasting level and one that drifts, and what is known of the second is worth 1/e as much {lam['fade']:g} years on." if 'fade' in lam else ''}

**Nothing of the match looks ahead.** Role, experience and age are those of the day of each delivery. The leagues a man has played in are counted to the day of the fit.

**Men without a T20 on record** start from the average man of their age new to the place. The player table's word for them (opener, all-rounder, bowler) says where they go in and how much they bowl. That table is today's, so in
the test of section 9 the word may rest on what a man did later. Such men hold 3% of the places.

## 4. What the model cannot see

Pitch, weather, dew, and a man's form on the day are unknown before a match. The simulator draws a swing for each, on every outcome at once. Their sizes come from the likelihood of whole
matches before 2019 (`models/intl/swings.py`). Standard deviations in log-odds:

{table(("who swings", "for how long", "wicket", "four", "six"), swing_rows(pri, lam))}

What the fit does not know of a match's setting, a side and a man is drawn on top.

**Dials.** Pitch (`flat`, `normal`, `slow_low`, `seaming`) and dew (`none`, `normal`, `heavy`) are scenarios, not forecasts: a standard deviation of a match either way, with the gap between the grounds
that help pace or spin most and the average ground, and for dew the spread between the two innings of a match.

## 5. Player ratings

Every IPL delivery of {last - 2} to {last} is worked out again with the player put in as batter or bowler, against the real opponent and in the real situation, and the chances are averaged. That gives rates free of context.

* `sr` runs per 100 balls, `avg` runs a dismissal, `econ` runs an over, `out_pct` and `wkt_pct` dismissals and wickets per 100 balls.
* **Run value** (`rv100`, `rv_over`): runs, with a dismissal priced by what a wicket costs in that situation. Losing one in the third over costs far more than in the nineteenth. `vs_avg` is the same against the average IPL player on the same deliveries.
* `obs_*` is what he actually did since {last - 2}, beside what an average player would have done on those deliveries. No shrinkage.
* `wpa` is win probability added, from a separate model of the match state.
* The ± comes from the curvature of the fit at that man's own rows and is somewhat too small. Ratings of men who have not played for over a year fade toward what they started from.

**Value above replacement (VARP).** His run value less that of a fringe IPL player of his role, times the balls he faces or the overs he bowls a match. `varp_wp` turns runs into win probability by
the slope the simulator gives between even sides. A side's strength is not a sum of these: it comes from simulating the twelve.

## 6. Grounds, leagues, seasons

* Ground multipliers are the model's ground terms on IPL deliveries, against an average ground.
* League strength is the average batter and bowler of each league since {last - 3}, worked out in IPL conditions.
* The season to come is played at the level of IPL {last}, the last one in the data.

## 7. Sides

* The squads are those of IPL {last}. Trades, retentions and the next auction are not in the model.
* The default twelve are the men the side picked most over the season, later matches counting more, with at most four from overseas.
* **Who bats next.** At the fall of a wicket the next man is drawn, by his usual place and time and by the state of the innings (`models/ipl/nextin.py`).
* **Who bowls.** Over by over a captain chooses: a rule fitted on every over of past franchise matches weighs a man's usual overs by phase, how he has gone so far, who has rested and who is batting
  (`models/ipl/captain.py`). Nobody bowls more than four.

## 8. Simulator

`docs/models/ipl/sim.js` runs in the browser and `models/ipl/sim.py` in the build. They are the same engine and agree within the error of simulation (`meta.json`). A no-ball gives a free hit, a chase stops when it is won,
and a tie goes to a simplified super over.

{evidence(S, 9)}
The older walk-forward, with bookmakers' closing odds, is in `reports/cricket-ipl-walkforward-2026-12-21.md`: that model could not be told from the closing odds.

## 10. The simulator against the matches it was fitted on

In sample: a check that simulated cricket looks like cricket, not evidence of skill. {rp['matches']} matches of {min(rp['seasons'])} to {max(rp['seasons'])}, {rp['sims_per_match']} simulations each.

{table(("quantity", "real", "simulated"), [(r["metric"], f"{r['actual_mean']:.2f}", f"{r['sim_mean']:.2f}") for r in rp["rows"]])}

## 11. Known weaknesses

{weaknesses(S)}
"""


def weaknesses(S):
    C = S["context"]
    t, f = C["post_toss"], C["first_innings"]["new"]
    out = ["* **Not shown to beat the market.** The rebuilt model has not met closing odds."]
    if t["new_minus"]["coin"]["hi"] > 0:
        out.append(f"* **Not shown to beat a coin at picking winners** ({gap(t['new_minus']['coin'], 4)} on {t['matches']} matches). What it does better than the old one is price a delivery.")
    said = [(r["n"], r["said"], r["won"]) for r in t["favourites"] if r["n"]]
    n = sum(a for a, _, _ in said)
    s, w = sum(a * b for a, b, _ in said) / n, sum(a * c for a, _, c in said) / n
    if s - w > 0.02:
        out.append(f"* **Its favourites are too sure:** {pct(s)} said, {pct(w)} won, on {n} matches.")
    if abs(f["bias"]) > 2:
        out.append(f"* **First innings were forecast {abs(f['bias']):.1f} runs too {'high' if f['bias'] > 0 else 'low'}** over the eight seasons. A season's level is only known once it is played, and scoring has risen.")
    return "\n".join(out + [
        "* The page's squads are last season's until the next one starts, and injuries are not known.",
        "* No ball tracking, fielding or captaincy beyond who bowls and who bats next.",
        "* A ground that changed its surface or its boundaries is only partly followed: old deliveries fade, and that is all.",
        "* Leagues that share few players with others have less certain strengths. Uncapped Indian players lean on what they start from.",
        "* The super over is simplified."])


def main():
    with open(PROC / "model.pkl", "rb") as fh:
        MD = pickle.load(fh)
    if "priors" not in MD["lam"]:
        return                       # the older design keeps the page written by hand
    m = pd.read_parquet(PROC / "matches.parquet")
    n = len(pd.read_parquet(PROC / "balls.parquet", columns=["comp"]))
    text = page(MD, m, n, json.loads((EXPORT / "diagnostics.json").read_text()), json.loads(SIZED.read_text()))
    (EXPORT / "method.md").write_text(text)
    print(f"method.md: {len(text) / 1e3:.0f} kB")


if __name__ == "__main__":
    main()
