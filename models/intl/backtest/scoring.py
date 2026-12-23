"""Scoring held-out match forecasts. Plain functions on arrays so they can be tested on small inputs.

Conventions: side A is the home side when there is one; res is "A", "B", "draw" or "tie"; a two-way forecast
is P(A wins | the match is decided); "decided" means res is A or B.
"""
# %% imports
import numpy as np
import pandas as pd
from scipy.optimize import minimize, minimize_scalar

from models.intl.config import CLASSES, FULL_MEMBERS

CLIP = 1e-4
WICKET, RUNOUT = CLASSES.index("wicket"), CLASSES.index("runout")
BINS = (0.5, 0.6, 0.7, 0.8, 0.9, 1.0001)


# %% proper scores
def logit(p):
    p = np.clip(np.asarray(p, float), CLIP, 1 - CLIP)
    return np.log(p / (1 - p))


def ll2(p, y):
    """Two-way log loss (natural log), probabilities clipped to [1e-4, 1 - 1e-4]."""
    p = np.clip(np.asarray(p, float), CLIP, 1 - CLIP)
    y = np.asarray(y, float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def ll2_each(p, y):
    p = np.clip(np.asarray(p, float), CLIP, 1 - CLIP)
    y = np.asarray(y, float)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def ll3_each(pa, pb, pd_, res):
    """Three-way log loss per match (a tie is scored as neither side winning: the draw column)."""
    res = np.asarray(res)
    p = np.where(res == "A", pa, np.where(res == "B", pb, pd_))
    return -np.log(np.clip(np.asarray(p, float), CLIP, 1))


def brier2(p, y):
    return float(np.mean((np.asarray(p, float) - np.asarray(y, float)) ** 2))


def brier3(pa, pb, pd_, res):
    """Multi-class Brier score (sum over the three outcomes, 0 best, 2 worst)."""
    res = np.asarray(res)
    o = np.column_stack([res == "A", res == "B", (res != "A") & (res != "B")]).astype(float)
    p = np.column_stack([pa, pb, pd_]).astype(float)
    return float(np.mean(((p - o) ** 2).sum(1)))


def two_way(pa, pb):
    """P(A wins | decided) from three-way probabilities."""
    pa, pb = np.asarray(pa, float), np.asarray(pb, float)
    s = pa + pb
    return np.where(np.isnan(s), np.nan, np.where(s > 0, pa / np.where(s > 0, s, 1), 0.5))


# %% calibration
def favourite(p, y):
    """(mean quoted chance of the favourite, share of favourites that won)."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    return float(np.maximum(p, 1 - p).mean()), float(np.where(p >= 0.5, y, 1 - y).mean())


def calibration_table(p, y, bins=BINS):
    """Favourites grouped by their quoted chance: n, mean quoted, share won."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    fav, won = np.maximum(p, 1 - p), np.where(p >= 0.5, y, 1 - y)
    rows = []
    for lo, hi in zip(bins[:-1], bins[1:]):
        k = (fav >= lo) & (fav < hi)
        rows.append({"bin": f"{int(100 * lo)}-{int(round(100 * min(hi, 1)))}%", "n": int(k.sum()),
                     "said": float(fav[k].mean()) if k.any() else np.nan, "won": float(won[k].mean()) if k.any() else np.nan})
    return pd.DataFrame(rows)


def temper(p, y):
    """Scale on the log-odds minimising two-way log loss (below 1: the forecasts are too extreme). (scale, loss)."""
    lo, y = logit(p), np.asarray(y, float)
    r = minimize_scalar(lambda s: ll2(1 / (1 + np.exp(-s * lo)), y), bounds=(0.05, 3), method="bounded")
    return float(r.x), float(r.fun)


def temper_lofo(p, y, groups):
    """Log-odds scale fitted on the other folds and applied to each fold. (per-match losses, scale per fold)."""
    p, y, g = np.asarray(p, float), np.asarray(y, float), np.asarray(groups)
    out, scales = np.full(len(p), np.nan), {}
    if len(pd.unique(g)) < 2:
        return out, scales
    for k in pd.unique(g):
        m = g == k
        s, _ = temper(p[~m], y[~m])
        scales[k] = s
        out[m] = ll2_each(1 / (1 + np.exp(-s * logit(p[m]))), y[m])
    return out, scales


# %% stacking
def _nll(beta, X, y):
    z = X @ beta
    return np.mean(np.logaddexp(0, z) - y * z)


def _grad(beta, X, y):
    z = X @ beta
    return X.T @ (1 / (1 + np.exp(-z)) - y) / len(y)


def logistic(X, y):
    """Unpenalised logistic regression coefficients (no intercept unless X has a constant column)."""
    X, y = np.asarray(X, float), np.asarray(y, float)
    return minimize(_nll, np.zeros(X.shape[1]), args=(X, y), jac=_grad, method="BFGS").x


def stack(cols, y, groups, const=False):
    """Logistic blend of forecasters' log-odds. Returns dict(coef, se, in-sample loss, per-match LOFO losses)."""
    X = np.column_stack([logit(c) for c in cols])
    if const:
        X = np.column_stack([np.ones(len(X)), X])
    y, g = np.asarray(y, float), np.asarray(groups)
    b = logistic(X, y)
    pr = 1 / (1 + np.exp(-(X @ b)))
    H = (X * (pr * (1 - pr))[:, None]).T @ X
    se = np.sqrt(np.diag(np.linalg.pinv(H)))
    oos = np.full(len(y), np.nan)
    for k in (pd.unique(g) if len(pd.unique(g)) > 1 else []):
        m = g == k
        z = X[m] @ logistic(X[~m], y[~m])
        oos[m] = np.logaddexp(0, z) - y[m] * z
    return dict(coef=b, se=se, ll=float(_nll(b, X, y)), lofo=oos)


# %% paired bootstrap
def paired_bootstrap(loss_a, loss_b, n=10000, seed=0, groups=None, level=95.0):
    """Mean of loss_a - loss_b over matches with a 95% bootstrap interval, or another `level` (matches resampled with
    replacement; with groups, whole groups are resampled). Negative = a is better."""
    d = np.asarray(loss_a, float) - np.asarray(loss_b, float)
    rng = np.random.default_rng(seed)
    if groups is None:
        idx = rng.integers(0, len(d), size=(n, len(d)))
        bs = d[idx].mean(1)
    else:
        g = np.asarray(groups)
        keys = pd.unique(g)
        sums = np.array([d[g == k].sum() for k in keys])
        cnts = np.array([(g == k).sum() for k in keys])
        pick = rng.integers(0, len(keys), size=(n, len(keys)))
        bs = sums[pick].sum(1) / cnts[pick].sum(1)
    lo, hi = np.percentile(bs, [50 - level / 2, 50 + level / 2])
    return dict(diff=float(d.mean()), lo=float(lo), hi=float(hi), p_a_better=float((bs < 0).mean()))


# %% first-innings totals
def pinball(qs, levels, y):
    """Mean quantile (pinball) loss over the given quantiles; twice it approximates the CRPS. qs: n x len(levels)."""
    qs, y = np.asarray(qs, float), np.asarray(y, float)[:, None]
    tau = np.asarray(levels, float)[None, :]
    u = y - qs
    return np.mean(np.maximum(tau * u, (tau - 1) * u), axis=1)


def innings_loss(d, sides=("A", "B"), suffix="t1{}"):
    """Per match, the mean loss (runs) of the 5, 25, 50, 75 and 95% points quoted for each side's first innings: twice the quantile loss, so
    near the CRPS. A side without a first innings is left out; NaN if neither had one."""
    out = []
    for s in sides:
        c = suffix.format(s)
        loss = 2 * pinball(d[[f"q{q:02d}_{c}" for q in (5, 25, 50, 75, 95)]].to_numpy(float), (0.05, 0.25, 0.5, 0.75, 0.95), d[c])
        out.append(np.where(d[c].notna(), loss, np.nan))
    n = np.sum([~np.isnan(x) for x in out], axis=0)
    return np.where(n > 0, np.nansum(out, axis=0) / np.maximum(n, 1), np.nan)


def crps_normal(mu, sd, y):
    """CRPS of a normal forecast (closed form)."""
    from scipy.stats import norm
    mu, sd, y = (np.asarray(a, float) for a in (mu, sd, y))
    z = (y - mu) / sd
    return sd * (z * (2 * norm.cdf(z) - 1) + 2 * norm.pdf(z) - 1 / np.sqrt(np.pi))


def totals_table(d, qcols=("q05", "q25", "q50", "q75", "q95"), levels=(0.05, 0.25, 0.5, 0.75, 0.95)):
    """First-innings totals of both sides stacked: bias (forecast minus actual), MAE, SD ratio, pinball and
    normal CRPS, and the share of totals inside the 5-95% and 25-75% ranges."""
    rows = []
    for s in ("A", "B"):
        k = d[f"t1{s}"].notna()
        g = d[k]
        rows.append(pd.DataFrame({"y": g[f"t1{s}"], "mu": g[f"x_t1{s}"], "sd": g.get(f"sd_t1{s}"),
                                  **{q: g.get(f"{q}_t1{s}") for q in qcols}}))
    t = pd.concat(rows, ignore_index=True)
    out = dict(n=len(t), bias=float((t.mu - t.y).mean()), mae=float((t.mu - t.y).abs().mean()))
    if t["sd"].notna().all():
        out["sd_ratio"] = float(np.sqrt(((t.y - t.mu) ** 2).mean()) / t.sd.mean())
        out["crps_normal"] = float(crps_normal(t.mu, t.sd, t.y).mean())
    if all(t[q].notna().all() for q in qcols):
        out["pinball"] = float(pinball(t[list(qcols)].to_numpy(), levels, t.y).mean())
        out["in_90"] = float(((t.y >= t[qcols[0]]) & (t.y <= t[qcols[-1]])).mean())
        out["in_50"] = float(((t.y >= t[qcols[1]]) & (t.y <= t[qcols[-2]])).mean())
    return out


# %% by team
def by_team(d, pa, pb):
    """Per team (home and away): matches, expected wins, wins and a z-score, from three-way win probabilities."""
    rows = []
    for side in ("A", "B"):
        p = pa if side == "A" else pb
        g = pd.DataFrame({"team": d[side].to_numpy(), "where": np.where(d["home"].to_numpy() == "A", "home" if side == "A" else "away", "neutral"),
                          "p": np.asarray(p, float), "w": (d["res"].to_numpy() == side).astype(float)})
        rows.append(g)
    g = pd.concat(rows)
    t = g.groupby(["team", "where"]).agg(n=("p", "size"), exp=("p", "sum"), wins=("w", "sum"), var=("p", lambda x: (x * (1 - x)).sum()))
    t["z"] = (t["wins"] - t["exp"]) / np.sqrt(t["var"].clip(lower=1e-9))
    return t.drop(columns="var").reset_index()


# %% held-out deliveries
def calibration(P, r, total, folds):
    """The chances P (deliveries, outcomes) against what the deliveries r brought. total: the runs each was expected to bring, extras included."""
    y = r["y"].to_numpy()
    ll = float(-np.mean(np.log(np.clip(P[np.arange(len(y)), y], 1e-12, 1))))
    freq = np.bincount(y, minlength=len(CLASSES)) / len(y)
    cls = []
    for k, c in enumerate(CLASSES):
        pk, obs = P[:, k], (y == k).astype(float)
        lo, hi = np.quantile(pk, [0.2, 0.8])
        top, bot = pk >= hi, pk <= lo
        cls.append({"cls": c, "pred": float(pk.mean()), "obs": float(obs.mean()), "slope": float(pk[top].mean()),
                    "slope_obs": float(obs[top].mean()), "lo": float(pk[bot].mean()), "lo_obs": float(obs[bot].mean())})
    inn = pd.DataFrame({"k": r["match_id"].astype(str) + "|" + r["inn"].astype(str), "x": total,
                        "a": r["runs_total"].to_numpy(), "w": P[:, WICKET] + P[:, RUNOUT],
                        "wa": np.isin(y, [WICKET, RUNOUT])}).groupby("k").sum()
    # the same check split by who is playing: matches between full members, and matches with an associate side
    fm = (r["bat_team"].astype(str).isin(FULL_MEMBERS) & r["bowl_team"].astype(str).isin(FULL_MEMBERS)).to_numpy()
    groups = []
    for lab, msk in (("Between full members", fm), ("With an associate side", ~fm)):
        if msk.sum() < 2000:
            continue
        xr, xw = total[msk].sum(), (P[msk][:, WICKET] + P[msk][:, RUNOUT]).sum()
        ar, aw = r.loc[msk, "runs_total"].sum(), np.isin(y[msk], [WICKET, RUNOUT]).sum()
        groups.append({"group": lab, "balls": int(msk.sum()), "runs_ratio": float(xr / ar), "wkts_ratio": float(xw / aw),
                       "logloss": float(-np.mean(np.log(np.clip(P[msk][np.arange(int(msk.sum())), y[msk]], 1e-12, 1))))})
    return {"logloss": ll, "logloss_marginal": float(-np.mean(np.log(freq[y]))), "n_balls": int(len(y)), "folds": folds,
            "classes": cls, "groups": groups, "innings_runs_expected": float(inn["x"].mean()), "innings_runs_actual": float(inn["a"].mean()),
            "innings_wkts_expected": float(inn["w"].mean()), "innings_wkts_actual": float(inn["wa"].mean())}
