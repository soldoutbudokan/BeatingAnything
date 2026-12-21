"""Draws in Tests: the model's draw chance against the market's draw price and against what happened.

    python reports/cricket-test-draws-2026-12-21.py        (the declared tests; this module holds the pieces)

Declared in reports/cricket-test-draws-declaration-2026-12-21.md, results in reports/cricket-test-draws-2026-12-21.md.

  frame()        one row per held-out Test of a backtest entry: the pre-toss and toss-known draw chance, the
                 result, the host, overs bowled, the simulator's mean overs, and rain (the GFS run public 24 hours
                 before day one and the ground's rain record).
  priced()       the rows with a consensus draw price at one information state, with the model's draw chance the
                 scorer compares it to (toss known where the price saw the toss).
  pb_pvalue()    exact Poisson-binomial test of a draw count against a set of draw chances.
  scan_pvalue()  the same allowing for the block of Tests having been picked because it stood out.
  draw_stack()   logistic regression of drawn on forecasters' draw log-odds, with leave-one-out losses.
"""
# %% imports
import warnings

import numpy as np
import pandas as pd
from scipy.stats import chi2

from models.intl.backtest import scoring
from models.intl.config import ROOT

FULL_BALLS = 2100          # 350 overs: a draw at or beyond this is not put down to time lost
DAY_BALLS = 540            # 90 overs
MATCHES = ROOT / "data" / "processed" / "intl" / "test" / "matches.parquet"


# %% scores
def clip(p, eps=1e-6):
    return np.clip(np.asarray(p, float), eps, 1 - eps)


def draw_losses(p, y):
    """Per-Test (log loss, Brier) of a draw chance p against drawn (1) or not (0)."""
    p, y = clip(p), np.asarray(y, float)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p)), (p - y) ** 2


def with_draw(pa, pb, d):
    """(pA, pB, pD) with the draw chance replaced by d and the two sides sharing the rest in their old proportion."""
    pa, pb, d = (np.asarray(v, float) for v in (pa, pb, d))
    t = pa / np.maximum(pa + pb, 1e-12)
    return (1 - d) * t, (1 - d) * (1 - t), d


# %% noise
def pb_pmf(p):
    """Distribution of the number of draws when Test i is drawn with chance p[i], independently."""
    f = np.ones(1)
    for q in np.asarray(p, float):
        f = np.convolve(f, [1 - q, q])
    return f


def pb_pvalue(p, k):
    """Two-sided exact p-value: the chance of a count at least as far from its expectation as k."""
    f = pb_pmf(p)
    mu = float(np.sum(p))
    n = np.arange(len(f))
    return float(f[np.abs(n - mu) >= abs(k - mu) - 1e-9].sum())


def max_surplus(y, p, width):
    """Largest (drawn - said) summed over any run of `width` consecutive Tests. y may be (sims, n)."""
    d = np.asarray(y, float) - np.asarray(p, float)
    c = np.concatenate([np.zeros(d.shape[:-1] + (1,)), np.cumsum(d, axis=-1)], axis=-1)
    return (c[..., width:] - c[..., :-width]).max(axis=-1)


