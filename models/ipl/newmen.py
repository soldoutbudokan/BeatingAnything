"""Men with no T20 ball on record before a match: where they go in, how much they bowl, and what the simulator takes them for.

They hold 3% of the places in IPL sides from 2015 to 2026. The published forecasts send every one of them in last, rate him as a middle-order
batter of no known age, and share the overs nobody else bowls equally among them. Here the player table's word for him (opener, all-rounder, bowler ...) says
where he goes in and how much he bowls. His rating is that of the average man of his age new to the place, as the fit counts him, with his own hand
and bowling style. The table is today's, so in a backtest the word may rest on what a man did later."""
# %% imports
import numpy as np
import pandas as pd

from models.intl.config import BAT_SLOT_ROLE
from models.intl.workload import new_role
from models.ipl import players
from models.ipl.prep import age_bucket, load_dob

# mean place and overs in the first IPL match of the 423 men who came in from 2008 to 2014, by cricketdata's word for them; one who did not
# bat counts as tenth
FIRST = {"Opening Batter": (3.5, 0.1), "Top order Batter": (3.8, 0.2), "Wicketkeeper Batter": (3.9, 0.0), "Middle order Batter": (4.8, 0.2),
         "Batter": (4.9, 0.2), "Wicketkeeper": (5.3, 0.0), "Batting Allrounder": (6.7, 1.0), "Allrounder": (7.2, 2.4),
         "Bowling Allrounder": (8.8, 3.0), "Bowler": (9.5, 3.0)}
NO_WORD = (8.7, 2.1)
MOST = 3.5                            # overs a man nobody has seen bowl is counted on for at most
SPLIT = (0.30, 0.45, 0.25)            # powerplay, middle, death


# %% before the match
def words():
    """{cricsheet id: the player table's word for him}."""
    d = players.table().dropna(subset=["playing_role"])
    return dict(zip(d["cricsheet_id"], d["playing_role"]))


def place(word):
    return FIRST.get(word, NO_WORD)[0]


def overs(q, word):
    """Overs by phase for the men who have none on record (None in q; word: {man: the table's word}). Each bowls what men like him bowl in a
    first match; the bowlers among them bowl more where the others leave more than that."""
    new = {p: FIRST.get(word.get(p), NO_WORD)[1] for p, v in q.items() if v is None}
    left, bowl = 20.0 - sum(min(4.0, sum(v)) for v in q.values() if v is not None), sum(x for x in new.values() if x >= 1)
    more = max(1.0, left / bowl) if bowl else 1.0
    return {p: [min(MOST, new[p] * (more if new[p] >= 1 else 1.0)) * s for s in SPLIT] if v is None else v for p, v in q.items()}


def born():
    """{cricsheet id: birth date}."""
    return load_dob().to_dict()


def facts(styles):
    """(batting hands, bowling subtypes, spinners), each {man: …}, from the table of styles. A style that was read off a man's figures
    is left out: they are from after the match."""
    known = styles[~styles["style_inferred"].fillna(False).astype(bool)]
    return styles["bat_hand"].dropna().to_dict(), known["bowl_subtype"].dropna().to_dict(), known["bowl_group"].eq("spin").to_dict()


def ages(born, men, date):
    """{man: age bucket on the day} for the men with a birth date in born ({man: date}). The buckets are prep.age_bucket's."""
    k = [p for p in dict.fromkeys(men) if p in born]
    return dict(zip(k, age_bucket(np.array([(pd.Timestamp(date) - born[p]).days / 365.25 for p in k]))))


# %% in the simulator
def records(P, order, plan, hand, sub, spin, age=None):
    """{man: {"bat": …, "bowl": …}}: ratings for the men of a side that the parameters P do not hold. hand, sub and spin as facts() gives them;
    age: {man: his age bucket (prep.age_bucket)}."""
    out, slot = {}, {p: k for k, p in reversed(list(enumerate(order)))}
    aged = lambda r, p, what: {**r, "b": [x + y for x, y in zip(r["b"], P.raw["new_age"][what][age[p]])]} if P.raw.get("new_age") and p in (age or {}) else r
    for p, k in slot.items():
        if p not in P.raw["batters"]:
            out[p] = {"bat": {**aged(P.raw["batter_priors"][BAT_SLOT_ROLE[k]], p, "bat"), "hand": hand.get(p) or "R"}}
    for p in (x["id"] for x in plan):
        if p not in P.raw["bowlers"]:
            r = dict(aged(P.raw["bowler_priors"][new_role(slot.get(p, 10) + 1, bool(spin.get(p)))], p, "bowl_spin" if spin.get(p) else "bowl_pace"))
            out.setdefault(p, {})["bowl"] = {**r, "sub": sub[p]} if sub.get(p) in P.raw["sub"] else r
    return out
