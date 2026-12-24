"""Men with no T20 ball on record before a match: where they go in, how much they bowl, and what the simulator takes them for.

They hold 3% of the places in IPL sides from 2015 to 2026. The published forecasts send every one of them in last, rate him as a middle-order
batter, and share the overs nobody else bowls equally among them. Here the player table's word for him (opener, all-rounder, bowler ...) says
where he goes in and how much he bowls. His rating is that of the average man new to the place, as the fit counts him, with his own hand and
bowling style. The table is today's, so in a backtest the word may rest on what a man did later."""
# %% imports
import pandas as pd

from models.intl.config import BAT_SLOT_ROLE
from models.intl.workload import new_role
from models.ipl.config import DOB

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
    if not DOB.exists():
        return {}
    d = pd.read_csv(DOB, dtype=str).dropna(subset=["cricsheet_id", "playing_role"]).drop_duplicates("cricsheet_id")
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


def facts(styles):
    """(batting hands, bowling subtypes, spinners), each {man: …}, from the table of styles. A style that was read off a man's figures
    is left out: they are from after the match."""
    known = styles[~styles["style_inferred"].fillna(False).astype(bool)]
    return styles["bat_hand"].dropna().to_dict(), known["bowl_subtype"].dropna().to_dict(), known["bowl_group"].eq("spin").to_dict()


# %% in the simulator
def records(P, order, plan, hand, sub, spin):
    """{man: {"bat": …, "bowl": …}}: ratings for the men of a side that the parameters P do not hold. The last three as facts() gives them."""
    out, slot = {}, {p: k for k, p in reversed(list(enumerate(order)))}
    for p, k in slot.items():
        if p not in P.raw["batters"]:
            out[p] = {"bat": {**P.raw["batter_priors"][BAT_SLOT_ROLE[k]], "hand": hand.get(p) or "R"}}
    for p in (x["id"] for x in plan):
        if p not in P.raw["bowlers"]:
            r = dict(P.raw["bowler_priors"][new_role(slot.get(p, 10) + 1, bool(spin.get(p)))])
            out.setdefault(p, {})["bowl"] = {**r, "sub": sub[p]} if sub.get(p) in P.raw["sub"] else r
    return out
