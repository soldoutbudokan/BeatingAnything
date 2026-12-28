"""Who comes in at the fall of a wicket: a side's choice among the men yet to bat, fitted on every arrival of past matches.

A batting order is a habit. The man due by the usual order comes in at three wickets of four; at the others a hitter goes up for the last overs, a
steadier man is held back or sent in early, and in a Test a tail-ender comes in towards the end of a day.

Every man yet to bat is a candidate with a score, a weighted sum of facts known at that moment (`terms`): how many others are due before him, how far his
usual place lies behind theirs and how settled it is, whether it is early or late in the innings for him, how he bats, the hand of the man still in. His
chance is exp(score) over the sum of the candidates'. The weights are fitted like the captain's (models/intl/captain.py) on matches before a cut-off and go into
sim_params.next by name; docs/models/cricket/sim.js (`nextMan`) works out the same facts and draws the man.

    from models.intl import nextin
    t = nextin.table("odi")                        # every arrival since 2005 with the facts known then
    nextin.weights(t, "2019-01-01")                # {term: weight}
    nextin.put(params, "odi", "2019-01-01")        # writes sim_params.next and each man's facts
"""
# %% imports
import numpy as np
import pandas as pd

from models.intl.config import FORMATS
from models.intl.orders import Slots, eleven, recent_means

FIRST = "2005-01-01"
OF = {"odi": 300, "test": 540, "t20": 120}             # balls that make a full innings
HALF_LIFE = {"odi": 6.0, "test": 12.0, "t20": 6.0}     # years; chosen on the arrivals of 2015 to 2018, like the terms
RIDGE = 0.3
TIME = 4.0                                             # innings: half-life of what counts for the time he usually comes in
SHRINK = {"odi": (600, 16), "test": (300, 8), "t20": (100, 5)}     # balls and dismissals at the usual rate of his place that his own record is mixed with
EVENINGS = ((76, 88), (165, 177), (240, 268))          # overs of a Test in which the end of its first, second and third day is near
TAIL = 7.5                                             # usual places from here on are the bowlers'
FACTS = ["nth", "gap", "place", "came", "loose", "hit", "hold", "opp", "o", "wk", "clock", "due"]


# %% the score
def terms(key, X):
    """{name: column} of a candidate's score, from rows of FACTS; mirrored in sim.js (`nextMan`). nth: men yet to bat who are due before him; gap: his
    usual place less that of the first man due; came: share of the innings gone when he usually comes in; loose: how far his places lie apart; hit, hold:
    how fast he scores and how long he lasts against the average; opp: his hand is not that of the man still in; o: share of the innings gone; wk: wickets
    down; clock: overs of the match; due: `loose` of the first man due. The terms up_… count for whoever would come in ahead of that man."""
    f = {k: X[:, i] for i, k in enumerate(FACTS)}
    nth, gap, came, hit, hold, opp, o, wk = (f[k] for k in ("nth", "gap", "came", "hit", "hold", "opp", "o", "wk"))
    near, up = np.minimum(gap, 3), nth >= 1
    out = {"nth1": nth == 1, "nth2": nth == 2, "nth3": nth == 3, "nth4": nth == 4, "nth5": nth >= 5, "nth_more": np.maximum(nth - 5, 0),
           "gap1": np.minimum(gap, 1), "gap2": np.clip(gap - 1, 0, 2), "gap3": np.clip(gap - 3, 0, 5), "gap_o": near * o, "gap_wk": near * wk,
           "hit": hit, "hit_o": hit * o, "hit_wk": hit * wk, "hold": hold, "hold_o": hold * o, "hold_wk": hold * wk, "hold2": hold ** 2,
           "opp": opp, "opp_early": opp * (o < 0.6), "soon": np.maximum(came - o, 0), "late": np.maximum(o - came, 0), "late2": np.maximum(o - came, 0) ** 2,
           "came": came, "came_o": came * o, "came_wk": came * wk, "up_first": up & (wk == 1), "up_five": up & (wk >= 5), "up_due": up * f["due"], "up_loose": up * f["loose"]}
    if key == "test":            # night-watchmen
        tail, dusk = f["place"] >= TAIL, [(f["clock"] >= a) & (f["clock"] < b) for a, b in EVENINGS]
        out |= {f"eve{k + 1}": d & tail for k, d in enumerate(dusk)} | {"eve_wk": np.any(dusk, axis=0) * tail * wk}
    return out


# %% what is known of each man
class Times:
    """The share of an innings gone when a man usually comes in for a side, the latest of his innings counting most (TIME)."""

    def __init__(self, f, of, half=TIME):
        x = arrivals(f).sort_values(["date", "match_id", "inn"], kind="stable")
        self.past = {}
        for (t, p), g in x.groupby(["side", "man"], observed=True, sort=False):
            self.past[str(t), p] = g["date"].to_numpy(), recent_means(np.minimum(g["balls"].to_numpy(float) / of, 1.0), half)

    def came(self, side, man, date):
        """None if he has not batted for the side by then."""
        d, m = self.past.get((side, man), (None, None))
        i = 0 if d is None else int(np.searchsorted(d, np.datetime64(date)))
        return float(m[i]) if i else None


