"""The method page of a model whose priors are sized (static/hyper_<format>.json names them), written from the build's own numbers and from the
confirmation on 2019 to 2026 (data/backtest/<format>/sized.json). models/intl/method.py calls it; the other models keep the page written there.
"""
# %% imports
import json

from models.intl.config import ROOT
from models.intl.final_fit import hyper
from models.intl.team import BALANCED, BOWLS, FRESH_DAYS, USUAL_MATCHES
from models.intl.terms import swing_rows, term_rows

BACKTEST = ROOT / "data" / "backtest"
WORDS = {"odi": dict(over="over", late="second innings", signed="", early="powerplay", late_phase="death overs"),
         "test": dict(over="age of the innings in overs", late="third and fourth innings", signed=" (one edge, for bat and ball alike)", early="new ball", late_phase="old ball")}
BALANCE = """ That eleven then takes on the balance of the part of the world it plays in: where the side
  has lately needed more spinners there, or fewer, the least picked regular bowler of one kind makes way for the most picked of the other.
  So does the last eleven of a side that has just played, if it now plays in another part of the world."""
REPORT = "reports/cricket-sized-2026-12-29.md"


# %% small pieces
def pct(x, d=1):
    return f"{100 * x:.{d}f}%"


def gap(r, d=3):
    """A difference with its 95% interval."""
    return f"{r['diff']:+.{d}f} [{r['lo']:+.{d}f}, {r['hi']:+.{d}f}]"


def word(r):
    """The rule for words: better or worse only if the interval leaves out zero."""
    return "better" if r["hi"] < 0 else "worse" if r["lo"] > 0 else "no clear difference"


def table(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(str(c) for c in r) + " |" for r in rows)])


def drawn_in(MD, average):
    """How far a fit's men and grounds were drawn in (models/intl/narrow.py), in words, or an empty string. average: whose average they are drawn to."""
    sizes = MD.get("narrowed")
    if not sizes:
        return ""
    said = ", ".join(f"{name} to {sizes[k]:.2f}" for k, name in (("bat", "batters"), ("bowl", "bowlers"), ("venue", "grounds")) if k in sizes)
    return f"""
**Drawn in for matches to come.** On held-out deliveries of 2015 to 2018 men lay closer together than the fit had them. So their distance from {average} is cut: {said} of what the
fit says (`models/intl/narrow.py`).
"""


# %% what the confirmation said
def verdicts(S):
    """The declared measures, new against old."""
    M, B = S["matches"], S["balls"]
    rows = [("Log loss a delivery", f"{B['balls']:,} deliveries", f"{B['log_loss_old']:.4f}", f"{B['log_loss_new']:.4f}", gap(B["new_minus_old"], 4), word(B["new_minus_old"]))]
    for k, name, n in (("two_way", "Winner, decided matches", 3), ("three_way", "Win, loss or draw, all matches", 3), ("first_innings", "Range quoted for the first innings, runs", 2)):
        if k in M:
            r = M[k]
            rows.append((name, f"{r['matches']} matches", f"{r['old']:.{n}f}", f"{r['new']:.{n}f}", gap(r["new_minus_old"], n), word(r["new_minus_old"])))
    return table(("measure (lower is better)", "on", "old model", "this model", "difference, 95% interval", ""), rows)


