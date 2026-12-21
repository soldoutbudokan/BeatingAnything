"""Two candidate fixes to the Test simulator's draw chance, scored walk-forward on the sixteen folds and on the
priced Tests. Declared in reports/cricket-test-draws-declaration-2026-12-21.md (part 2) before either was scored.

    BACKTEST_FOLDS=ext python reports/cricket-test-draws-2026-12-21.py fixes

  F1  half simulator, half the host's draw record: draw log-odds = the mean of the simulator's and those of a
      results-only draw rate by host country (Tests that ended before the fold's cut-off and started in the YEARS
      years before it, shrunk to the all-host rate with K pseudo-Tests).
  F2  draw log-odds = a + b x the simulator's, a and b fitted on the held-out Tests of earlier folds; the first
      folds (fewer than MIN_FIT earlier Tests) keep the simulator's.

Both leave the two-way price alone: the sides share what the draw leaves in the simulator's proportion.
"""
# %% imports
import numpy as np
import pandas as pd

from models.intl.backtest import folds, scoring
from models.intl.market import draws as D

YEARS = 8
K = 20.0
WEIGHT = 0.5
MIN_FIT = 60
HALVES = {"2019-22 folds": lambda f: f in folds.EARLY, "2023-26 folds": lambda f: f not in folds.EARLY}


# %% F1: the host's draw record
def results(path=None):
    """Every finished Test: match_id, date, last_date, country (the ground's), drawn."""
    m = pd.read_parquet(path or D.MATCHES, columns=["match_id", "date", "last_date", "country", "result"])
    m = m[m["result"].isin(["win", "draw", "tie"])].copy()
    m["drawn"] = (m["result"] != "win").astype(float)
    return m.sort_values(["date", "match_id"]).reset_index(drop=True)


def host_rates(m, cut, years=YEARS, k=K):
    """(rate by host, all-host rate) from Tests that ended before `cut` and started in the `years` years before
    it. A host's rate is (its draws + k x the all-host rate) / (its Tests + k)."""
    cut = pd.Timestamp(cut)
    w = m[(m["last_date"] < cut) & (m["date"] >= cut - pd.DateOffset(years=years))]
    if not len(w):
        raise ValueError(f"no finished Test in the {years} years before {cut.date()}")
    g = float(w["drawn"].mean())
    a = w.groupby("country")["drawn"].agg(["sum", "size"])
    return ((a["sum"] + k * g) / (a["size"] + k)).to_dict(), g


def blend(d, rate, w=WEIGHT):
    """Draw chance with log-odds (1 - w) x the simulator's + w x the record's."""
    return D.average_logodds(rate, d, w)


def f1(F, m=None, live=False):
    """Per Test: (the host's record rate, the blended pre-toss draw chance, the blended toss-known one). Frozen at
    the fold's cut-off, or with live=True using every Test that ended before the Test's first day."""
    m = results() if m is None else m
    rate = np.empty(len(F))
    cache = {}
    for i, r in enumerate(F.itertuples()):
        cut = r.date if live else folds.cut_of(r.fold)
        if cut not in cache:
            cache[cut] = host_rates(m, cut)
        h, g = cache[cut]
        rate[i] = h.get(r.country, g)
    return rate, blend(F["p_draw"].to_numpy(float), rate), blend(F["q_draw"].to_numpy(float), rate)


def fitted_f1(F, rate, fold_list):
    """F1 with both weights fitted (logistic, no intercept, on the two draw log-odds) on earlier folds' held-out
    Tests; the fixed half until MIN_FIT of them exist."""
    X = np.column_stack([scoring.logit(D.clip(F["p_draw"])), scoring.logit(D.clip(rate))])
    Xq = np.column_stack([scoring.logit(D.clip(F["q_draw"])), X[:, 1]])
    y = F["drawn"].to_numpy(float)
    p, q, W = np.empty(len(F)), np.empty(len(F)), {}
    for i, f in enumerate(fold_list):
        k, prev = (F["fold"] == f).to_numpy(), F["fold"].isin(fold_list[:i]).to_numpy()
        b = scoring.logistic(X[prev], y[prev]) if prev.sum() >= MIN_FIT else np.array([1 - WEIGHT, WEIGHT])
        W[f] = b.tolist()
        p[k], q[k] = 1 / (1 + np.exp(-X[k] @ b)), 1 / (1 + np.exp(-Xq[k] @ b))
    return p, q, W


# %% F2: recalibration on earlier folds
def f2(F, fold_list, min_fit=MIN_FIT):
    """(pre-toss draw chance, toss-known draw chance, coefficients by fold). Folds with fewer than min_fit earlier
    held-out Tests keep the simulator's chance."""
    lp, lq = scoring.logit(D.clip(F["p_draw"])), scoring.logit(D.clip(F["q_draw"]))
    y = F["drawn"].to_numpy(float)
    p, q, C = np.empty(len(F)), np.empty(len(F)), {}
    for i, f in enumerate(fold_list):
        k, prev = (F["fold"] == f).to_numpy(), F["fold"].isin(fold_list[:i]).to_numpy()
        b = scoring.logistic(np.column_stack([np.ones(prev.sum()), lp[prev]]), y[prev]) if prev.sum() >= min_fit else np.array([0.0, 1.0])
        C[f] = b.tolist()
        p[k], q[k] = 1 / (1 + np.exp(-(b[0] + b[1] * lp[k]))), 1 / (1 + np.exp(-(b[0] + b[1] * lq[k])))
    return p, q, C


