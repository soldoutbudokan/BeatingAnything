"""What a man is expected to bowl, from what was known on the morning of a match.

Two things say so: what he bowled in the last matches his side picked him for, recent ones counting more, and what he has bowled in all
cricket over the three years before. The second weighs as much as half a match of the side's latest, so it decides for a man the side has
not picked lately and hardly matters for one who plays every week. It is counted as the share of a front-line bowler's work in each kind of
cricket; a man without a match on record is taken for what men at his place in the batting order are. In Tests a spinner's weight is then
moved to what sides bowl in that part of the world (models/intl/plans.py).

The constants come from the matches of 2006 to 2014. On those of 2015 to 2018 the plans gave the wrong man 12.8% of a side's overs in Tests
and 13.8% in ODIs. The rules before them gave him 13.2% and 13.6%, but those had been told which newcomers bowled on the day
(reports/cricket-fresh-eyes-2026-12-22.md).

    from models.intl import workload
    d = workload.table("odi")          # one row per man of every eleven since 2004: what was expected, and what he bowled
    workload.weights(d)                # his usual overs by phase (ODIs) or share of the side's overs in each phase (Tests)
"""
# %% imports
import functools
import json
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl.config import FORMATS, REGION, ROOT

FIRST = {"odi": "2004-01-01", "test": "2008-01-01"}      # the first matches a table has
LAST = 30              # matches of the side that count ...
HALF_LIFE = 6.0        # ... one this many matches older counting half
YEARS = 3              # how far back his record in all cricket goes
MATCHES = 0.5          # how many of the side's latest matches that record weighs as much as
FULL = {"TEST": 30.0, "FC": 30.0, "ODI": 8.5, "LA": 8.5, "T20": 3.4}     # overs a match of a front-line bowler in each kind of cricket
MOST = 20              # matches of one kind that count
FRONT = {"odi": 9.3, "test": 0.21}       # what such a man then bowls for his side: overs of fifty, or his share of the overs
POWER = {"odi": 0.75, "test": 1.0}       # how that falls with less work elsewhere
PLACE = {"odi": (.05, .1, .15, .2, .2, .25, .4, .6, .85, .9, .9), "test": (0., .05, .15, .2, .2, .25, .3, .85, .95, .95, .95)}   # by batting place
MIX = {"odi": {False: (.33, .51, .16), True: (.03, .86, .11)}, "test": {False: (1.2, .95, .8), True: (.6, 1.15, 1.3)}}     # pace, spin: by phase
MEN, LEAST = 8, {"odi": 0.3, "test": 0.01}       # a plan has at most so many men, each with at least these usual overs, or this share of them
PHASE = {"odi": np.array([0.2, 0.6, 0.2]), "test": np.array([0.341, 0.458, 0.201])}      # share of all overs bowled in each phase


# %% his record in all cricket
class Records:
    """Overs bowled by every man in every match on record (models/intl/records.py)."""

    def __init__(self, table=None):
        if table is None:
            table = ROOT / "data" / "processed" / "intl" / "records.parquet"
        if isinstance(table, (str, Path)):
            table = pd.read_parquet(table, columns=["p", "n", "side", "family", "match_id", "last", "place"])
        t = table.assign(family=table["family"].astype(str), o=np.where(table["side"].astype(str) == "bowl", table["n"], 0) / 6.0,
                         place=table["place"] if "place" in table else np.nan)
        t = t.groupby(["p", "match_id", "family", "last"], sort=False, observed=True, as_index=False).agg(o=("o", "sum"), place=("place", "max"))
        t = t.sort_values(["p", "last"], kind="stable")
        self.men = {p: (g["last"].to_numpy(), g["o"].to_numpy(), g["family"].to_numpy(), g["place"].to_numpy(float)) for p, g in t.groupby("p", sort=False)}

    def work(self, man, date, key):
        """(work, matches) over the YEARS before `date`: his overs a match in each kind of cricket as a share of a front-line bowler's,
        times the matches."""
        if man not in self.men:
            return 0.0, 0
        last, overs, family, _ = self.men[man]
        date = pd.Timestamp(date)
        a, z = np.searchsorted(last, [np.datetime64(date - pd.DateOffset(years=YEARS)), np.datetime64(date)])
        s, n = 0.0, 0
        for c in FULL:
            o = overs[a:z][family[a:z] == c]
            if len(o):
                k = min(len(o), MOST)
                s, n = s + k * min(o.mean() / FULL[c], 1.0) ** POWER[key], n + k
        return s, n

    def habits(self, man, date, half=5.0):
        """(his overs as a share of a front-line bowler's, the weight of the matches he went in to bat in, the sum of his places in them, weighted), of
        matches over before `date` in all cricket, one `half` matches older counting half; None without a match."""
        last, overs, family, place = self.men.get(man, (np.array([], "datetime64[ns]"),) * 4)
        z = int(np.searchsorted(last, np.datetime64(pd.Timestamp(date))))
        if not z:
            return None
        w, x = 0.5 ** (np.arange(z)[::-1] / half), place[:z]
        full, bat = np.array([FULL[c] for c in family[:z]]), ~np.isnan(x)
        return float(w @ np.minimum(overs[:z] / full, 1.0) / w.sum()), float(w[bat].sum()), float(w[bat] @ x[bat])