def evidence(key, S, no):
    M, C = S["matches"], S["context"]
    N, T = C["new"], C["new"]["first_innings"]
    p, two = M["published"], M["two_way"]
    fav = table(("quoted", "matches", "said", "won"), [(r["bin"], r["n"], pct(r["said"]), pct(r["won"])) for r in N["favourites"] if r["n"]])
    kinds = ""
    if "kinds" in C:
        kinds = "\nBy who played:\n\n" + table(("matches of", "n", "this model", "old model", "Elo", "this model minus old"),
                                               [(k["matches of"], k["n"], f"{k['new']:.3f}", f"{k['old']:.3f}", f"{k['elo']:.3f}", gap(k["new_minus_old"])) for k in C["kinds"]]) + "\n"
    b, half = N["beside_elo"], "in every Test" if key == "test" else "in matches with an associate side"
    out = f"""## {no}. How it did on matches it had not seen

The model was fitted at sixteen half-year cut-offs and forecast the matches that followed each, 2019 to 2026. The rules were written down and the model
frozen before the run, and it was run once (`reports/cricket-sized-declaration-2026-12-28.md`, `{REPORT}`). "Old" is the model published until then,
fitted on the same data. Batting orders, bowling plans and new men's roles came from earlier matches for both. The elevens are the ones that played.

{verdicts(S)}

* **Beside others.** On the {two['matches']} decided matches a coin loses 0.693 and a results-only Elo {M['elo']:.3f}. The price as published, which takes half of Elo
  {half}, loses {p['new']:.3f} (old model, priced the same way: {p['old']:.3f}; difference {gap(p['new_minus_old'])}).
* **Too sure or not sure enough?** The best stretch of its log-odds is {N['slope'][0]:.2f} ± {N['slope'][1]:.2f} (1 is right, below 1 is too sure); the old model's was {C['old']['slope'][0]:.2f} ± {C['old']['slope'][1]:.2f}.
* **Beside Elo**, the weight that serves best is {b['model'][0]:.2f} ± {b['model'][1]:.2f} on the model and {b['elo'][0]:.2f} ± {b['elo'][1]:.2f} on Elo.
* **First innings.** {pct(T['in_90'])} of {T['n']} totals fell inside the quoted 5-95% range and {pct(T['in_50'])} inside the 25-75% range. The mean forecast was {abs(T['bias']):.1f} runs {'above' if T['bias'] > 0 else 'below'} the mean total.
* **Home sides** were given {pct(N['home']['said'])} and won {pct(N['home']['won'])} of {N['home']['matches']}.
"""
    if "draws" in N:
        out += f"* **Draws** were given {pct(N['draws']['said'])} and came {pct(N['draws']['were'])} of the time. Matches lasted {N['overs']['were']:.0f} overs on average, simulated ones {N['overs']['said']:.0f}.\n"
    return out + f"\nFavourites, decided matches:\n\n{fav}\n{kinds}"


def closing(path=BACKTEST / "odi" / "betbetter.json"):
    """The ODI model against closing odds, or an empty string."""
    r = json.loads(path.read_text()) if path.exists() else {}
    name = "rebuilt model"
    loss = r.get("loss", {}).get("closing", {})
    if name not in loss:
        return ""
    d = next(x for x in r["diff"]["closing"] if x["comparison"] == f"{name} minus price")
    w, c = r["weight"]["closing"][name], r["weight"]["closing"]["coin"]
    return f"""
**Against closing odds.** Bookmakers' closing chances exist for {r['matches']['closing']} of these ODIs (Bet Better, 2023 on). The model with the toss known loses {loss[name]:.4f} on them and
the closing price {loss['price']:.4f}: {gap(d, 4)}, {word(d)}. Set beside the price, the weight that serves best on the model is {w['weight']:.2f} [{w['lo']:.2f}, {w['hi']:.2f}]. A coin gets
{c['weight']:.2f} there, which only says the prices were a little too sure on these matches, and the model's interval does not clear that. An older version had met the
same prices before. **The model has not been shown to beat the closing price.** New matches have to settle it (`reports/cricket-odi-closing-odds-2026-12-28.md`).
"""