# %% scoring
def _iv(d):
    from models.intl.market.score import boot_mean, fmt
    m, lo, hi = boot_mean(np.asarray(d, float))
    return dict(mean=m, lo=lo, hi=hi, n=int(len(d)), text=fmt(m, lo, hi))


def score_one(F, P, p, q, name):
    """The declared scores of one candidate. p, q: its pre-toss and toss-known draw chance on F's rows."""
    y = F["drawn"].to_numpy(float)
    base, cand = D.draw_losses(F["p_draw"], y), D.draw_losses(p, y)
    d = cand[0] - base[0]
    res = F["res"].to_numpy()
    l3 = lambda dd: scoring.ll3_each(*D.with_draw(F["p_A"], F["p_B"], dd), res)
    out = dict(name=name, n=len(F), said=float(np.mean(p)), said_simulator=float(F["p_draw"].mean()), drawn=float(y.mean()),
               three_way=float(l3(p).mean()), three_way_simulator=float(scoring.ll3_each(F["p_A"].to_numpy(float), F["p_B"].to_numpy(float),
                                                                                         F["p_draw"].to_numpy(float), res).mean()),
               minus_simulator=_iv(d), brier_minus_simulator=_iv(cand[1] - base[1]),
               halves={k: _iv(d[F["fold"].map(fn).to_numpy(bool)]) for k, fn in HALVES.items()},
               by_fold=[dict(fold=f, n=int(k.sum()), drawn=int(y[k].sum()), said_simulator=float(F.loc[k, "p_draw"].sum()), said=float(p[k].sum()),
                             diff=float(d[k].mean())) for f in pd.unique(F["fold"]) for k in [(F["fold"] == f).to_numpy()]])
    # priced Tests, the scorer's rule
    ix = F.set_index("match_id").index.get_indexer(P["match_id"])
    t = P["toss"].to_numpy(bool)
    c = np.where(t, q[ix], p[ix])
    yp = P["drawn"].to_numpy(float)
    lc, lm, lk = D.draw_losses(c, yp)[0], D.draw_losses(P["mod_d"], yp)[0], D.draw_losses(P["mkt_d"], yp)[0]
    rp = P["res"].to_numpy()
    three = lambda a, b, dd: scoring.ll3_each(np.asarray(a, float), np.asarray(b, float), np.asarray(dd, float), rp)
    mk3 = three((1 - P["mkt_d"]) * P["mkt_two"], (1 - P["mkt_d"]) * (1 - P["mkt_two"]), P["mkt_d"])
    out["priced"] = dict(n=len(P), drawn=int(yp.sum()), said=float(c.mean()), said_simulator=float(P["mod_d"].mean()), said_market=float(P["mkt_d"].mean()),
                         minus_simulator=_iv(lc - lm), draw_minus_market=_iv(lc - lk),
                         three_way_minus_market=_iv(three(*D.with_draw(P["mod_A"], P["mod_B"], c)) - mk3),
                         simulator_three_way_minus_market=_iv(three(P["mod_A"], P["mod_B"], P["mod_d"]) - mk3))
    r1 = out["minus_simulator"]["hi"] < 0
    r2 = out["priced"]["minus_simulator"]["mean"] <= 0
    r3 = all(v["mean"] <= 0.002 for v in out["halves"].values())
    out["rules"] = dict(interval_below_zero=bool(r1), priced_not_worse=bool(r2), neither_half_worse=bool(r3))
    out["passes"] = bool(r1 and r2 and r3)
    return out


def run(entry="adopted:lofo16"):
    from models.intl.market.prices import load_prices
    F = D.frame(entry, rain=False)
    P = D.priced(F, load_prices(None), "close")
    fl = [f for f in folds.FOLDS if f in set(F["fold"])]
    m = results()
    rate, p1, q1 = f1(F, m)
    _, p1l, q1l = f1(F, m, live=True)
    p1f, q1f, W = fitted_f1(F, rate, fl)
    p2, q2, C = f2(F, fl)
    # the declaration says "the first four folds"; its 60-Test rule gives five (the first four hold 58). The other reading:
    n4 = int(F["fold"].isin(fl[:4]).sum())
    p24, q24, C4 = f2(F, fl, min_fit=n4)
    out = {"F1": score_one(F, P, p1, q1, "half simulator, half host record (frozen at cut-off)"),
           "F2": score_one(F, P, p2, q2, "recalibrated on earlier folds"),
           "F1_live": score_one(F, P, p1l, q1l, "F1 with the record updated to each Test"),
           "F1_fitted": score_one(F, P, p1f, q1f, "F1 with weights fitted on earlier folds"),
           "F2_four_folds": dict(score_one(F, P, p24, q24, "F2 with only the first four folds unchanged"), min_fit=n4,
                                 unchanged_folds=[f for f, b in C4.items() if b == [0.0, 1.0]]),
           "F2_unchanged_folds": [f for f, b in C.items() if b == [0.0, 1.0]],
           "F1_weights": W, "F2_coefficients": C,
           "record": dict(mean_rate=float(rate.mean()), min=float(rate.min()), max=float(rate.max()),
                          record_alone=_iv(D.draw_losses(rate, F["drawn"])[0] - D.draw_losses(F["p_draw"], F["drawn"])[0]))}
    for k in ("F1_live", "F1_fitted"):
        out[k]["passes"] = None   # reported, not tested
    return out
