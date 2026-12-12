"""Size and shape of the conditions shocks on held-out Tests: do they differ by host country, and are they normal?

Input: held-out per-ball residuals of the walk-forward folds (each fold's ratings were fitted before its cut-off;
only the six months after the cut-off are used). Each innings of a match between full members becomes a residual
vector r = (runs - expected, wickets - expected) with its sampling covariance V and gradient sum Gs (2 x 2, the
change in r per unit log-odds shock on the scoring and wicket axes). The model for a match:

    Cov(r_i, r_j) = Gs_i (S_match + [same side] S_side + [same innings] S_inn) Gs_j' + [i = j] V_i

Sizes are moment estimates (as in the published model, but on held-out data). Tests:
  size:  host-country sizes shrunk toward pooled, against pooled; Gaussian log-likelihood, leave one fold out.
  shape: skewness and kurtosis of standardised match and innings residuals against a normal simulation;
         a two-scale normal mixture scored leave one fold out against the normal.

    python -m models.intl.conditions.shocks [resid_dir]
"""
# %% imports
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
STATIC = ROOT / "models/intl/static/conditions"
RESID_DIR = Path("/tmp/claude-0/s/150086931710/scratchpad/wf")
CACHE = ROOT / "data/processed/intl/test/conditions_innings_resid.parquet"
FOLDS = {"h2023a": "2023-01-01", "f2023": "2023-07-01", "h2024a": "2024-01-01", "f2024": "2024-07-01",
         "h2025a": "2025-01-01", "f2025": "2025-07-01", "h2026a": "2026-01-01", "h2026b": "2026-07-01"}
FULL = ["Australia", "Bangladesh", "England", "India", "Ireland", "New Zealand", "Pakistan", "South Africa", "Sri Lanka",
        "West Indies", "Zimbabwe"]
K_GRID = [5.0, 15.0, 40.0, 120.0, np.inf]
SUMS = ["n", "rr", "rw", "vr", "vw", "vrw", "g_rr", "g_wr", "g_rw", "g_ww"]


# %% innings table
def innings_table(d):
    d = d[d["bat_team"].astype(str).isin(FULL) & d["bowl_team"].astype(str).isin(FULL)]
    d = d.assign(rr=d["runs_total"] - d["xr"], rw=d["w"] - d["xw"], n=1.0, t=d["bat_team"].astype(str))
    g = d.groupby(["match_id", "inn", "t"], observed=True)[SUMS].sum().reset_index()
    meta = d.drop_duplicates("match_id").set_index("match_id")[["date", "country", "venue", "fold"]]
    g = g.join(meta, on="match_id")
    for c in ("country", "venue", "fold"):
        g[c] = g[c].astype(str)
    return g[g["n"] >= 60].reset_index(drop=True)


def load_innings(resid_dir=RESID_DIR):
    if CACHE.exists():
        return pd.read_parquet(CACHE)
    parts = []
    for f, cut in FOLDS.items():
        d = pd.read_parquet(Path(resid_dir) / f"resid_{f}.parquet")
        lo = pd.Timestamp(cut)
        d = d[(d["date"] >= lo) & (d["date"] < lo + pd.DateOffset(months=6))].assign(fold=f)
        parts.append(innings_table(d))
    g = pd.concat(parts, ignore_index=True)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    g.to_parquet(CACHE, index=False)
    return g


# %% moment estimates (as models/intl/ratings.py and the scratch decomposition, per subset)
def _psd(S):
    S = (S + S.T) / 2
    val, vec = np.linalg.eigh(S)
    return (vec * np.clip(val, 0, None)) @ vec.T


def moments(g):
    """Raw (unclipped) residual-space moments; returned so subsets can be pooled by summing."""
    Ct = np.array([[(g["rr"] ** 2 - g["vr"]).sum(), (g["rr"] * g["rw"] - g["vrw"]).sum()],
                   [0.0, (g["rw"] ** 2 - g["vw"]).sum()]])
    Ct[1, 0] = Ct[0, 1]
    pairs = g.merge(g, on="match_id", suffixes=("_a", "_b"))
    pairs = pairs[pairs["inn_a"] < pairs["inn_b"]]

    def cross(p):
        c = np.array([[(p["rr_a"] * p["rr_b"]).sum(), (p["rr_a"] * p["rw_b"] + p["rw_a"] * p["rr_b"]).sum() / 2],
                      [0.0, (p["rw_a"] * p["rw_b"]).sum()]])
        c[1, 0] = c[0, 1]
        return c, float((p["n_a"] * p["n_b"]).sum())

    (Cm, dm), (Cs, ds) = cross(pairs[pairs["t_a"] != pairs["t_b"]]), cross(pairs[pairs["t_a"] == pairs["t_b"]])
    G = np.array([[g["g_rr"].sum(), g["g_rw"].sum()], [g["g_wr"].sum(), g["g_ww"].sum()]])
    return {"Ct": Ct, "dt": float((g["n"] ** 2).sum()), "Cm": Cm, "dm": dm, "Cs": Cs, "ds": ds, "G": G, "n": float(g["n"].sum()),
            "matches": g["match_id"].nunique()}


