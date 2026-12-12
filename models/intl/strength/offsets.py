"""Walk-forward team offsets and home scale in the simulator's units, from residuals against the frozen ball model.

Parameters (theta): a common level (scoring, wicket), the home scale less one, and per team a batting offset and a
conceding offset, each on the two shock axes. An innings of team T batting against U, with gradient G (2 x 2) and
home-scale derivative h (2), has expected residual

    E[r] = G (level + bat[T] + conc[U]) + (homeScale - 1) h

so teamAdj for side X batting against Y is level + bat[X] + conc[Y] (positive scoring axis: more runs; positive
wicket axis: more wickets lost). theta is a ridge GLS fit of past innings, weighted by age (half-life) and by
source: the pricing fold's own model on the months before its cut-off (in sample, weight alpha: the refit has
absorbed part of these) and on its held-out window up to the match (weight 1). Noise per innings is the sampling
variance plus the held-out shock covariance (models/intl/static/conditions/shocks.json).

A match is priced only with innings of matches whose last day is before its first day.
"""
# %% imports
import itertools
import json

import numpy as np
import pandas as pd

from models.intl import config
from models.intl.backtest import folds

SHOCKS = config.ROOT / "models" / "intl" / "static" / "conditions" / "shocks.json"
L_DEFAULT = {"L_match": [[0.0948, 0], [0.0951, 0.0787]], "L_side": [[0.0926, 0], [0.2009, 0.1015]], "L_inn": [[0.1718, 0], [-0.0224, 0]]}
# prior SDs (log-odds) per parameter group: level, home scale, team batting and conceding; tuned by `prior` multiplier
PRIOR_SD = dict(level=0.10, home=0.5, team=np.array([0.05, 0.10]))


def shock_cov():
    L = json.loads(SHOCKS.read_text())["recommended"] if SHOCKS.exists() else L_DEFAULT
    return sum(np.asarray(v) @ np.asarray(v).T for v in L.values())


# %% design
def arrays(g, S=None):
    """G, noise covariance, residual and home derivative per innings (numpy, n x 2 x 2 / n x 2)."""
    S = shock_cov() if S is None else S
    G = np.stack([np.stack([g["g_rr"], g["g_rw"]], -1), np.stack([g["g_wr"], g["g_ww"]], -1)], 1)
    V = np.stack([np.stack([g["vr"], g["vrw"]], -1), np.stack([g["vrw"], g["vw"]], -1)], 1)
    Om = V + G @ S @ G.transpose(0, 2, 1)
    r = np.stack([g["runs"] - g["xr"], g["w"] - g["xw"]], -1)
    h = np.stack([g["h_r"], g["h_w"]], -1)
    return G, Om, r, h


def design(g, teams, G, h, home=True, team=True, level=True):
    """n x 2 x p design: columns level (2), home (1), bat per team (2T), conc per team (2T)."""
    n, T = len(g), len(teams)
    X = np.zeros((n, 2, 3 + 4 * T))
    if level:
        X[:, :, 0:2] = G
    if home:
        X[:, :, 2] = h
    if team:
        ti = {t: k for k, t in enumerate(teams)}
        bi, ci = g["bat"].map(ti).to_numpy(), g["bowl"].map(ti).to_numpy()
        for k in range(n):
            X[k, :, 3 + 2 * bi[k]:5 + 2 * bi[k]] = G[k]
            X[k, :, 3 + 2 * T + 2 * ci[k]:5 + 2 * T + 2 * ci[k]] = G[k]
    return X


def prior_prec(T, mult=1.0, home_sd=None):
    sd = np.concatenate([[PRIOR_SD["level"]] * 2, [home_sd or PRIOR_SD["home"]], np.tile(PRIOR_SD["team"] * mult, 2 * T)])
    return np.diag(1 / sd ** 2)


def solve(X, Oi, r, w, Lam, mean0=None):
    """Weighted ridge GLS: argmin sum w (r - X t)' Oi (r - X t) + (t - m)' Lam (t - m). Returns (theta, posterior cov)."""
    XtO = np.einsum("nji,njk->nik", X, Oi) * w[:, None, None]
    A = np.einsum("nik,nkl->il", XtO, X) + Lam
    b = np.einsum("nik,nk->i", XtO, r)
    if mean0 is not None:
        b = b + Lam @ mean0
    C = np.linalg.inv(A)
    return C @ b, C


