"""How much spin a Test side bowls in each part of the world.

A man's weight in each phase of the ball's life (new ball, middle, old ball) is his usual share of the side's overs
(models/intl/workload.py). Spinners' weights are then multiplied by a factor for the part of the world, for home and away sides: a
spinner's share in his last Tests at home in Galle says too much about his overs in Leeds. The factors are fitted on matches before a
cut-off, so a walk-forward fold and the published build use the same code. Chosen on the Tests of 2015 to 2018
(reports/cricket-fresh-eyes-2026-12-22.md, part C). In ODIs the usual overs already give spinners their share, to within two hundredths.

    from models.intl import plans
    d = plans.table()                          # one row per man of every XI since 2010
    f = plans.spin_factors(d, "2019-01-01")    # {region: {"home": [3], "away": [3]}} from the matches before then
    plans.weights(d, f)
"""
# %% imports
import numpy as np
import pandas as pd
from scipy.optimize import minimize

from models.intl import workload

FIRST = "2010-01-01"
HALF_LIFE = 6.0                # years, for the weight of a match in the fit of the spin factors
RIDGE = 2.0                    # pulls the log factors towards zero, in tens of overs
REGIONS = ("asia", "sena", "other")


RULE = "2026-12-23"            # the day the backtests' rule for plans, batting orders and new men's roles last changed; kept with each simulation


def table(proc=None, first=FIRST, records=None):
    """workload.table for the Tests since `first`."""
    return workload.table("test", first, proc, records)


def cells(d):
    """0 for a man who is no spinner, else 1 + 2 x region + home."""
    g = np.array([REGIONS.index(x) for x in d["region"]]) * 2 + d["home"].to_numpy(int)
    return np.where(d["spin"].to_numpy(bool), g + 1, 0)


def weights(d, factors=None):
    """workload.weights for every row of a table, with the spin factors."""
    out = workload.weights(d)
    if factors:
        a = np.vstack([np.ones(3)] + [factors[r][h] for r in REGIONS for h in ("away", "home")])
        out = out * a[cells(d)]
    return out


# %% the spin factors
def spin_factors(d, before):
    """Factor on spinners' weights by region, home or away and phase, from the matches of a table before a date: the likelihood of
    who bowled each over, with recent matches counting more."""
    before = pd.Timestamp(before)
    d = d[d["date"] < before].reset_index(drop=True)
    w = weights(d)
    ok = w.sum(1) > 0
    d, w = d[ok].reset_index(drop=True), w[ok]
    g, k = cells(d), pd.MultiIndex.from_frame(d[["match_id", "side"]]).factorize()[0]
    n = d[["b0", "b1", "b2"]].to_numpy(float) / 60.0   # tens of overs: the overs of one spell are not separate choices
    n = np.where(w > 0, n, 0.0) * (0.5 ** ((before - d["date"]).dt.days.to_numpy() / 365.25 / HALF_LIFE))[:, None]
    size = k.max() + 1

    def total(a):
        out = np.zeros((size, 3))
        np.add.at(out, k, a)
        return out[k]
    nt = total(n)

    def loss(x):
        s = x.reshape(6, 3)
        z = w * np.exp(np.vstack([np.zeros(3), s])[g])
        p = z / np.maximum(total(z), 1e-12)
        gs = np.zeros((7, 3))
        np.add.at(gs, g, nt * p - n)
        return -(n * np.log(np.maximum(p, 1e-12))).sum() + 0.5 * RIDGE * (s ** 2).sum(), (gs[1:] + RIDGE * s).ravel()
    s = np.exp(minimize(loss, np.zeros(18), jac=True, method="L-BFGS-B").x.reshape(6, 3)).round(3).tolist()
    return {r: {"away": s[2 * i], "home": s[2 * i + 1]} for i, r in enumerate(REGIONS)}


# %% for a backtest
class Before:
    """What every man of an eleven was expected to bowl on the morning of its match: workload.weights, in Tests with the spinners' factors
    fitted on matches before `cut`."""

    def __init__(self, key, cut=None, proc=None, d=None):
        first = FIRST if key == "test" else (pd.Timestamp(cut) if cut is not None else None)
        d = workload.table(key, first, proc) if d is None else d
        w = weights(d, spin_factors(d, cut) if key == "test" and cut is not None else None)
        self.known = {}
        for m, t, p, u in zip(d["match_id"].astype(str), d["side"], d["player"], w):
            self.known.setdefault((m, t), {})[p] = u.tolist()

    def shares(self, match_id, side, order):
        """{man: [3]} for the men of `order`; empty for a side with no earlier match."""
        q = self.known.get((str(match_id), side), {})
        return {p: q[p] for p in order if p in q}