def sizes(mo):
    """Shock covariances (log-odds) from moments: match, side within match, innings."""
    Gi = np.linalg.inv(mo["G"] / mo["n"])
    z = lambda C: Gi @ C @ Gi.T
    Cm = mo["Cm"] / max(mo["dm"], 1e-9)
    Cs = mo["Cs"] / max(mo["ds"], 1e-9) if mo["ds"] > 0 else Cm
    Ct = mo["Ct"] / mo["dt"]
    return {"match": _psd(z(Cm)), "side": _psd(z(Cs - Cm)), "inn": _psd(z(Ct - Cs))}


def shrink_sizes(S_group, n_group, S_pool, k):
    if not np.isfinite(k):
        return S_pool
    w = n_group / (n_group + k)
    return {c: w * S_group[c] + (1 - w) * S_pool[c] for c in S_pool}


# %% Gaussian likelihood of a match's innings residuals
def match_blocks(g):
    """Per match: residual vector (2 per innings), sampling covariance, gradient blocks and side labels."""
    out = []
    for mid, d in g.groupby("match_id", sort=False):
        r = d[["rr", "rw"]].to_numpy().ravel()
        V = np.zeros((2 * len(d), 2 * len(d)))
        Gs = []
        for i, x in enumerate(d.itertuples(index=False)):
            V[2 * i:2 * i + 2, 2 * i:2 * i + 2] = [[x.vr, x.vrw], [x.vrw, x.vw]]
            Gs.append(np.array([[x.g_rr, x.g_rw], [x.g_wr, x.g_ww]]))
        out.append({"match_id": mid, "r": r, "V": V, "G": Gs, "t": d["t"].to_numpy(), "country": d["country"].iloc[0],
                    "venue": d["venue"].iloc[0], "fold": d["fold"].iloc[0]})
    return out


def shock_cov(b, S, scale_match=1.0, scale_all=1.0):
    k = len(b["G"])
    C = np.zeros((2 * k, 2 * k))
    for i in range(k):
        for j in range(k):
            Z = scale_match * S["match"] + (S["side"] if b["t"][i] == b["t"][j] else 0) + (S["inn"] if i == j else 0)
            C[2 * i:2 * i + 2, 2 * j:2 * j + 2] = b["G"][i] @ (scale_all * Z) @ b["G"][j].T
    return C


def mvn_logpdf(r, C):
    L = np.linalg.cholesky(C + 1e-9 * np.eye(len(r)))
    a = np.linalg.solve(L, r)
    return -0.5 * a @ a - np.log(np.diag(L)).sum() - 0.5 * len(r) * np.log(2 * np.pi)


def match_ll(b, S, **kw):
    return mvn_logpdf(b["r"], b["V"] + shock_cov(b, S, **kw))


# %% size test: by country vs pooled, leave one fold out
def group_sizes(g_train, key):
    pool = sizes(moments(g_train))
    out = {}
    for c, d in g_train.groupby(key):
        if d["match_id"].nunique() >= 3:
            out[c] = (sizes(moments(d)), d["match_id"].nunique())
    return pool, out


def size_for(b, key, pool, grp, k):
    x = grp.get(b[key])
    return shrink_sizes(x[0], x[1], pool, k) if x is not None else pool


def tune_k(g_train, blocks_train, key):
    folds = sorted(g_train["fold"].unique())
    best, best_ll = np.inf, -np.inf
    for k in K_GRID:
        ll = 0.0
        for f in folds:
            pool, grp = group_sizes(g_train[g_train["fold"] != f], key)
            ll += sum(match_ll(b, size_for(b, key, pool, grp, k)) for b in blocks_train if b["fold"] == f)
        if ll > best_ll:
            best, best_ll = k, ll
    return best


def size_test(g, key="country", published=None):
    blocks = match_blocks(g)
    rows = []
    for f in FOLDS:
        gt = g[g["fold"] != f]
        bt = [b for b in blocks if b["fold"] != f]
        k = tune_k(gt, bt, key)
        pool, grp = group_sizes(gt, key)
        for b in blocks:
            if b["fold"] != f:
                continue
            row = {"fold": f, "match_id": b["match_id"], "country": b["country"], "k": k,
                   "ll_pool": match_ll(b, pool), "ll_group": match_ll(b, size_for(b, key, pool, grp, k)),
                   "ll_group_k15": match_ll(b, size_for(b, key, pool, grp, 15.0)),
                   "ll_none": match_ll(b, {c: np.zeros((2, 2)) for c in pool})}
            if published is not None:
                row["ll_published"] = match_ll(b, published)
            rows.append(row)
    return pd.DataFrame(rows)


