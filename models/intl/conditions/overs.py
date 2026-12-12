"""Overs available in a Test by ground and month, tested walk-forward against the published by-country curve.

A drawn Test shows the overs it had room for; a Test with a result only shows that it had at least that many
(right-censored). Kaplan-Meier curves are built at each level (pooled, country, ground, ground x month, country x
month) and shrunk level by level toward the one above: S = w S_raw + (1 - w) S_parent, w = n / (n + k).

A rain index (share of ODIs at the same ground and month cut short by rain before the cut-off, shrunk toward the
country and month) can tilt the curve: S = S_base ** exp(beta * (x - x_country)).

Scoring: each held-out Test is scored on the overs available (a draw at T: probability of A in T's 10-over bin;
a result at T: probability of A >= T) and on the draw (time-only draw chance P(N > A), where N, the overs a result
needs, has its own Kaplan-Meier curve with draws censored, by country, the same for every time model).

    python -m models.intl.conditions.overs           # walk-forward table, writes the static time table
"""
# %% imports
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
STATIC = ROOT / "models/intl/static/conditions"
TEST = ROOT / "data/processed/intl/test"
ODI = ROOT / "data/processed/intl/odi"
NOM = 450
GRID = np.arange(NOM + 1)
SINCE = "2010-01-01"
K_COUNTRY = 40.0          # the published model's shrinkage toward the pooled curve
K_GRID = [5.0, 15.0, 40.0, 120.0, np.inf]
FLOOR = 0.005             # every model's curve is mixed with this much of a uniform 0-450 so no event has probability 0


# %% data
def load_tests(path=TEST):
    m = pd.read_parquet(path / "matches.parquet")
    g = pd.read_csv(STATIC / "grounds.csv")[["venue", "wx_point"]]
    m = m.merge(g, on="venue", how="left")
    m["T"] = np.clip(np.round(m["m_legal"].to_numpy() / 6).astype(int), 1, NOM)
    m["draw"] = (m["result"].astype(str) == "draw").to_numpy()
    m["month"] = m["date"].dt.month
    m["year"] = m["date"].dt.year
    m["ground"] = m["venue"].astype(str)
    m["gm"] = m["ground"] + "|" + m["month"].astype(str)
    m["cm"] = m["country"].astype(str) + "|" + m["month"].astype(str)
    return m.sort_values("date").reset_index(drop=True)


def load_odis(path=ODI):
    o = pd.read_parquet(path / "matches.parquet")
    o["hit"] = (o["reduced"] | (o["result"].astype(str) == "no result")).astype(float)
    o["month"] = o["date"].dt.month
    o["ground"] = o["venue"].astype(str)
    return o


# %% Kaplan-Meier, vectorised over groups
def km_groups(t, ev, codes, n_groups, w=None):
    """S[g, k] = P(A > k) for k = 0..NOM by group (weighted if w is given); also the group sizes (sum of weights)."""
    w = np.ones(len(t)) if w is None else np.asarray(w, float)
    C = np.zeros((n_groups, NOM + 2))
    E = np.zeros((n_groups, NOM + 2))
    np.add.at(C, (codes, t), w)
    np.add.at(E, (codes, t), w * ev.astype(float))
    R = np.cumsum(C[:, ::-1], axis=1)[:, ::-1]            # at risk: t >= k
    with np.errstate(divide="ignore", invalid="ignore"):
        h = np.where(R > 0, E / np.where(R > 0, R, 1.0), 0.0)
    S = np.cumprod(1.0 - h, axis=1)[:, : NOM + 1]
    return S, C.sum(axis=1)


def km(t, ev, w=None):
    S, _ = km_groups(np.asarray(t, int), np.asarray(ev, bool), np.zeros(len(t), int), 1, w)
    return S[0]


def level_curves(train, key):
    keys = train[key].astype(str).to_numpy()
    u, codes = np.unique(keys, return_inverse=True)
    S, n = km_groups(train["T"].to_numpy(), train["draw"].to_numpy(), codes, len(u), train.get("wt"))
    return {k: (S[i], n[i]) for i, k in enumerate(u)}