# %% walk-forward
def walk(held, ins, matches, half_life=365.0, alpha=1.0, prior=1.0, home=True, team=True, level=True, home_sd=None,
         carry=False):
    """Pre-match theta for every held-out match. held/ins: innings tables (data.held_out / data.in_sample);
    matches: match_id -> (date, last_date). carry: also use held-out innings of earlier folds (their own models)
    besides the pricing fold's in-sample window. Returns {match_id: (theta, teams)}."""
    S = shock_cov()
    teams = sorted(set(held["bat"]) | set(held["bowl"]) | set(ins["bat"]) | set(ins["bowl"]))
    Lam = prior_prec(len(teams), prior, home_sd)
    allr = pd.concat([held.assign(src="held"), ins.assign(src="ins")], ignore_index=True)
    allr = allr.merge(matches[["match_id", "last_date"]], on="match_id", how="left")
    G, Om, r, h = arrays(allr, S)
    X = design(allr, teams, G, h, home, team, level)
    Oi = np.linalg.inv(Om)
    last = allr["last_date"].to_numpy()
    out = {}
    start = matches.set_index("match_id")["date"]
    for f in folds.FOLDS:
        mids = held.loc[held["fold"] == f, "match_id"].unique()
        own = (allr["fold"] == f).to_numpy()
        ins_f = own & (allr["src"] == "ins").to_numpy()
        held_f = own & (allr["src"] == "held").to_numpy()
        prev = (allr["src"] == "held").to_numpy() & (allr["fold"].map(folds.FOLDS.index) < folds.FOLDS.index(f)).to_numpy()
        for mid in mids:
            t = start[mid]
            use = ins_f | ((held_f | (prev if carry else False)) & (last < t))
            if carry:
                # an earlier fold's held-out innings that also sit in this fold's in-sample window are counted once
                use &= ~(prev & allr["match_id"].isin(allr.loc[ins_f, "match_id"]).to_numpy())
            age = (t - allr["date"]).dt.days.to_numpy()
            w = np.where(use, 0.5 ** (age / half_life) * np.where(ins_f, alpha, 1.0), 0.0)
            k = w > 1e-4
            th, _ = solve(X[k], Oi[k], r[k], w[k], Lam)
            out[mid] = th
    return out, teams


def team_adj(theta, teams, bat, bowl):
    """[s, w] shift for `bat` batting against `bowl` (level + bat + conc), as opts.teamAdj takes."""
    T = len(teams)
    ti = {t: k for k, t in enumerate(teams)}
    v = theta[0:2].copy()
    if bat in ti:
        v += theta[3 + 2 * ti[bat]:5 + 2 * ti[bat]]
    if bowl in ti:
        v += theta[3 + 2 * T + 2 * ti[bowl]:5 + 2 * T + 2 * ti[bowl]]
    return v


# %% predictive score of the innings residuals
def predictive(held, thetas, teams, S=None, home=True):
    """Per held-out match: Gaussian log-likelihood gain of its innings residuals with the pre-match offsets against
    none (innings treated as independent with the per-innings noise; a screening score, not the match price)."""
    S = shock_cov() if S is None else S
    G, Om, r, h = arrays(held, S)
    X = design(held, teams, G, h, home)
    Oi = np.linalg.inv(Om)
    th = np.stack([thetas[m] for m in held["match_id"]])
    mu = np.einsum("nip,np->ni", X, th)
    q0 = np.einsum("ni,nij,nj->n", r, Oi, r)
    e = r - mu
    q1 = np.einsum("ni,nij,nj->n", e, Oi, e)
    return pd.Series(-0.5 * (q1 - q0), index=held.index).groupby(held["match_id"].to_numpy()).sum()


GRID = dict(half_life=(180.0, 365.0, 730.0, 1460.0), alpha=(0.0, 0.5, 1.0), prior=(0.5, 1.0, 2.0))


def grid_scores(held, ins, matches, carry=False, grid=GRID, **kw):
    """Predictive gain per match for every grid point: DataFrame (match x setting)."""
    cols = {}
    for hl, a, p in itertools.product(grid["half_life"], grid["alpha"], grid["prior"]):
        th, teams = walk(held, ins, matches, hl, a, p, carry=carry, **kw)
        cols[(hl, a, p)] = predictive(held, th, teams)
    return pd.DataFrame(cols)


def lofo_pick(scores, fold_of):
    """Setting chosen on the other folds for each fold, and the left-out gains. Returns (gain per match, picks)."""
    out, picks = pd.Series(index=scores.index, dtype=float), {}
    f = fold_of.reindex(scores.index)
    for k in f.unique():
        m = (f == k).to_numpy()
        best = scores[~m].sum().idxmax()
        picks[k] = best
        out[m] = scores.loc[m, best]
    return out, picks
