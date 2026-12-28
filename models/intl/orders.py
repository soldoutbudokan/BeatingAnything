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


# A man's usual place: 0.7 of the mean of his places with a half-life of 0.3 innings (nearly his last), 0.3 of one with a half-life of three innings.
# Chosen on the first innings of 2015 to 2018, of which it gets 66% of ODI batters and 70% of Test batters exactly right; a plain mean of ten innings,
# the rule until 28 December 2026, 57% and 62%.
PLACE, LONG = (0.3, 0.3, 3.0), 10.0

# A tail-ender who goes in far above his place is a night-watchman or a gamble, and is back in the tail the next time. An innings UP or more places above
# the usual one (half-life of LONG innings) of a man whose place is TAIL or lower is left out, unless he had gone in as high the time before; the two times
# before, if his place is LAST or lower. Found on 2006 to 2014. In the Tests of 2015 to 2018 the place he took next was 3.4 away from what his last innings
# said and is 1.2 away from this.
TAIL, UP, LAST = 7.5, 3.0, 8.5

# A man who has yet to bat for the side: the mean of the places he had in all cricket, the latest counting most (workload.Records.habits), mixed with the
# place of men who bowl as much as he does, 6.4 for one who never bowls and 4.1 lower for a front-line bowler, 6.6 for a man without a record, which weighs
# as much as 0.3 matches. Found on 2006 to 2014; in 2015 to 2018 he went in 1.2 places away from it, and 2.4 away from the middle.
NEW = (6.4, 4.1, 6.6, 0.3)


# How settled a place is: the spread of his places about their mean, the latest counting most (half-life in innings), mixed with a usual spread that
# weighs as much as so many innings.
LOOSE = (4.0, 2.0, 2.0)


def looseness(x):
    """The spread of a man's places so far, the latest last (LOOSE); without any, the usual one."""
    half, few, usual = LOOSE
    x, w = np.asarray(x, float), 0.5 ** (np.arange(len(x))[::-1] / half)
    away = w @ (x - w @ x / w.sum()) ** 2 if len(x) else 0.0
    return float(np.sqrt((away + few * usual ** 2) / (w.sum() + few)))


def recent_means(x, half, share=0.0, long=1.0):
    """The mean of the values so far before each of them and after the last (n + 1 numbers, the first NaN), where a value counts half as much for every
    `half` values that came after it; `share` of the answer is the same mean with a half-life of `long`."""
    x, out = np.asarray(x, float), np.full(len(x) + 1, np.nan)
    kinds = [(1 - share, 0.5 ** (1 / half))] + ([(share, 0.5 ** (1 / long))] if share else [])
    top, low = [0.0] * len(kinds), [0.0] * len(kinds)
    for i, v in enumerate(x):
        for j, (_, a) in enumerate(kinds):
            top[j], low[j] = v + a * top[j], 1 + a * low[j]
        out[i + 1] = round(sum(w * t / n for (w, _), t, n in zip(kinds, top, low)), 9)      # so that equal places are equal
    return out


def counted(x):
    """Which of a man's innings, the latest last, say where he usually bats (TAIL, UP, LAST)."""
    keep, a, top, low, high = np.ones(len(x), bool), 0.5 ** (1 / LONG), 0.0, 0.0, 0
    for i, v in enumerate(x):
        usual = top / low if low else 0.0
        up = usual >= TAIL and v <= usual - UP
        keep[i] = not up or high >= (2 if usual >= LAST else 1)
        high = high + 1 if up else 0
        if keep[i]:
            top, low = v + a * top, 1 + a * low
    return keep


class Slots:
    """Each man's usual place in the batting order on the morning of a match, the same rule for the walk-forward and the live build (models/intl/team.py):
    the mean of his places in the side's first innings, the latest counting most (PLACE), a night-watchman's left out. One who has yet to bat for the side
    goes in where his places and his bowling in all cricket put him (NEW). records: workload.Records; without them every such man is in the middle."""

    def __init__(self, f, memory=PLACE, records=None):
        x = f.drop_duplicates(["match_id", "bat_team", "batter"])
        x = x[x["inn"] == x.groupby(["match_id", "bat_team"], observed=True)["inn"].transform("min")]
        x = x.sort_values(["date", "match_id"], kind="stable")
        self.past, self.records = {}, records
        for (t, b), g in x.groupby(["bat_team", "batter"], observed=True, sort=False):
            v = g["bat_pos"].to_numpy(float)
            keep = counted(v)
            at = np.r_[0, np.cumsum(keep)]
            self.past[str(t), b] = g["date"].to_numpy(), (v[keep], at), recent_means(v[keep], *memory)[at], recent_means(v[keep], LONG)[at]

    def _before(self, side, man, date):
        d, *x = self.past.get((side, man), ((), ([], [0]), [np.nan], [np.nan]))
        return int(np.searchsorted(d, np.datetime64(date))) if len(d) else 0, x

    def _means(self, side, man, date):
        i, (_, m, long) = self._before(side, man, date)
        return float(m[i]), float(long[i])

    def loose(self, side, man, date):
        """How far his places before `date` lie apart (`looseness`)."""
        i, ((v, at), *_) = self._before(side, man, date)
        return looseness(v[:at[i]])

    def place(self, side, man, date):
        """Before `date`; None if he has not batted in a first innings by then."""
        v = self._means(side, man, date)[0]
        return None if np.isnan(v) else v

    def new(self, man, date):
        """The place of a man who has yet to bat for the side (NEW)."""
        start, more, unknown, few = NEW
        had = self.records.habits(man, date) if self.records is not None else None
        return unknown if had is None else (few * (start + more * had[0]) + had[2]) / (few + had[1])

    def order(self, side, date, xi):
        """The eleven xi in their usual order, whatever the order of xi; of two with the same usual place the one who batted higher over the years comes
        first."""
        key = {}
        for p in xi:
            v, long = self._means(side, p, date)
            key[p] = (self.new(p, date),) * 2 + (p,) if np.isnan(v) else (v, long, p)
        return sorted(xi, key=lambda p: key[p])


def slots(key, proc=None):
    """The usual places of every man of a format."""
    from models.intl import workload
    return Slots(pd.read_parquet((FORMATS[key].proc if proc is None else proc) / "frame.parquet", columns=["match_id", "date", "inn", "bat_team", "batter", "bat_pos"]),
                 records=workload.on_record())


# %% the eleven of a match
def eleven(row, side):
    """The men who started for a side: a team sheet lists replacements last."""
    return json.loads(row.players).get(side, [])[:11]