class Records:
    """How fast a man scores and how long he lasts against the format's average (log-free multiples of 0.15 and logs in units of 0.4), from his runs, balls
    and dismissals before a date, mixed with the usual rates of men who bat where he does. A run-out counts for the man who was out, at whichever end."""

    def __init__(self, f, key):
        x, who = f[f["cls"].astype(str) != "wide"], f["player_out"].astype(object).where(f["player_out"].notna(), "")
        out = f.assign(who=who, match_id=f["match_id"].astype(str))[(who != "") & ~f["wicket_kind"].astype(str).str.startswith("retired")]
        a = arrivals(f)
        out = out.merge(a.assign(k=a.groupby(["match_id", "inn"]).cumcount() + 1)[["match_id", "inn", "man", "k"]], left_on=["match_id", "inn", "who"], right_on=["match_id", "inn", "man"])
        both = lambda i, j: pd.concat([x.groupby(i, observed=True)["runs_bat"].agg(r="sum", n="size"), out.groupby(j, observed=True).size().rename("o")], axis=1).fillna(0.0)
        g = both(["batter", "date"], ["who", "date"]).rename_axis(["p", "date"]).sort_index().reset_index()
        self.past = {p: (d["date"].to_numpy(), np.vstack([np.zeros(3), d[["r", "n", "o"]].to_numpy(float).cumsum(0)])) for p, d in g.groupby("p", observed=True)}
        a = both(x["bat_pos"].clip(1, 11).astype(int), out["k"].clip(1, 11).astype(int)).reindex(range(1, 12)).to_numpy(float)
        self.rate, self.stay, self.shrink = a[:, 0] / a[:, 1], a[:, 1] / a[:, 2], SHRINK[key]
        self.mean = a[:, 0].sum() / a[:, 1].sum(), a[:, 1].sum() / a[:, 2].sum()

    def of(self, man, place, date):
        """(hit, hold) of a man who usually bats at `place`, before `date`."""
        d, c = self.past.get(man, (np.array([], "datetime64[ns]"), np.zeros((1, 3))))
        r, n, o = c[int(np.searchsorted(d, np.datetime64(date)))]
        (n0, o0), at = self.shrink, np.arange(1, 12)
        rate, stay = np.interp(place, at, self.rate), np.interp(place, at, self.stay)
        return ((r + rate * n0) / (n + n0) / self.mean[0] - 1) / 0.15, np.log((n + stay * o0) / (o + o0) / self.mean[1]) / 0.4


def arrivals(f):
    """One row a man an innings: the delivery he was first in for, as striker or partner, and who was in with him."""
    f = f.reset_index(drop=True)
    keep = ["match_id", "date", "inn", "bat_team", "legal_before", "wkts_before"] + [c for c in ("m_legal_before",) if c in f]
    first = [f.drop_duplicates(["match_id", "inn", x]) for x in ("batter", "non_striker")]
    a = pd.concat([g[keep].assign(man=g[x], mate=g[y], at=g.index * 2 + i) for i, (g, x, y) in enumerate(zip(first, ("batter", "non_striker"), ("non_striker", "batter")))])
    a = a.sort_values("at").drop_duplicates(["match_id", "inn", "man"]).rename(columns={"bat_team": "side", "legal_before": "balls", "wkts_before": "wk"})
    return a.assign(match_id=a["match_id"].astype(str), side=a["side"].astype(str), clock=a.pop("m_legal_before") / 6.0 if "m_legal_before" in a else 0.0)


# %% the table of choices
def choices(key, a, men, known, left):
    """Every arrival after the openers', with the facts of each man yet to bat, in the form models/intl/captain.py fits. a: `arrivals`; men: {(match, side):
    the eleven}; known(side, date, men): {man: (place, came, loose, hit, hold)} for those who have batted for it before; left: {man: left-handed}. Men without
    a usual place stay out, in the IPL in one choice of seven, in ODIs and Tests in one of five: the others' chances among themselves do not depend on them,
    but how many men are due before each is counted without them. Two with the same usual place stand by their ids, not as the team sheet lists them, which
    is in the order they came in."""
    X, size, pick, date, match = [], [], [], [], []
    for (i, inn, side), g in a.groupby(["match_id", "inn", "side"], sort=False):
        xi = men.get((i, side), [])
        who, day = g["man"].tolist(), g["date"].iloc[0]
        if len(xi) != 11 or not {*who[:2]} <= {*xi}:
            continue
        q = known(side, day, xi)
        due = sorted((p for p in q if p not in who[:2]), key=lambda p: (q[p][0], p))
        for p, mate, b, wk, clock in zip(who[2:], *(g[c].tolist()[2:] for c in ("mate", "balls", "wk", "clock"))):
            if p not in due:
                continue
            if len(due) > 1:
                (first, _, loose, *_), l = q[due[0]], left.get(mate, False)
                X += [(n, q[c][0] - first, *q[c], left.get(c, False) != l, min(b / OF[key], 1.0), wk, clock, loose) for n, c in enumerate(due)]
                size.append(len(due)), pick.append(due.index(p)), date.append(day), match.append(i)
            due.remove(p)
    size = np.array(size)
    return {"key": key, "X": np.array(X, float), "size": size, "start": np.r_[0, np.cumsum(size)[:-1]], "pick": np.array(pick), "date": np.array(date, "datetime64[ns]"), "match": np.array(match)}


