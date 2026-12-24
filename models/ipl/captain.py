"""Who bowls the next over of a T20: the captain's choice of models/intl/captain.py, with the facts that count in twenty overs.

A list of overs written before the match has a man bowl his four whatever happens. A captain does not: a bowler hit for 15 comes off, one who has
struck stays on, an off-spinner waits until a left-hander is in, and the men of the last overs are held back once they have bowled two. Fitted on the
overs of the franchise leagues since 2010, those of other leagues than the IPL at 0.3. On the IPL's overs of 2015 to 2018, each season from the ones
before it, the choices cost 1.12 nats, against 1.37 when only a man's usual overs count and 1.66 for a draw among the men who could bowl.

The weights go into sim_params.captain by name. The simulators (sim.py and docs/models/ipl/sim.js) work out the same facts before every over and draw
the bowler from `Attack`: the men of a side with their usual overs in the powerplay, the middle overs and the death.
"""
# %% imports
import json

import numpy as np
import pandas as pd

from models.ipl.config import FRANCHISE, PROC

FIRST, HALF_LIFE, OTHERS = "2010-01-01", 4.0, 0.3       # overs since; years; the weight of a league other than the IPL
CAP, OF, PHASES, WHOLE = 4, 20, (6, 15), np.array([6.0, 9.0, 5.0])
MOST, LEAST = 8, 0.2                                    # men who can be asked, and the usual overs a match a man needs to be one
TURN = {"OB": 1, "SLW": 1, "LB": 2, "SLA": 2}           # as in models/intl/captain.py
SAVED = ((3, 6), (6, 9), (9, 12), (12, 14), (14, 16), (16, 18), (18, 20))
TWO = ((3, 6), (6, 9), (9, 12), (16, 18), (18, 20))
PACE = ((8, 12), (12, 16))
# how many overs a man has bowled counts in steps of its own from each of these overs on, as in the longer formats: for all, for the men of the last
# overs (by their share of them) and for men who bowl fewer than MAIN overs as a rule
STEPS, FEW, MAIN = (3, 6, 8, 10, 12, 14, 16, 17, 18, 19), (6, 10, 14, 17), 3.0
RESTS = (4, 6, 9, 13)                                   # overs since his last that make a difference


def stages(starts):
    return zip(starts, (*starts[1:], OF))