def scan_pvalue(p, y, width, n_sim=20000, seed=0):
    """(surplus of the last `width` Tests, largest surplus of any such run, p-value of the last block's surplus
    against the largest surplus anywhere when draws follow p)."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    sims = np.random.default_rng(seed).random((n_sim, len(p))) < p
    last = float((y - p)[-width:].sum())
    return last, float(max_surplus(y, p, width)), float((max_surplus(sims, p, width) >= last - 1e-9).mean())


# %% stacking
def draw_stack(cols, y, loo=True):
    """Logistic regression of drawn on an intercept and the log-odds of each draw forecast in cols. Returns
    dict(coef, se, ins (per-Test in-sample loss), loo (per-Test loss with that Test left out of the fit))."""
    y = np.asarray(y, float)
    X = np.column_stack([np.ones(len(y)), *(scoring.logit(clip(c)) for c in cols)])
    b = scoring.logistic(X, y)
    z = X @ b
    pr = 1 / (1 + np.exp(-z))
    se = np.sqrt(np.diag(np.linalg.pinv((X * (pr * (1 - pr))[:, None]).T @ X)))
    out = dict(coef=b, se=se, ins=np.logaddexp(0, z) - y * z, loo=None)
    if loo:
        o = np.empty(len(y))
        for i in range(len(y)):
            m = np.arange(len(y)) != i
            zi = float(np.clip(X[i] @ scoring.logistic(X[m], y[m]), -30, 30))
            o[i] = np.logaddexp(0, zi) - y[i] * zi
        out["loo"] = o
    return out


def lr_p(small, big):
    """Likelihood-ratio p-value (1 df) of the bigger regression against the smaller one."""
    return float(chi2.sf(max(2 * (small["ins"].sum() - big["ins"].sum()), 0), 1))


def average_logodds(a, b, w=0.5):
    """Draw chance whose log-odds are w x a's + (1 - w) x b's."""
    return 1 / (1 + np.exp(-(w * scoring.logit(clip(a)) + (1 - w) * scoring.logit(clip(b)))))


# %% data
def rain_table():
    """Per Test: forecast wet hours and rain over the five scheduled days from the GFS run public 24 hours before
    day one (Tests from 2021), and the ground's usual wet hours on those days. The rain record is the published
    table, built from every year of weather: fine for describing, not for fitting a forecast."""
    from models.intl.weather import climatology as cl
    from models.intl.weather import gfs
    fc = gfs.load_tracked()
    fc = fc[fc["run"] == "d1"].assign(match_id=lambda d: d["match_id"].astype(str))
    out = fc.groupby("match_id").agg(fc_wet=("wet_hours_play", "sum"), fc_rain=("rain_play_mm", "sum"), fc_cloud=("cloud_play", "mean"),
                                     venue=("venue", "first"), day1=("date_local", "min")).reset_index()
    clim = cl.load()
    rows = []
    for r in out.itertuples():
        t = clim[clim["venue"] == r.venue]
        days = pd.date_range(r.day1, periods=5)
        per = t.groupby("period")["wet_hours"].mean()
        w = [per.get(cl.period_of(d), np.nan) for d in days]
        rows.append(float(np.sum(w)) if not np.isnan(w).any() else np.nan)
    return out.assign(clim_wet=rows)[["match_id", "fc_wet", "fc_rain", "fc_cloud", "clim_wet"]]


def frame(entry="adopted:lofo16", fold_list=None, base=None, rain=True):
    """One row per held-out Test of the entry, oldest first."""
    from models.intl.backtest import report, simulate
    v, s = report.parse(entry)
    x = simulate.load_sims(v, s, fold_list, base)
    x["match_id"] = x["match_id"].astype(str)
    keep = ["match_id", "date", "fold", "A", "B", "country", "venue", "home", "res", "overs", "x_overs",
            "p_A", "p_B", "p_draw", "q_A", "q_B", "q_draw"]
    x = x[keep].copy()
    x["drawn"] = (~x["res"].isin(["A", "B"])).astype(float)
    m = pd.read_parquet(MATCHES, columns=["match_id", "n_days", "m_legal", "last_date"]).assign(match_id=lambda d: d["match_id"].astype(str))
    x = x.merge(m, on="match_id", how="left")
    if rain:
        x = x.merge(rain_table(), on="match_id", how="left")
    return x.sort_values(["date", "match_id"]).reset_index(drop=True)


def priced(F, prices, state="close"):
    """F's rows with a consensus draw price at `state`: mkt_d and mkt_two (the market's), mod_d, mod_A, mod_B
    (the model's, toss known where the price saw the toss), feeds (how many odds feeds priced the draw)."""
    from models.intl.market import score
    o = score.orient(prices, F)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)   # medians of Tests no three-way book priced
        c = score.consensus(o)
    c = c[(c["state"] == state) & c["pD"].notna()]
    nf = o[o["pD"].notna() & (o["state"] == state)].groupby("match_id")["feed"].nunique().rename("draw_feeds")
    x = F.merge(c[["match_id", "pD", "two", "toss"]].rename(columns={"pD": "mkt_d", "two": "mkt_two"}), on="match_id")
    x = x.merge(nf, on="match_id", how="left")
    t = x["toss"].to_numpy(bool)
    for k, n in (("draw", "mod_d"), ("A", "mod_A"), ("B", "mod_B")):
        x[n] = np.where(t, x[f"q_{k}"], x[f"p_{k}"]).astype(float)
    return x.sort_values(["date", "match_id"]).reset_index(drop=True)