def published_sizes(path=ROOT / "docs/models/test/data/sim_params.json"):
    sh = json.loads(Path(path).read_text())["shock"]
    Lm, Li = np.array(sh["L_match"]), np.array(sh["L_inn"])
    return {"match": Lm @ Lm.T, "side": np.zeros((2, 2)), "inn": Li @ Li.T}


# %% shape: standardised residuals against a normal simulation
def standardised(blocks, S):
    """Match level: sum of all innings residuals, each axis over its sd. Innings level: each innings, each axis."""
    um, ui = [], []
    for b in blocks:
        C = b["V"] + shock_cov(b, S)
        k = len(b["G"])
        A = np.zeros((2, 2 * k))
        for i in range(k):
            A[:, 2 * i:2 * i + 2] = np.eye(2)
        s, Cs = A @ b["r"], A @ C @ A.T
        um.append(s / np.sqrt(np.diag(Cs)))
        ui.extend((b["r"].reshape(k, 2) / np.sqrt(np.diag(C).reshape(k, 2))).tolist())
    return np.array(um), np.array(ui)


def skew_kurt(x):
    x = (x - x.mean(0)) / x.std(0)
    return (x ** 3).mean(0), (x ** 4).mean(0) - 3


def normal_band(blocks, S, n_sim=400, seed=7):
    rng = np.random.default_rng(seed)
    chol = [np.linalg.cholesky(b["V"] + shock_cov(b, S) + 1e-9 * np.eye(len(b["r"]))) for b in blocks]
    stats = []
    for _ in range(n_sim):
        sim = [dict(b, r=L @ rng.standard_normal(len(b["r"]))) for b, L in zip(blocks, chol)]
        um, ui = standardised(sim, S)
        stats.append(np.concatenate([*skew_kurt(um), *skew_kurt(ui)]))
    return np.array(stats)


def mixture_ll(b, S, s, pi, lam, which):
    kw = (lambda c: {"scale_match": c}) if which == "match" else (lambda c: {"scale_all": c})
    if which == "match":
        l1 = mvn_logpdf(b["r"], b["V"] + shock_cov(b, {"match": s * S["match"], "side": S["side"], "inn": S["inn"]}))
        if pi <= 0:
            return l1
        l2 = mvn_logpdf(b["r"], b["V"] + shock_cov(b, {"match": s * lam ** 2 * S["match"], "side": S["side"], "inn": S["inn"]}))
    else:
        l1 = mvn_logpdf(b["r"], b["V"] + shock_cov(b, S, scale_all=s))
        if pi <= 0:
            return l1
        l2 = mvn_logpdf(b["r"], b["V"] + shock_cov(b, S, scale_all=s * lam ** 2))
    return np.logaddexp(np.log1p(-pi) + l1, np.log(pi) + l2)


def fit_mixture(blocks, S, which, normal=False):
    from scipy.optimize import minimize
    if normal:
        f = lambda p: -sum(mixture_ll(b, S, np.exp(p[0]), 0.0, 1.0, which) for b in blocks)
        x = minimize(f, [0.0], method="Nelder-Mead", options={"xatol": 1e-3, "fatol": 1e-3}).x
        return np.exp(x[0]), 0.0, 1.0
    f = lambda p: -sum(mixture_ll(b, S, np.exp(p[0]), 1 / (1 + np.exp(-p[1])), 1 + np.exp(p[2]), which) for b in blocks)
    x = minimize(f, [0.0, -2.0, 0.5], method="Nelder-Mead", options={"xatol": 1e-3, "fatol": 1e-3, "maxiter": 400}).x
    return np.exp(x[0]), 1 / (1 + np.exp(-x[1])), 1 + np.exp(x[2])


def shape_test(g, which="match"):
    blocks = match_blocks(g)
    rows = []
    for f in FOLDS:
        gt = g[g["fold"] != f]
        S = sizes(moments(gt))
        bt = [b for b in blocks if b["fold"] != f]
        nrm = fit_mixture(bt, S, which, normal=True)
        mix = fit_mixture(bt, S, which)
        for b in blocks:
            if b["fold"] == f:
                rows.append({"fold": f, "match_id": b["match_id"], "ll_normal": mixture_ll(b, S, *nrm, which),
                             "ll_mix": mixture_ll(b, S, *mix, which), "s": nrm[0], "mix_s": mix[0], "pi": mix[1], "lam": mix[2]})
    return pd.DataFrame(rows)