# %% what he goes by
def terms(f):
    """{name: column} of a candidate's score. f: arrays by the names of models/intl/captain.py FACTS. `cont` is staying on at one end, `back`
    bowling again after a rest, `new` a first over; sh, sh0, sh2 are a man's shares of the side's usual overs in this phase, the first and the last."""
    o, sh2, tot, used, L, lw, lc = (f[n] for n in ("o", "sh2", "tot", "used", "L", "lw", "lc"))
    spin, new, cont = f["spin"] > 0, used == 0, f["gap"] == 2
    back, ph = ~new & ~cont, np.where(o < PHASES[0], 0, np.where(o < PHASES[1], 1, 2))
    dear = np.where(new, 0.0, f["conc"] - used * f["rr"])            # runs he has cost above the innings' rate
    lsh, late, usual = np.log(f["sh"] + 0.01), (o - 4) / 16, np.log(np.clip(tot, 0.1, 4.0))
    out = {}

    def put(name, when, x=1.0):
        out[name] = np.where(when, x, 0.0)
    for p in range(3):
        put(f"share{p}", ph == p, lsh)
        put(f"cont{p}", cont & (ph == p))
        put(f"back{p}", back & (ph == p))
    put("left", True, (np.minimum(tot, 4.0) - used) / (20 - o) * 4)
    for k in (2, 3):
        put(f"spell{k}", cont & (L >= k))
    for k in RESTS:
        put(f"rest{k}", ~new & (f["gap"] >= k))
    few = np.maximum(MAIN - tot, 0.0) / 2
    for a, b in stages(STEPS):
        now = (o >= a) & (o < b)
        put(f"late0_{a}", now, sh2)
        for k in range(1, min(CAP, (a + 1) // 2 + 1)):
            put(f"used{k}_{a}", now & (used >= k))
            put(f"late{k}_{a}", now & (used >= k), sh2)
    for a, b in stages(FEW):
        for k in range(CAP - 1):
            put(f"few{k}_{a}", (o >= a) & (o < b) & (used >= k), few)
    put("opens", o <= 1, np.log(f["sh0"] + 0.01))
    put("opens_spin", (o <= 1) & spin, np.log(f["sh0"] + 0.01))
    put("opens_usual", o <= 1, usual)
    put("first_change", new & (o < 6), o / 6)
    for a, b in SAVED:                                               # the more a man of the last overs has bowled, the longer he waits
        put(f"saved{a}", (o >= a) & (o < b), sh2 * used / 2)
    for a, b in TWO:                                                 # with two gone the other two are for the end
        put(f"two{a}", (o >= a) & (o < b) & (used == 2), sh2)
    must = (o >= 12) & (o % 2 == 1) & (CAP - used > (19 - o) / 2)     # one of his four overs is gone if he does not bowl this one
    put("must_death", must, sh2)
    put("must_want", must, np.clip(np.minimum(tot, 4.0) - used, -1, 3))
    for a, b in PACE:
        put(f"pace_saved{a}", (o >= a) & (o < b) & ~spin, used / 2)
    for a in range(0, 20, 2):
        put(f"spin_from{a}", spin & (o >= a) & (o < a + 2))
    into, away, lefts = f["turn"] == 1, f["turn"] == 2, f["lefts"]
    put("off", into)
    for k in (1, 2):                                                 # left-handers at the crease
        put(f"off_left{k}", into & (lefts == k))
        put(f"leg_left{k}", away & (lefts == k))
    put("new_late", new, late)
    put("share_new", new, lsh)
    put("share_new_late", new, lsh * late)
    for name, when in (("new", new), ("cont", cont), ("back", back)):
        put(f"usual_{name}", when, usual)
        put(f"usual_{name}_late", when, usual * late)
    for name, when in (("cont", cont), ("back", back)):
        put(f"wickets_{name}", when, np.minimum(f["wk"], 3))
        put(f"dear_{name}", when, np.clip(dear, -15, 25) / 10)
        put(f"hit_{name}", when, np.minimum(lc, 25) / 10)            # runs off his last over
    put("struck", cont, np.minimum(lw, 2))                           # wickets in his last over
    put("fell_cont", cont & (f["fell"] > 0))                         # a wicket in the over before this one
    put("fell_new", new & (f["fell"] > 0))
    return out


NAMES = tuple(terms(dict.fromkeys(("sh", "sh0", "sh2", "tot", "used", "gap", "L", "wk", "conc", "lw", "lc", "spin", "turn", "o", "rr", "fell", "lefts"), np.zeros(1))))


# %% the fit
def attack(q):
    """The men of a side who bowl, who bowls most first. q: {man: his usual overs by phase}."""
    return sorted((p for p, v in q.items() if sum(v) > LEAST), key=lambda p: -sum(q[p]))[:MOST]


def overs(f):
    """One row an over of the frame f: who bowled it, what it cost him and the side, his wickets, all that fell, the left-handers in."""
    from models.intl.config import BOWLER_WICKETS, OTHER_WICKETS
    f = f[(f["date"] >= FIRST) & f["comp"].astype(str).isin(FRANCHISE) & ~f["reduced"]]
    left, kind = set(f["batter"][f["bat_hand"].astype(str) == "L"]), f["wicket_kind"].astype(str)
    f = f.assign(match_id=f["match_id"].astype(str), wk=kind.isin(BOWLER_WICKETS), falls=kind.isin(BOWLER_WICKETS | OTHER_WICKETS),
                 conc=f["runs_total"].where(f["cls"].astype(str) != "byes", 0))
    v = f.groupby(["match_id", "inn", "over"], sort=False).agg(
        comp=("comp", "first"), date=("date", "first"), side=("bowl_team", "first"), bowler=("bowler", "first"), runs=("runs_total", "sum"), conc=("conc", "sum"),
        wk=("wk", "sum"), falls=("falls", "sum"), striker=("batter", "first"), partner=("non_striker", "first")).reset_index()
    v["lefts"], v["clock"] = v.pop("striker").isin(left).astype(int) + v.pop("partner").isin(left).astype(int), 0.0
    return v.astype({"side": str, "comp": str}).sort_values(["date", "match_id", "inn", "over"]).reset_index(drop=True)


def usual(ov, m, work):
    """{(match, side): {man: his usual overs by phase}} as known before each match of `overs`, for the men named. m: the matches with their
    player lists; work: process.workload of everything."""
    from models.ipl.process import usual_overs
    from models.ipl.team import canon_team
    names, out = m.assign(match_id=m["match_id"].astype(str)).set_index("match_id")["players"], {}
    for (i, side), day in ov.groupby(["match_id", "side"], sort=False)["date"].first().items():
        men = {canon_team(t): ids for t, ids in json.loads(names[i]).items()}[canon_team(side)]
        out[i, side] = {p: usual_overs(work, p, day, day.year) or [0.0, 0.0, 0.0] for p in men}
    return out


def table(f=None):
    """Every choice of a bowler with the facts of each candidate (models/intl/captain.py `choices`), and its league."""
    from models.intl import captain as C
    from models.ipl.process import workload
    f = pd.read_parquet(PROC / "frame.parquet") if f is None else f
    m = pd.read_parquet(PROC / "matches.parquet")
    ov = overs(f)
    t = C.choices("t20", usual(ov, m, workload(m, f)), ov, pd.read_parquet(PROC / "styles.parquet"), attack, CAP, OF, PHASES, WHOLE)
    return {**t, "comp": ov.drop_duplicates("match_id").set_index("match_id")["comp"].reindex(t["match"]).to_numpy()}


def columns(_, X):
    from models.intl.captain import FACTS
    return terms({n: X[:, i] for i, n in enumerate(FACTS)})


def weights(before, t=None):
    """sim_params.captain: fitted on the matches before a date, each with the usual overs known before it."""
    from models.intl.captain import fit
    t = table() if t is None else t
    return fit(t, before, HALF_LIFE, columns, np.where(t["comp"] == "IPL", 1.0, OTHERS))


# %% the captain at work in a simulator
class Attack:
    """A side's bowlers as its captain sees them. men: [{"id", "usual": [powerplay, middle, death]}]: his usual overs, or those of a plan."""

    def __init__(self, P, men):
        self.weights = P.raw["captain"]
        if set(self.weights) - set(NAMES):
            raise ValueError(f"unknown term in sim_params.captain: {sorted(set(self.weights) - set(NAMES))}")
        men = [x for x in men if sum(x["usual"]) > 0][:MOST]
        self.ids, q = [x["id"] for x in men], np.array([x["usual"] for x in men], float)
        share = q / np.maximum(q.sum(0), 1e-9)
        kind = [P.bowler(i) for i in self.ids]
        self.share, self.tot = share, share @ WHOLE
        self.spin, self.turn = np.array([float(b.get("spin") or 0) for b in kind]), np.array([TURN.get(b["sub"], 0) for b in kind])

    def begin(self, n):
        m = len(self.ids)
        self.seen, self.spell, self.lw, self.lc, self.last = np.full((n, m), -99), *(np.zeros((n, m)) for _ in range(3)), np.full(n, -1)

    def pick(self, u, o, balls, runs, wkts, score, down, fell, lefts):
        """Who bowls over o in every simulated innings, by a uniform number u each. balls, runs, wkts: (n, men) so far; score, down: the innings';
        fell: wickets in the over before; lefts: left-handers at the crease."""
        n, m = self.seen.shape
        used, left, men = balls // 6, OF - o - 1, np.arange(m)
        rest = CAP - used[:, None, :] - np.eye(m, dtype=int)                        # overs each still has if man j (second axis) takes this one
        enough = np.minimum(rest, np.where(np.eye(m, dtype=bool), left // 2, (left + 1) // 2)).sum(2) >= left
        ok = (used < CAP) & (men != self.last[:, None]) & enough
        ph = int(np.searchsorted(PHASES, o, side="right"))
        wide = lambda x: np.broadcast_to(np.asarray(x, float).reshape(-1, 1), (n, m))
        f = dict(o=np.full((n, m), float(o)), sh=np.broadcast_to(self.share[:, ph], (n, m)), sh0=np.broadcast_to(self.share[:, 0], (n, m)),
                 sh2=np.broadcast_to(self.share[:, 2], (n, m)), tot=np.broadcast_to(self.tot, (n, m)), spin=np.broadcast_to(self.spin, (n, m)),
                 turn=np.broadcast_to(self.turn, (n, m)), used=used, gap=np.where(used > 0, o - self.seen, 99), L=self.spell, wk=wkts, conc=runs, lw=self.lw,
                 lc=self.lc, rr=wide(score / max(o, 1)), fell=wide(fell), lefts=wide(lefts))
        s = sum(self.weights.get(k, 0.0) * x for k, x in terms(f).items())
        s = np.where(ok, s, -np.inf)
        some = ok.any(1)
        e = np.exp(s - np.where(some, s.max(1), 0.0)[:, None])
        j = np.minimum((np.cumsum(e, 1) <= u[:, None] * e.sum(1, keepdims=True)).sum(1), m - 1)
        spare = np.where(men == self.last[:, None], 99, used).argmin(1)            # too few men for the overs left: whoever has bowled least
        return np.where(some, j, spare)

    def bowled(self, o, j, runs, wkts):
        """Over o went to men j for so many runs and wickets."""
        at = np.arange(len(j)), j
        self.spell[at] = np.where(o - self.seen[at] == 2, self.spell[at] + 1, 1)
        self.seen[at], self.lw[at], self.lc[at], self.last = o, wkts, runs, j