# %% the page
def page(key, fmt, MD, dg, m, n_teams, weather=("", "", ""), lineups="", elo_schedule=""):
    test, lam, pri = key == "test", MD["lam"], MD["priors"]
    S = json.loads((BACKTEST / key / "sized.json").read_text())
    name, other = ("Test", "ODI") if test else ("ODI", "Test")
    rows, nothing = term_rows(MD["blocks"], pri, dict(WORDS[key], early_bf=fmt.early_bf))
    lab = dg.get("adopted", "")
    items = lambda k: "\n".join(f"* {a}: {b}" for a, b in (dg.get(k) or {}).get("rows", []))
    rp = dg.get("replay") or {}
    fade = hyper(fmt)[1].get("fade")       # the saved fit has put a man's years together already
    free = lambda r: r[2:] if len(set(r[2:])) > 1 else ("", "", "not limited")       # one round size for all: too few rows to size, so left all but free
    two = S["matches"]["two_way"]
    nothing_ = f"\nThe data gave nothing to these, so they move no delivery: {'; '.join(nothing)}.\n" if nothing else ""
    text = f"""# {name} ball-by-ball model: method

This page is written by the build, so its figures are this build's. It says how the numbers on the site are made, how the model did on matches it
had not seen, and where it is weak.

* **The price.** One model gives the chance of each outcome of a single delivery. A simulator plays those deliveries out as whole matches, thousands of times
  a fixture. The share of simulated matches a side wins is its price.
* **How it stands.** On {two['matches']} decided {name}s of 2019 to 2026 that it had not seen, its log loss is {two['new']:.3f}. The model it replaced has {two['old']:.3f}, a results-only Elo
  {S['matches']['elo']:.3f} and a coin 0.693 (section 9).
* **It has not been shown to beat the market.**
{weather[0]}
## 1. Data

* Every men's {name} on cricsheet.org with ball-by-ball data: {len(m):,} matches from {m['date'].min().date()} to {m['date'].max().date()}, {MD['n']:,} deliveries in the fit{'' if test else f" ({int(m['reduced'].sum())} shortened or abandoned matches are left out: an over means something else in them)"}.
  Cricsheet withholds Afghanistan's matches, so Afghanistan cannot be rated or simulated.
* One row a delivery, with the state before it: innings, over, wickets, score, {'lead, target, overs bowled in the match and left in it' if test else 'target'}, who is on strike, with whom, against whom, and what each has done so far that day.
* **Records from other cricket.** First-class, one-day and T20 records, {other} matches among them, enter as they stood on the day of the fit: a man takes the same record to every ball he has played, and the fit learns what such a record is worth.
* Birth dates, batting hands and bowling styles come from public player tables. A bowler without a style is classed as pace or spin by how his deliveries behave.
* Fixtures and announced elevens come from ESPN's public scoreboard feed (section 8).

## 2. Outcomes

A delivery is one of 11 things: a wide, a no-ball, a bye or leg-bye, a wicket to the bowler, a run-out, or 0, 1, 2, 3, 4 or 6 off the bat (fives count as fours). How many
runs a wide, no-ball, bye or run-out brings comes from small tables of recent {name}s.

## 3. The ball model

Each outcome has a log-odds against the dot ball, and each log-odds is a **sum of terms**, all fitted together (penalised multinomial logistic regression). A batter's rating is
therefore net of the bowlers he faced, the grounds, the years and the match situation. The last three columns say how far a term moves a delivery: the standard deviation of its
rows, in log-odds, for a wicket, a four and a six. At 0.10 a typical row makes the outcome about a tenth likelier or less likely. "Not limited" marks terms of a few rows, which
are fitted all but freely.

{table(("term", "what it is for", "wicket", "four", "six"), [(*r[:2], *(free(r) if float(r[2].split(",")[0]) >= 0.3 else r[2:])) for r in rows])}
{nothing_}
**How far to believe a small sample.** Each row of the table is taken as a draw from a normal distribution, with a full covariance over the ten log-odds, so a man's fours say something of
his sixes. The size of each distribution is the one that makes the deliveries before 2019 most likely (`models/intl/priors.py`). No penalty was searched for on held-out matches.
{drawn_in(MD, "the average man of their kind in Tests between full members" if test else "the average man of their kind")}
**Old deliveries fade**: a delivery's weight halves every {MD['half_life']:g} years.{f" Men change as well: each has a lasting level and one that drifts, and what is known of the second is worth 1/e as much {fade:g} years on." if fade else ''}

**Nothing looks ahead.** Role, experience, age and side are those of the day of each delivery. Outside records stop at the day of the fit, which in every test comes before the matches it is scored on.

**Men without a record here** start from their role, age, side and records in other cricket, sized on the newcomers who came before them.

## 4. What the model cannot see

Pitch, weather, and a man's form on the day are unknown before a match. The simulator draws a swing for each, on every outcome at once. Their sizes come from the likelihood
of whole matches before 2019 (`models/intl/swings.py`). Standard deviations in log-odds:

{table(("who swings", "for how long", "wicket", "four", "six"), swing_rows(pri, lam))}

What the fit does not know of a match's setting, a side and a man is drawn on top. {'The model has one home edge, for bat and ball alike: Tests are almost never played on neutral ground.' if test else 'ODIs are played on neutral grounds often enough to fit a side batting at home and one bowling at home apart.'}
{(dg.get('home') or {}).get('note', '')}

{items('home')}

**Pitch dials.** The simulator's pitch options are scenarios, not forecasts. *Flat* and *hard to bat on* are one standard deviation of a match either way, *green seamer* and *dry, turning* the
gap between the ground types that help pace or spin most and the average ground.
"""
    if test:
        text += f"""
## 5. Time, declarations and the follow-on

Cricsheet does not say which ball was bowled on which day, so the model counts time in overs.

* **Overs available.** A drawn Test shows how many overs it had room for; one with a result shows only that it had at least so many. A Kaplan-Meier estimate by host country, shrunk toward
  the pooled one, turns that into a distribution. Each simulated match draws from it and is drawn when the overs run out.
{weather[1]}* **Declarations.** A logistic model on the ends of overs in the first three innings: runs or lead, wickets, overs left and what the target would ask an over.
* **Follow-on.** A logistic model on the lead, the overs the bowlers have just bowled and the time left.

{items('flow')}
"""
    else:
        text += """
## 5. The chase

The second innings knows its target. The required rate moves every outcome by phase, and the chase stops when it is won. A tie stands as a tie. Rain is not simulated.
"""
    text += f"""
## 6. Player ratings

Every delivery between full members since {fmt.ref_since} is worked out again with the player put in as batter or bowler, against the real opponent and in the real situation, and the chances are
averaged. That gives rates free of context: `avg` is runs a dismissal (or a wicket), `sr` runs per 100 balls, `econ` runs an over. **Value** is runs against the average player on the same deliveries, with a
dismissal priced in runs. The ± on a rating comes from the curvature of the fit at that man's own rows and is somewhat too small.

## 7. Sides

* Before a squad is named, a side that played in the last {FRESH_DAYS[key]} days is expected to keep its last eleven. Any other gets the eleven it picked most over its last {USUAL_MATCHES} matches, recent ones
  counting more, with at least {BOWLS[key][1]} regular bowlers.{lineups}{BALANCE if key in BALANCED else ''}
* The batting order goes by each man's usual place, mostly where he went in last time.
* **Who bowls.** {'Each bowler has a share of the overs with the new, middle and old ball over the last 30 matches.' if test else 'Each bowler has his usual overs by phase over the last 30 matches, at most ten in all.'} Over by over a captain then chooses: a rule fitted on
  every over of past matches weighs who has overs or wickets behind him, how long he has bowled and who is batting (`models/intl/captain.py`).
* The Teams sheet plays every pair of the {n_teams} sides on neutral ground; strength is not a sum of ratings.

## 8. Simulator and schedule

One engine, `docs/models/cricket/sim.js`, runs in the browser and in the build, so a published number and one you run yourself come from the same code. {'An innings ends all out, on a declaration, at the target or when time runs out.' if test else 'A no-ball gives a free hit.'}

Fixtures, squads and elevens are read from ESPN's feed. Each side gets its announced eleven once there is one, else the one it is expected to pick. A match in play keeps the view from before it. Sides without data are listed and not priced.
{elo_schedule}
{evidence(key, S, 9)}{'' if test else closing()}
## 10. The simulator against the matches it was fitted on

In sample: a check that simulated cricket looks like cricket, not evidence of skill. {rp.get('matches', 0)} matches since {rp.get('since', '')}, {rp.get('sims', 0)} simulations each.

{table(("quantity", "real", "simulated"), [(r["metric"], f"{r['actual']:.1f}", f"{r['sim']:.1f}") for r in rp.get("rows", [])])}

## 11. Tried and left out

Some fifty further terms were tried on held-out matches of 2015 to 2018 and left out, for want of a gain that held from year to year. The declaration lists them. Settings: {lab}.

## 12. Known weaknesses

{weaknesses(key, S, weather[2])}
"""
    return text