class Known:
    """Each man's usual place in the order, usual time of coming in, how settled the place is and his record, for a side on the morning of a match."""

    def __init__(self, key, f):
        self.slots, self.times, self.records = Slots(f), Times(f, OF[key]), Records(f, key)

    def __call__(self, side, date, men):
        out = {}
        for p in men:
            place, came = self.slots.place(side, p, date), self.times.came(side, p, date)
            if place is not None and came is not None:
                out[p] = (place, came, self.slots.loose(side, p, date), *self.records.of(p, place, date))
        return out


def frame(key):
    cols = ["match_id", "date", "inn", "bat_team", "batter", "non_striker", "bat_pos", "legal_before", "wkts_before", "m_legal_before", "cls", "runs_bat",
            "player_out", "wicket_kind"]
    return pd.read_parquet(FORMATS[key].proc / "frame.parquet", columns=cols + (["reduced"] if key == "odi" else []))


def table(key, f=None, known=None, first=FIRST):
    """`choices` for Tests or ODIs since `first`, shortened ODIs left out."""
    f = frame(key) if f is None else f
    m = pd.read_parquet(FORMATS[key].proc / "matches.parquet")
    left = pd.read_parquet(FORMATS[key].proc / "styles.parquet")["bat_hand"].eq("L").to_dict()
    x = f[(f["date"] >= first) & (f["inn"] <= (2 if key == "odi" else 4)) & (~f["reduced"] if key == "odi" else True)]
    return choices(key, arrivals(x), {(str(r.match_id), t): eleven(r, t) for r in m.itertuples() for t in (r.team1, r.team2)}, known or Known(key, f), left)


# %% the fit
def weights(t, before, half_life=None, each=1.0):
    """{term: weight} from the arrivals of a table before a date."""
    from models.intl import captain                    # needs numba, which the simulators do without
    return captain.fit(t, before, half_life or HALF_LIFE[t["key"]], terms, each, RIDGE)


def usual(known, sides):
    """[[place, came, loose, hit, hold]] of the men of an average side, by their usual place. sides: [(side, date, eleven)]; only those whose men have all
    batted for it before count."""
    q = [np.array([*k.values()]) for s, d, xi in sides if len(k := known(s, d, xi)) == 11]
    return np.mean([x[np.argsort(x[:, 0], kind="stable")] for x in q], 0).round(3).tolist()


def down(usual, men, coming=None):
    """(men, 5): the usual place and time, how settled the place is, hitting and holding that count for each man of an order; mirrored in sim.js (`comers`).
    How he bats is a man's own. A usual place and what goes with it belong to the place in the order, so a man who is moved takes those of his new place:
    `coming` ([[place, came, loose]] down the order), or what the men have themselves, sorted by place. men: their entries in sim_params.batters. What is
    not known of a man (no `next`, None in `coming`) is what an average side's man there has."""
    own = [m.get("next") or [*usual[i][3:], *usual[i][:3]] for i, m in enumerate(men)]
    if coming is None:
        coming = sorted((q[2:] for q in own), key=lambda x: x[0])
    return np.c_[[[usual[i][k] if v is None else v for k, v in enumerate(x)] for i, x in enumerate(coming)], [q[:2] for q in own]]


def put(params, key, before, f=None):
    """Writes the choice into a format's sim_params: `next` {weights, of, usual} and each batter's facts, `next` [hit, hold, place, came, loose], on the
    morning of `before`."""
    f = frame(key) if f is None else f
    f = f[f["date"] < pd.Timestamp(before)]
    known = Known(key, f)
    m = pd.read_parquet(FORMATS[key].proc / "matches.parquet")
    m = m[(m["date"] < pd.Timestamp(before)) & (m["date"] >= pd.Timestamp(before) - pd.DateOffset(years=4))]
    params["next"] = {"weights": weights(table(key, f, known), before), "of": OF[key],
                      "usual": usual(known, [(t, r.date, eleven(r, t)) for r in m.itertuples() for t in (r.team1, r.team2)])}
    last = {p: str(t) for p, t in f.sort_values("date", kind="stable").drop_duplicates("batter", keep="last")[["batter", "bat_team"]].itertuples(index=False)}
    for p, b in params["batters"].items():
        if p in last and (q := known(last[p], before, [p])):
            place, came, loose, hit, hold = q[p]
            b["next"] = [round(float(v), 3) for v in (hit, hold, place, came, loose)]
    return params
