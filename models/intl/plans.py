"""Who bowls how much in a Test, from what was known on the morning of it.

A man's weight in each phase of the ball's life (new ball, middle, old ball) is his share of the side's overs in its recent
matches, else his own share over his last Tests, else his one-day overs scaled, else a newcomer's share (team.usual_share). A
man the side has picked and not used gets nothing, whatever he bowls in ODIs. Spinners' weights are then multiplied by a factor
for the part of the world, for home and away sides: a spinner's share in his last Tests at home in Galle says too much about
his overs in Leeds. The factors are fitted on matches before a cut-off, so a walk-forward fold and the published build use the
same code. Chosen on the Tests of 2015 to 2018 (reports/cricket-fresh-eyes-2026-12-22.md, part C).

    from models.intl import plans
    d = plans.table()                          # one row per man of every XI since 2010
    f = plans.spin_factors(d, "2019-01-01")    # {region: {"home": [3], "away": [3]}} from the matches before then
    plans.score(d, plans.weights(d, f))
"""
# %% imports
import json

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from models.intl.config import FORMATS, REGION
from models.intl.team import OWN_TESTS, USAGE_HALF_LIFE, USAGE_MATCHES, phase_balls, usual_share

FIRST = "2010-01-01"
ODI_MONTHS = 36                # how far back his one-day overs stand in when he has no Test
HALF_LIFE = 6.0                # years, for the weight of a match in the fit of the spin factors
RIDGE = 2.0                    # pulls the log factors towards zero, in tens of overs
REGIONS = ("asia", "sena", "other")
W3 = np.array([0.341, 0.458, 0.201])   # share of all Test overs bowled in each phase of the ball's life


# %% what was known before each match
def table(proc=None, first=FIRST):
    """One row per man of every XI in Tests since `first`: his usage for the side (u0-u2, NaN when it had not picked him), his own
    (o0-o2), his one-day overs, his batting slot, and the balls he bowled in each phase of the match (b0-b2)."""
    proc = FORMATS["test"].proc if proc is None else proc
    m = pd.read_parquet(proc / "matches.parquet").sort_values(["date", "match_id"]).reset_index(drop=True)
    f = pd.read_parquet(proc / "frame.parquet", columns=["match_id", "inn", "batter", "bat_pos", "bowl_team", "bowler", "phase", "legal"])
    bm, _ = phase_balls(f[f["legal"]])
    balls = {}
    for i, t, p, ph, n in zip(bm["match_id"], bm["bowl_team"].astype(str), bm["bowler"], bm["phase"], bm["balls"]):
        balls.setdefault((i, t), {}).setdefault(p, np.zeros(3))[ph] = n
    slot = f.groupby(["match_id", "batter"])["bat_pos"].min().to_dict()
    odi = pd.read_parquet((FORMATS["odi"].proc if proc == FORMATS["test"].proc else proc.parent / "odi") / "frame.parquet", columns=["match_id", "bowler", "legal", "date"])
    odi = odi[odi["legal"]].groupby(["bowler", "match_id"], observed=True).agg(n=("legal", "size"), date=("date", "first")).reset_index()
    odi = {p: (g["date"].to_numpy(), g["n"].to_numpy() / 6.0) for p, g in odi.sort_values("date").groupby("bowler", observed=True)}
    spin = pd.read_parquet(proc / "styles.parquet")["bowl_group"].eq("spin").to_dict()
    side, own, rows = {}, {}, []
    for r in m.itertuples():
        for t, xi in json.loads(r.players).items():
            xi, got = xi[:11], balls.get((r.match_id, t), {})
            if len(xi) < 11 or not got:
                continue
            tot = np.maximum(sum(got.values()), 1)
            y = {p: got.get(p, np.zeros(3)) / tot for p in set(xi) | set(got)}
            if r.date >= pd.Timestamp(first):
                u = {}
                for k, (names, shares) in enumerate(reversed(side.get(t, [])[-USAGE_MATCHES:])):
                    w = 0.5 ** (k / USAGE_HALF_LIFE)
                    for p in names:
                        a = u.setdefault(p, [0.0, np.zeros(3)])
                        a[0], a[1] = a[0] + w, a[1] + w * shares.get(p, 0.0)
                for p in xi:
                    mine, o = own.get(p, [])[-OWN_TESTS:], odi.get(p)
                    if o is not None:
                        q = (o[0] < np.datetime64(r.date)) & (o[0] >= np.datetime64(r.date - pd.DateOffset(months=ODI_MONTHS)))
                        o = float(o[1][q].mean()) if q.any() else None
                    rows.append((r.match_id, r.date, t, p, bool(spin.get(p, False)), REGION.get(r.country, "other"), t == r.country,
                                 slot.get((r.match_id, p), 12), o, *(u[p][1] / u[p][0] if p in u else [np.nan] * 3),
                                 *(np.mean(mine, 0) if mine else [np.nan] * 3), *got.get(p, np.zeros(3))))
            side.setdefault(t, []).append((xi, y))
            for p in xi:
                own.setdefault(p, []).append(y[p])
    cols = ["match_id", "date", "side", "player", "spin", "region", "home", "slot", "odi_overs"]
    return pd.DataFrame(rows, columns=cols + [c + str(k) for c in "uob" for k in range(3)])


def cells(d):
    """0 for a man who is no spinner, else 1 + 2 x region + home."""
    g = np.array([REGIONS.index(x) for x in d["region"]]) * 2 + d["home"].to_numpy(int)
    return np.where(d["spin"].to_numpy(bool), g + 1, 0)


def weights(d, factors=None):
    """usual_share for every row of a table, with the spin factors."""
    u, o = d[["u0", "u1", "u2"]].to_numpy(float), d[["o0", "o1", "o2"]].to_numpy(float)
    out = np.zeros((len(d), 3))
    for i, (spin, slot, overs) in enumerate(zip(d["spin"], d["slot"], d["odi_overs"])):
        w = usual_share(None if np.isnan(u[i, 0]) else u[i], None if np.isnan(o[i, 0]) else o[i], None if pd.isna(overs) else overs, spin, slot)
        if w is not None:
            out[i] = w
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


# %% how close a plan came
def score(d, p):
    """How far plans p were from the overs bowled, over whole sides: the share of the overs given to the wrong man, the correlation
    over all eleven, and the error and bias in the spinners' share."""
    k = pd.MultiIndex.from_frame(d[["match_id", "side"]]).factorize()[0]
    tot = np.zeros((k.max() + 1, 3))
    np.add.at(tot, k, p)
    x, y = (p / np.maximum(tot[k], 1e-12)) @ W3, d[["b0", "b1", "b2"]].to_numpy(float).sum(1)
    y = y / np.maximum(np.bincount(k, y)[k], 1)
    s = d["spin"].to_numpy(bool)
    sx, sy = np.bincount(k, x * s), np.bincount(k, y * s)
    return dict(sides=int(k.max() + 1), wrong=float(np.abs(x - y).sum() / 2 / (k.max() + 1)), corr=float(np.corrcoef(x, y)[0, 1]),
                spin_error=float(np.abs(sx - sy).mean()), spin_bias=float((sx - sy).mean()))