@functools.lru_cache(1)
def on_record():
    """The records of this machine, read once."""
    return Records()


def level(work, place, key):
    """The share of a front-line bowler's work expected of a man: his record's (work, matches), and one match of a man who bats at `place`."""
    return (PLACE[key][min(max(int(place), 1), 11) - 1] + work[0]) / (1 + work[1])


def expected(work, place, spin, key):
    """[3] overs by phase (ODIs) or shares of the side's overs in each phase (Tests) that his record and his place in the order point to."""
    return FRONT[key] * level(work, place, key) * np.array(MIX[key][bool(spin)])


def usual(w, total, exp):
    """His use by the side (w: the weight of the matches it picked him for; total: what he bowled in them, weighted) with what is
    expected of him."""
    return (np.asarray(total, float) + MATCHES * np.asarray(exp, float)) / (w + MATCHES)


# %% what his side has asked of him
def bowled(f, key):
    """{(match, side): {man: [3]}}: overs by phase (ODIs) or shares of the side's overs in each phase (Tests), from legal deliveries, for
    the innings on full terms."""
    f = f[f["legal"] & (f["whole"] if key == "odi" and "whole" in f else True)]
    n = f.groupby(["match_id", "bowl_team", "bowler", "phase"], observed=True).size()
    out = {}
    for (i, t, p, ph), k in n.items():
        out.setdefault((str(i), str(t)), {}).setdefault(p, np.zeros(3))[int(ph)] = k
    for q in out.values():
        tot = 6.0 if key == "odi" else np.maximum(sum(q.values()), 1)
        for p in q:
            q[p] = q[p] / tot
    return out


def recent(sheets):
    """{man: (weight, [3])}: how much the side's last LAST matches (oldest first: the eleven, {man: [3]}) say about each man it picked,
    and what he bowled in them, weighted."""
    out = {}
    for k, (xi, got) in enumerate(reversed(sheets[-LAST:])):
        w = 0.5 ** (k / HALF_LIFE)
        for p in xi:
            a = out.setdefault(p, [0.0, np.zeros(3)])
            a[0], a[1] = a[0] + w, a[1] + w * got.get(p, 0.0)
    return out