def shrink(S_raw, n, S_parent, k):
    if S_raw is None or not np.isfinite(k):
        return S_parent
    w = n / (n + k)
    return w * S_raw + (1 - w) * S_parent


# %% models
def predict_curves(train, test, levels, ks):
    """levels: list of column names below the pooled curve, e.g. ["country", "ground", "gm"]; ks the matching k."""
    pooled = km(train["T"], train["draw"], train.get("wt"))
    tabs = [level_curves(train, lv) for lv in levels]
    out = np.empty((len(test), NOM + 1))
    for i, r in enumerate(test.itertuples(index=False)):
        S = pooled
        for lv, tab, k in zip(levels, tabs, ks):
            raw = tab.get(str(getattr(r, lv)))
            S = shrink(raw[0], raw[1], S, k) if raw is not None else S
        out[i] = S
    return out


def tilt(S, x, beta):
    """Proportional-hazards tilt of survival curves by a covariate x (one per row)."""
    return np.clip(S, 1e-12, 1.0) ** np.exp(beta * np.asarray(x))[:, None]


# %% scoring
def floor(S):
    return (1 - FLOOR) * S + FLOOR * (1 - GRID / NOM)


def loglik(S, T, draw):
    """Per-match log-likelihood of the overs available: draw -> A in T's 10-over bin; result -> A >= T."""
    S = floor(S)
    T = np.asarray(T, int)
    lo = (np.ceil(T / 10).astype(int) - 1) * 10
    hi = np.minimum(lo + 10, NOM)
    idx = np.arange(len(T))
    p_bin = S[idx, lo] - np.where(hi >= NOM, 0.0, S[idx, hi])
    p_surv = S[idx, T - 1]
    return np.where(draw, np.log(np.maximum(p_bin, 1e-12)), np.log(np.maximum(p_surv, 1e-12)))


def pmf(S):
    p = np.empty_like(S)
    p[:, 0] = 1 - S[:, 0]
    p[:, 1:] = S[:, :-1] - S[:, 1:]
    p[:, -1] += S[:, -1]                                    # survivors past NOM get NOM
    return p


def draw_prob(S_A, S_N):
    """Time-only draw chance: the overs a result needs (N) exceed the overs available (A)."""
    return np.clip((pmf(floor(S_A)) * S_N).sum(axis=1), 1e-4, 1 - 1e-4)


def n_curves(train, test):
    """Overs a result needs: events are results, draws censored. By country, k = 40."""
    tr = train.assign(draw=~train["draw"])
    return predict_curves(tr, test, ["country"], [K_COUNTRY])


# %% rain index from ODIs
def rain_index(odis, before, k=5.0):
    """Share of ODIs cut short (reduced or no result) by ground and month, shrunk to country x month, then country,
    then pooled; ODIs before the cut-off only. Returns a function (country, ground, month) -> share."""
    o = odis[odis["date"] < before]
    pool = o["hit"].mean()
    c = o.groupby("country")["hit"].agg(["sum", "count"])
    cm = o.groupby(["country", "month"])["hit"].agg(["sum", "count"])
    gm = o.groupby(["ground", "month"])["hit"].agg(["sum", "count"])

    def f(country, ground, month):
        x = pool
        if country in c.index:
            s, n = c.loc[country]
            x = (s + k * x) / (n + k)
        if (country, month) in cm.index:
            s, n = cm.loc[(country, month)]
            x = (s + k * x) / (n + k)
        if (ground, month) in gm.index:
            s, n = gm.loc[(ground, month)]
            x = (s + k * x) / (n + k)
        return x

    return f


def logit(p):
    p = np.clip(p, 1e-3, 1 - 1e-3)
    return np.log(p / (1 - p))


def add_rain(df, f):
    x = np.array([logit(f(r.country, r.ground, r.month)) for r in df.itertuples(index=False)])
    return df.assign(rx=x)


