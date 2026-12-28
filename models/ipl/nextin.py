"""Who comes in at the fall of a wicket in the IPL: the choice of models/intl/nextin.py, fitted on the IPL's own arrivals.

The facts are the same; what differs is where a man's usual place and time come from (process.usual_spot: his matches of this IPL season and the last,
with a little weight on his other T20s) and, since the Impact Player rule, which eleven could bat. On the 2,477 arrivals of 2015 to 2018, each season
from the ones before it, the man who came in had been given a chance of 50% (geometric mean), against 41% when only the order counts. With the choice the
forecasts of men's runs, of the balls they face and of whether they bat at all are better over the 224 full matches of those seasons (z -3.4, -4.6 and
-4.8); most of the gain is in 2015 and 2016. Who wins and the first innings' total are forecast as well as with a fixed order, not better. The terms and
half-lives were chosen on the same four seasons, so all of this flatters them.

The weights go into sim_params.next by name, each man's facts into sim_params.batters. The simulators (sim.py and docs/models/ipl/sim.js) work out the
state of the innings at every wicket and draw the man.
"""
# %% imports
import json

import numpy as np
import pandas as pd

from models.intl import nextin as base
from models.ipl.config import PROC
from models.ipl.team import canon_team

FIRST, OF = "2010-01-01", base.OF["t20"]


# %% the table of choices
def elevens(m, subs, batted):
    """{(match, side): the eleven who could bat}. m: matches with their player lists, which since 2023 hold the man who came on as well; subs: who came on
    for whom; batted: {match: (the side that batted first, {everyone who came in to bat})}. A substitute who did not bat is taken to have come on when
    his side's innings was over if it batted first, before it if it batted second."""
    on, out = {}, {}
    for r in subs.itertuples():
        on.setdefault((str(r.match_id), canon_team(r.team)), (r.player_in, r.player_out))
    for r in m.itertuples():
        first, came = batted.get(str(r.match_id), (None, set()))
        for t, men in json.loads(r.players).items():
            t = canon_team(t)
            into, off = on.get((str(r.match_id), t), (None, None))
            if len(men) == 12 and into in men and off in men:
                men = [p for p in men if p != (off if into in came or (t != first and off not in came) else into)]
            out[str(r.match_id), t] = men
    return out


def known_of(places, records, year=None):
    """What `choices` asks of the men of a side on the morning of a match. year: the IPL season it is in, if not the date's."""
    from models.ipl.process import usual_spot

    def known(side, date, men):
        out = {}
        for p in men:
            q = usual_spot(places, p, side, date, year or pd.Timestamp(date).year)
            if q is not None:
                out[p] = (*q, *records.of(p, q[0], date))
        return out
    return known


def table(f, known):
    """Every arrival after the openers' in full IPL matches since FIRST, with the facts of the men yet to bat."""
    m, x = pd.read_parquet(PROC / "matches.parquet"), f[(f["comp"].astype(str) == "IPL") & (f["date"] >= FIRST) & (f["innings"] <= 2) & ~f["reduced"]]
    a = base.arrivals(x)
    a["side"] = a["side"].map({t: canon_team(t) for t in a["side"].unique()})
    batted = {i: (g["side"].iloc[0], {*g["man"]}) for i, g in a.sort_values("inn", kind="stable").groupby("match_id", sort=False)}
    left = pd.read_parquet(PROC / "styles.parquet")["bat_hand"].eq("L").to_dict()
    return base.choices("t20", a, elevens(m[m["comp"] == "IPL"], pd.read_parquet(PROC / "impact_subs.parquet"), batted), known, left)


def put(params, before, f, year=None):
    """Writes sim_params.next and each batter's facts, `next` [hit, hold, place, came, loose], from what was known on the date `before`. year: the season
    they are for, the latest with a match by default, as for the sides on the page (team.build)."""
    from models.ipl.process import places
    before = pd.Timestamp(before)
    f = f[(f["date"] < before) & (f["innings"] <= 2)]
    ipl = f[f["comp"].astype(str) == "IPL"]
    at, records = places(f), base.Records(f, "t20")
    known, now = known_of(at, records), known_of(at, records, year or int(ipl["date"].dt.year.max()))
    t, a = table(f, known), base.arrivals(ipl)
    sides = a[a["date"] >= before - pd.DateOffset(years=4)].drop_duplicates(["match_id", "side", "man"]).groupby(["match_id", "side"], sort=False)
    whole = [(canon_team(s), g["date"].iloc[0], g["man"].tolist()) for (_, s), g in sides if len(g) == 11]
    params["next"] = {"weights": base.weights(t, before), "of": OF, "usual": base.usual(known, whole)}
    for p, b in params["batters"].items():
        if p in at:
            in_ipl, side = at[p][1], at[p][3]
            place, came, loose, hit, hold = now((side[in_ipl] if in_ipl.any() else side)[-1], before, [p])[p]      # the side he last played for in the IPL
            b["next"] = [round(float(v), 3) for v in (hit, hold, place, came, loose)]
    return params


# %% the choice at work in the simulator
class Order:
    """The men of a side as whoever sends them in sees them. coming: [[usual place, usual time, how loose the place is]] down the order, where the side
    was projected."""

    def __init__(self, P, order, coming=None):
        self.weights, self.of = P.raw["next"]["weights"], P.raw["next"]["of"]
        men = [P.batter(p) for p in order]
        self.facts = base.down(P.raw["next"]["usual"], men, coming)
        self.left = np.array([m.get("hand") == "L" for m in men])
        names = {*base.terms("t20", np.zeros((1, len(base.FACTS))))}
        if set(self.weights) - names:
            raise ValueError(f"unknown term in sim_params.next: {sorted(set(self.weights) - names)}")

    def pick(self, u, batted, legal, wk, mate):
        """Who comes in, in every simulated innings, by a uniform number u each. batted: (n, men) who has been in; legal: balls gone; wk: wickets down,
        this one included; mate: the man still in."""
        n, m = batted.shape
        wide = lambda x: np.broadcast_to(np.asarray(x, float).reshape(-1, 1), (n, m))
        place, came, loose, hit, hold = (np.broadcast_to(self.facts[:, k], (n, m)) for k in range(5))
        first = self.facts[np.argmin(batted, 1)]                                      # the man who is due
        f = {"nth": np.cumsum(~batted, 1) - 1, "gap": place - first[:, :1], "place": place, "came": came, "loose": loose, "hit": hit, "hold": hold,
             "opp": self.left[None, :] != self.left[mate][:, None], "o": wide(np.minimum(legal / self.of, 1.0)), "wk": wide(wk), "clock": np.zeros((n, m)), "due": wide(first[:, 2])}
        t = base.terms("t20", np.stack([np.asarray(f[k], float) for k in base.FACTS], -1).reshape(-1, len(base.FACTS)))
        s = np.where(batted, -np.inf, sum(self.weights.get(k, 0.0) * x for k, x in t.items()).reshape(n, m))
        e = np.exp(s - s.max(1, keepdims=True))
        return np.minimum((np.cumsum(e, 1) <= u[:, None] * e.sum(1, keepdims=True)).sum(1), m - 1)