# %% every eleven
def table(key, first=None, proc=None, records=None, slots=None, named=None):
    """One row per man of every eleven since `first`, with what was known before the match: his batting place by the usual order (slots:
    models.intl.orders.Slots), the weight of the matches his side picked him for (w) and his mean in them (u0-u2, NaN when it had not), his
    record's level in all cricket and what it points to (e0-e2). Then what he bowled (b0-b2: balls by phase) and `whole`: the innings was
    on full terms. named: {(match, side): eleven}, elevens to ask about in place of the ones that played; the matches after them still
    build on who did play."""
    from models.intl.orders import Slots
    proc = FORMATS[key].proc if proc is None else Path(proc)
    first = pd.Timestamp(FIRST[key] if first is None else first)
    m = pd.read_parquet(proc / "matches.parquet").sort_values(["date", "match_id"]).reset_index(drop=True)
    f = pd.read_parquet(proc / "frame.parquet", columns=["match_id", "date", "inn", "bat_team", "batter", "bat_pos", "bowl_team", "bowler", "phase", "legal"]
                        + (["whole"] if key == "odi" else []))
    records = on_record() if records is None else records
    slots = Slots(f, records=records) if slots is None else slots
    got = bowled(f, key)
    lg = f[f["legal"]].groupby(["match_id", "bowl_team", "bowler", "phase"], observed=True).size()
    balls = {}
    for (i, t, p, ph), k in lg.items():
        balls.setdefault((str(i), str(t)), {}).setdefault(p, np.zeros(3))[int(ph)] = k
    spin = pd.read_parquet(proc / "styles.parquet")["bowl_group"].eq("spin").to_dict()
    side, rows = {}, []
    for r in m.itertuples():
        i = str(r.match_id)
        for t, xi in json.loads(r.players).items():
            xi, mine = xi[:11], balls.get((i, t))
            if len(xi) < 11 or not mine:
                continue
            if r.date >= first:
                had = recent(side.get(t, []))
                for k, p in enumerate(slots.order(t, r.date, xi if named is None else named.get((i, t), xi))):
                    w, u = had.get(p, (0.0, None))
                    lv = records.work(p, r.date, key)
                    rows.append((i, r.date, t, p, bool(spin.get(p, False)), REGION.get(r.country, "other"), t == r.country, k + 1, w,
                                 *(u / w if w else [np.nan] * 3), level(lv, k + 1, key), *expected(lv, k + 1, spin.get(p, False), key), *mine.get(p, np.zeros(3)), (i, t) in got))
            if (i, t) in got:
                side.setdefault(t, []).append((xi, got[i, t]))
    cols = ["match_id", "date", "side", "player", "spin", "region", "home", "slot", "w", "u0", "u1", "u2", "level", "e0", "e1", "e2", "b0", "b1", "b2", "whole"]
    return pd.DataFrame(rows, columns=cols)


def weights(d):
    """[n, 3]: `usual` for every row of a table."""
    w = d["w"].to_numpy(float)[:, None]
    return usual(w, w * np.nan_to_num(d[["u0", "u1", "u2"]].to_numpy(float)), d[["e0", "e1", "e2"]].to_numpy(float))


def attack(q, key):
    """The men of a plan, who bowls most first: q is {man: [3] usual overs by phase, or share of the side's overs in each}."""
    load = {p: float(np.sum(v)) if key == "odi" else float(np.dot(PHASE[key], v)) for p, v in q.items()}
    return sorted((p for p in q if load[p] >= LEAST[key]), key=lambda p: (-load[p], p))[:MEN]


def new_role(place, spin):
    """The role of a bowler the model has no rating for, by the fit's rule for a man who has yet to bowl (prep.bowl_roles): where he bats."""
    return f"{'spin' if spin else 'pace'}_{'part' if place <= 5 else 'reg' if place <= 7 else 'front'}"


# %% how close a plan came
def score(d, p, key):
    """How far plans p were from the overs bowled, over whole sides: the share of the overs given to the wrong man (in all, and phase by
    phase), the correlation over all eleven, and the error and bias in the spinners' share. One row a side."""
    k, sides = pd.factorize(pd.MultiIndex.from_frame(d[["match_id", "side"]]))
    tot, b = np.zeros((len(sides), 3)), d[["b0", "b1", "b2"]].to_numpy(float)
    np.add.at(tot, k, p)
    ph, all_ = np.zeros((len(sides), 3)), np.bincount(k, b.sum(1))
    np.add.at(ph, k, b)
    q = p / np.maximum(tot[k], 1e-12)
    x, y = q @ PHASE[key], b.sum(1) / np.maximum(all_[k], 1)
    s = d["spin"].to_numpy(bool)
    by = np.bincount(k, np.abs(q * ph[k] - b).sum(1)) / 2 / np.maximum(all_, 1)
    return pd.DataFrame({"wrong": np.bincount(k, np.abs(x - y)) / 2, "wrong_phase": by, "spin_error": np.abs(np.bincount(k, (x - y) * s)), "spin_bias": np.bincount(k, (x - y) * s)},
                        index=pd.MultiIndex.from_tuples(sides, names=["match_id", "side"]))