def fit_beta(train, S_train):
    """ML slope of the tilt on training matches (their own in-sample curves)."""
    from scipy.optimize import minimize_scalar
    xc = train["rx"] - train.groupby("country")["rx"].transform("mean")

    def nll(b):
        return -loglik(tilt(S_train, xc, b), train["T"], train["draw"]).sum()

    return float(minimize_scalar(nll, bounds=(-3, 3), method="bounded").x), xc


# %% model specs
MODELS = {
    "M0_country": (["country"], [K_COUNTRY], []),
    "M1_pooled": ([], [], []),
    "M2_ground": (["country", "ground"], [K_COUNTRY, None], ["ground"]),
    "M3_country_month": (["country", "cm"], [K_COUNTRY, None], ["cm"]),
    "M4_ground_month": (["country", "ground", "gm"], [K_COUNTRY, None, None], ["ground", "gm"]),
}


def tune(train, levels, ks, free, first_inner=2013):
    """Pick the free k's by leave-one-year-out log-likelihood on training years only."""
    if not free:
        return ks
    idx = [i for i, k in enumerate(ks) if k is None]
    grids = np.array(np.meshgrid(*[K_GRID] * len(idx))).reshape(len(idx), -1).T
    years = sorted(y for y in train["year"].unique() if y >= first_inner)
    best, best_ll = None, -np.inf
    for g in grids:
        kk = list(ks)
        for j, v in zip(idx, g):
            kk[j] = v
        ll = 0.0
        for y in years:
            tr, te = train[train["year"] != y], train[train["year"] == y]
            ll += loglik(predict_curves(tr, te, levels, kk), te["T"], te["draw"]).sum()
        if ll > best_ll:
            best, best_ll = kk, ll
    return best


def recency(train, cut, half_life):
    """Weights 0.5 ** (age in years / half-life); inf = equal weights."""
    if not np.isfinite(half_life):
        return train.drop(columns=["wt"], errors="ignore")
    age = (pd.Timestamp(cut) - train["date"]).dt.days / 365.25
    return train.assign(wt=0.5 ** (age / half_life))


H_GRID = [2.0, 4.0, 8.0, np.inf]


def tune_half_life(m, cut, levels, ks, n_inner=3):
    """Half-life chosen by forward chaining over the n_inner years before the cut-off (training data only)."""
    best, best_ll = None, -np.inf
    y0 = pd.Timestamp(cut).year
    for H in H_GRID:
        ll = 0.0
        for y in range(y0 - n_inner, y0):
            c = pd.Timestamp(f"{y}-01-01")
            tr = recency(m[(m["date"] >= SINCE) & (m["date"] < c)], c, H)
            te = m[(m["date"] >= c) & (m["date"] < pd.Timestamp(f"{y + 1}-01-01"))]
            ll += loglik(predict_curves(tr, te, levels, ks), te["T"], te["draw"]).sum()
        if ll > best_ll:
            best, best_ll = H, ll
    return best