# %% report
def sd_row(S):
    return {f"{c}_{a}": float(np.sqrt(S[c][i, i])) for c in ("match", "side", "inn") for i, a in enumerate(("r", "w"))}


if __name__ == "__main__":
    g = load_innings(sys.argv[1] if len(sys.argv) > 1 else RESID_DIR)
    print(len(g), "innings", g["match_id"].nunique(), "matches")
    pool = sizes(moments(g))
    print("pooled held-out SD", {k: round(v, 3) for k, v in sd_row(pool).items()})
    tab = []
    for c, d in g.groupby("country"):
        tab.append({"country": c, "matches": d["match_id"].nunique(), **{k: round(v, 3) for k, v in sd_row(sizes(moments(d))).items()}})
    print(pd.DataFrame(tab).to_string())
    st = size_test(g, "country", published_sizes())
    st.to_parquet(ROOT / "data/processed/intl/test/conditions_size_test.parquet", index=False)
    for c in ("ll_group", "ll_group_k15", "ll_published", "ll_none"):
        d = st[c] - st["ll_pool"]
        byf = st.assign(d=d).groupby("fold")["d"].sum()
        print(f"{c} - pooled: total {d.sum():.2f} se {d.std() * np.sqrt(len(d)):.2f}  folds better {(byf > 0).sum()}/8")
    print("chosen k by fold", st.groupby("fold")["k"].first().to_dict())


# %% innings shape: a skewed two-component innings shock, marginal per-innings likelihood
def innings_rows(blocks, S):
    """Per innings: residual, gradient, and the marginal covariance from everything except the innings shock."""
    out = []
    for b in blocks:
        for i, G in enumerate(b["G"]):
            V = b["V"][2 * i:2 * i + 2, 2 * i:2 * i + 2]
            out.append({"r": b["r"][2 * i:2 * i + 2], "G": G, "B": V + G @ (S["match"] + S["side"]) @ G.T, "fold": b["fold"],
                        "match_id": b["match_id"]})
    return out


def _mvn2(r, m, C):
    d = r - m
    det = C[0, 0] * C[1, 1] - C[0, 1] ** 2
    q = (C[1, 1] * d[0] ** 2 - 2 * C[0, 1] * d[0] * d[1] + C[0, 0] * d[1] ** 2) / det
    return -0.5 * q - 0.5 * np.log(det) - np.log(2 * np.pi)


def innings_mix_ll(x, S_inn, s, pi=0.0, delta=(0.0, 0.0), lam=1.0):
    """Innings shock: with chance pi mean delta and covariance lam^2 s S_inn, else mean -pi delta / (1 - pi) and
    covariance s S_inn (overall mean zero)."""
    G = x["G"]
    l1 = _mvn2(x["r"], G @ (-pi / (1 - pi) * np.asarray(delta)), x["B"] + G @ (s * S_inn) @ G.T)
    if pi <= 0:
        return l1
    l2 = _mvn2(x["r"], G @ np.asarray(delta), x["B"] + G @ (s * lam ** 2 * S_inn) @ G.T)
    return np.logaddexp(np.log1p(-pi) + l1, np.log(pi) + l2)


def fit_innings_mix(rows, S_inn, normal=False):
    from scipy.optimize import minimize
    if normal:
        f = lambda p: -sum(innings_mix_ll(x, S_inn, np.exp(p[0])) for x in rows)
        return (np.exp(minimize(f, [0.0], method="Nelder-Mead").x[0]), 0.0, (0.0, 0.0), 1.0)
    unpack = lambda p: (np.exp(p[0]), 1 / (1 + np.exp(-p[1])), (p[2], p[3]), np.exp(p[4]))
    f = lambda p: -sum(innings_mix_ll(x, S_inn, *unpack(p)) for x in rows)
    p = minimize(f, [0.0, -1.5, 0.2, 0.0, 0.0], method="Nelder-Mead", options={"maxiter": 1500, "xatol": 1e-4, "fatol": 1e-4}).x
    return unpack(p)


def innings_shape_test(g):
    blocks = match_blocks(g)
    out = []
    for f in FOLDS:
        S = sizes(moments(g[g["fold"] != f]))
        rows = innings_rows([b for b in blocks if b["fold"] != f], S)
        nrm, mix = fit_innings_mix(rows, S["inn"], normal=True), fit_innings_mix(rows, S["inn"])
        for x in innings_rows([b for b in blocks if b["fold"] == f], S):
            out.append({"fold": f, "match_id": x["match_id"], "ll_normal": innings_mix_ll(x, S["inn"], *nrm),
                        "ll_mix": innings_mix_ll(x, S["inn"], *mix), "s": nrm[0], "mix_s": mix[0], "pi": mix[1],
                        "d_r": mix[2][0], "d_w": mix[2][1], "lam": mix[3]})
    return pd.DataFrame(out)