def weaknesses(key, S, weather=""):
    C, M = S["context"], S["matches"]
    N, test = C["new"], key == "test"
    out = ["* **Not shown to beat the market**, " + ("where few Tests have a price on file." if test else "on 250 closing prices or against the exchanges.")]
    h = N["home"]
    if abs(h["said"] - h["won"]) > 0.03:
        out.append(f"* **The home edge is too {'small' if h['said'] < h['won'] else 'large'}** on the held-out matches: {pct(h['said'])} said, {pct(h['won'])} won.{' The old model had the same gap.' if abs(h['said'] - C['old']['home']['said']) < 0.01 else ''}")
    top = [r for r in N["favourites"] if r["bin"].startswith("90") and r["n"]]
    if top and top[0]["said"] - top[0]["won"] > 0.03:
        out.append(f"* **The surest favourites win less often than it says:** at 90% or more, {pct(top[0]['said'])} said and {pct(top[0]['won'])} won, on {top[0]['n']} matches.")
    full = next((k for k in C.get("kinds", []) if k["matches of"] == "two full members"), None)
    if full and full["new_minus_old"]["hi"] > 0:
        out.append(f"* **Between full members the gain over the old model is not clear:** {gap(full['new_minus_old'])} on {full['n']} matches. Most of it came where associates play.")
    if weather:
        out.append(weather)
    out += ["* **The backtest knew who played.** A price before the elevens are named carries an error of selection that the figures above do not have.",
            "* Afghanistan is missing from the data. Associates play few matches and lean on what their men start from.",
            "* No ball tracking, fielding or captaincy beyond the choice of bowler.",
            "* " + ("Day-night Tests are not told apart: a term for them did not help." if test else "Rain is not simulated: every match runs its 50 overs. Day and day-night matches are not told apart beyond a ground's second-innings term."),
            "* Injuries, rest and retirements since a side last played are unknown until a squad is named."]
    return "\n".join(out)
