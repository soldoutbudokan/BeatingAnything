"""Batting orders from what was known on the morning of a match."""
# %% imports
import json

import numpy as np
import pandas as pd

from models.intl.config import FORMATS


# %% the usual order
def order_seen(f):
    """{(match, side): the men who batted, in the order they came in} from deliveries."""
    x = f.drop_duplicates(["match_id", "bat_team", "batter"])
    return {(str(i), str(t)): g.sort_values(["inn", "bat_pos"])["batter"].tolist() for (i, t), g in x.groupby(["match_id", "bat_team"], observed=True)}


class Slots:
    """Each man's usual place in the batting order on the morning of a match, by the live build's rule (models/intl/team.py): his mean place over
    his last ten first innings for the side. A man who has yet to bat has the place the match gave him, as a team sheet would show it."""

    def __init__(self, f, last=10):
        x = f.drop_duplicates(["match_id", "bat_team", "batter"])
        x = x[x["inn"] == x.groupby(["match_id", "bat_team"], observed=True)["inn"].transform("min")]
        x = x.sort_values(["date", "match_id"], kind="stable")
        p = x.groupby(["bat_team", "batter"], observed=True, sort=False)["bat_pos"]
        self.past = {}
        for (t, b), g in x.assign(m=p.transform(lambda s: s.shift().rolling(last, min_periods=1).mean())).groupby(["bat_team", "batter"], observed=True, sort=False):
            self.past[str(t), b] = g["date"].to_numpy(), g["m"].to_numpy(), float(g["bat_pos"].tail(last).mean())

    def place(self, side, man, date):
        """Before `date`; None if he has not batted in a first innings by then."""
        if (side, man) not in self.past:
            return None
        d, m, now = self.past[side, man]
        i = int(np.searchsorted(d, np.datetime64(date)))           # his first innings from that day on
        v = m[i] if i < len(d) else now
        return None if np.isnan(v) else float(v)

    def order(self, side, date, xi, seen=()):
        """The eleven xi in their usual order. seen: the order the match had them in, for men who have yet to bat."""
        xi = [p for p in seen if p in xi] + [p for p in xi if p not in seen]
        place = {p: self.place(side, p, date) for p in xi}
        key = {p: (k + 1.0 if place[p] is None else place[p], k) for k, p in enumerate(xi)}
        return sorted(xi, key=lambda p: key[p])


def slots(key, proc=None):
    """The usual places of every man of a format."""
    return Slots(pd.read_parquet((FORMATS[key].proc if proc is None else proc) / "frame.parquet", columns=["match_id", "date", "inn", "bat_team", "batter", "bat_pos"]))


# %% the eleven of a match
def eleven(row, side):
    """The men who started for a side: a team sheet lists replacements last."""
    return json.loads(row.players).get(side, [])[:11]