# %% walk-forward
def walk_forward(m, odis, years=range(2015, 2027)):
    rows = []
    for y in years:
        cut = pd.Timestamp(f"{y}-01-01")
        train = m[(m["date"] >= SINCE) & (m["date"] < cut)]
        test = m[(m["date"] >= cut) & (m["date"] < pd.Timestamp(f"{y + 1}-01-01"))]
        if not len(test):
            continue
        f = rain_index(odis, cut)
        train, test = add_rain(train, f), add_rain(test, f)
        SN = n_curves(train, test)
        res = {"match_id": test["match_id"].to_numpy(), "year": y, "T": test["T"].to_numpy(), "draw": test["draw"].to_numpy(),
               "country": test["country"].to_numpy(), "date": test["date"].to_numpy()}
        chosen = {}
        for name, (levels, ks, free) in MODELS.items():
            kk = tune(train, levels, ks, free)
            chosen[name] = kk
            S = predict_curves(train, test, levels, kk)
            res[f"ll_{name}"] = loglik(S, test["T"], test["draw"])
            res[f"pd_{name}"] = draw_prob(S, SN)
            if name in ("M0_country", "M4_ground_month"):
                S_tr = predict_curves(train, train, levels, kk)
                b, _ = fit_beta(train, S_tr)
                xc = test["rx"].to_numpy() - test["country"].map(train.groupby("country")["rx"].mean()).fillna(train["rx"].mean()).to_numpy()
                St = tilt(S, xc, b)
                nm = name + "+rain"
                res[f"ll_{nm}"] = loglik(St, test["T"], test["draw"])
                res[f"pd_{nm}"] = draw_prob(St, SN)
                chosen[nm] = b
        for name, levels in (("M5_country_recent", ["country"]), ("M6_pooled_recent", [])):
            ks = [K_COUNTRY] * len(levels)
            H = tune_half_life(m, cut, levels, ks)
            S = predict_curves(recency(train, cut, H), test, levels, ks)
            res[f"ll_{name}"] = loglik(S, test["T"], test["draw"])
            res[f"pd_{name}"] = draw_prob(S, SN)
            chosen[name] = H
        rows.append(pd.DataFrame(res))
        print(y, len(test), {k: (v if np.isscalar(v) else [None if x is None else float(x) for x in v]) for k, v in chosen.items()}, flush=True)
    return pd.concat(rows, ignore_index=True)


def summarise(r, base="M0_country"):
    names = [c[3:] for c in r.columns if c.startswith("ll_")]
    out = []
    for nm in names:
        d = r[f"ll_{nm}"] - r[f"ll_{base}"]
        pdk = r[f"pd_{nm}"]
        dl = -(r["draw"] * np.log(pdk) + (~r["draw"]) * np.log(1 - pdk))
        dl0 = -(r["draw"] * np.log(r[f"pd_{base}"]) + (~r["draw"]) * np.log(1 - r[f"pd_{base}"]))
        by_year = r.assign(d=d).groupby("year")["d"].sum()
        out.append({"model": nm, "n": len(r), "ll_mean": r[f"ll_{nm}"].mean(), "d_ll": d.mean(), "d_ll_se": d.std() / np.sqrt(len(d)),
                    "years_better": int((by_year > 0).sum()), "years": len(by_year),
                    "draw_logloss": dl.mean(), "d_draw_ll": (dl - dl0).mean(), "d_draw_se": (dl - dl0).std() / np.sqrt(len(d)),
                    "draw_quoted": pdk.mean(), "draw_actual": r["draw"].mean()})
    return pd.DataFrame(out)


# %% final table for the simulator
def final_table(m, levels=("country", "ground", "gm"), ks=None, n_q=40):
    """Quantile tables (40 equally likely overs values) by country, ground and ground|month, fitted on all Tests
    since SINCE. Same format as sim_params avail_q."""
    train = m[m["date"] >= SINCE]
    ks = ks or [K_COUNTRY, 40.0, 40.0]
    qs = (np.arange(n_q) + 0.5) / n_q

    def quant(S):
        cdf = 1 - S
        return [int(GRID[min(np.searchsorted(cdf, q, side="left"), NOM)]) if q < cdf[-1] else NOM for q in qs]

    out = {"_pooled": quant(km(train["T"], train["draw"]))}
    for depth in range(1, len(levels) + 1):
        lv = list(levels[:depth])
        keys = train.drop_duplicates(lv)[lv]
        S = predict_curves(train, keys, lv, ks[:depth])
        for k, s in zip(keys[lv[-1]].astype(str), S):
            out[k] = quant(s)
    return out


if __name__ == "__main__":
    m = load_tests()
    odis = load_odis()
    r = walk_forward(m, odis)
    r.to_parquet(ROOT / "data/processed/intl/test/conditions_overs_wf.parquet", index=False)
    pd.set_option("display.width", 200)
    print(summarise(r).round(4).to_string())
    print("2023-07 onward")
    print(summarise(r[r["date"] >= np.datetime64("2023-01-01")]).round(4).to_string())
