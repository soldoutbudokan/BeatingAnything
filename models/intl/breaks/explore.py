"""Exploratory change-point search (not declared; labelled exploratory in the report).

For each sequence (a host country's seasons, a team's series) find the single split that maximises |z| of the
change in a log measure, after minus before, with a match-clustered delta-method SE. Significance of the maximum
is by permuting the order of the units (seasons or series) 500 times (null: no ordering at all), then Bonferroni
over every sequence searched in that family. A permutation null of "no order" also rejects smooth drift, so each
hit is also run on the live model's in-sample residuals, which already carry the smooth walk: a hit that survives
there is a jump the walk smooths over.

Usage: python -m models.intl.breaks.explore
"""
# %% imports
import json

import numpy as np
import pandas as pd

from models.intl.breaks.common import CACHE, PROC, full_agg

MEAS = {   # name -> list of (feature, sign): measure = sum sign * log(sum feature)
    "log_rpw": [("runs", 1), ("dis", -1)],
    "log_wr_spin": [("spin_wk", 1), ("spin_b", -1)],
    "log_wr_pace": [("pace_wk", 1), ("pace_b", -1)],
    "r_log_rpw": [("r_runs", 1), ("xr", -1), ("w", -1), ("xw", 1)],
}
NPERM = 2000
MIN_SIDE = 3   # at least three units each side of a split


# %% unit sums with cross-products for the delta method


def unit_stats(df, unit, feats):
    """df: one row per match with feature columns and the unit label (time-ordered). Returns S [U,k], Q [U,k,k]."""
    X = df[feats].to_numpy(float)
    u = df[unit].to_numpy()
    labs = pd.unique(u)
    S = np.stack([X[u == l].sum(0) for l in labs])
    Q = np.stack([X[u == l].T @ X[u == l] for l in labs])
    return labs, S, Q


def seg_z(S, Q, sign, order):
    """max |z| over splits for units in `order`. sign: coefficient vector over features."""
    S, Q = S[order], Q[order]
    cS, cQ = np.cumsum(S, 0), np.cumsum(Q, 0)
    TS, TQ = cS[-1], cQ[-1]
    best = (0.0, None, 0.0)
    n = len(order)
    for k in range(MIN_SIDE, n - MIN_SIDE + 1):
        a_S, a_Q = cS[k - 1], cQ[k - 1]
        b_S, b_Q = TS - a_S, TQ - a_Q
        if np.any(a_S <= 0) or np.any(b_S <= 0):
            continue
        m_a = np.sum(sign * np.log(a_S))
        m_b = np.sum(sign * np.log(b_S))
        ca, cb = sign / a_S, sign / b_S
        var = ca @ a_Q @ ca + cb @ b_Q @ cb
        z = (m_b - m_a) / np.sqrt(var)
        if abs(z) > abs(best[0]):
            best = (z, k, m_b - m_a)
    return best


def search(df, unit, meas, rng):
    feats = [f for f, _ in MEAS[meas]]
    sign = np.array([s for _, s in MEAS[meas]], float)
    labs, S, Q = unit_stats(df, unit, feats)
    if len(labs) < 2 * MIN_SIDE:
        return None
    z, k, eff = seg_z(S, Q, sign, np.arange(len(labs)))
    if k is None:
        return None
    perm = [abs(seg_z(S, Q, sign, rng.permutation(len(labs)))[0]) for _ in range(NPERM)]
    p = (1 + np.sum(np.array(perm) >= abs(z))) / (NPERM + 1)
    return dict(z=float(z), effect=float(eff), split_after=str(labs[k - 1]), split_before=str(labs[k]),
                n_units=int(len(labs)), p_perm=float(p))


# %% families


def match_rows(a, mask, by):
    g = a[mask].groupby("match_id")
    feats = ["runs", "dis", "spin_wk", "spin_b", "pace_wk", "pace_b", "r_runs", "xr", "w", "xw"]
    out = g[feats].sum()
    out["date"] = g["date"].first()
    for c in by:
        out[c] = g[c].first()
    return out.reset_index()


def run():
    rng = np.random.default_rng(1)
    a = full_agg()
    m = pd.read_parquet(PROC / "matches.parquet", columns=["match_id", "season", "event"])
    m["match_id"] = m["match_id"].astype(str)
    a = a.merge(m, on="match_id", how="left")
    a["series"] = a["date"].dt.strftime("%Y-%m") + " " + a["event"].astype(str)
    # series label: first month of the series keeps time order
    first = a.groupby(["event", "season"])["date"].transform("min").dt.strftime("%Y-%m")
    a["series"] = first + " " + a["event"].astype(str)
    a["cseason"] = a["season"].astype(str)
    hits = []
    hosts = [h for h, n in a.groupby("host")["match_id"].nunique().items() if n >= 15]
    # family 1: host country by season, raw measures, 2003 on
    for meas in ("log_rpw", "log_wr_spin", "log_wr_pace"):
        for h in hosts:
            df = match_rows(a, (a["host"] == h).to_numpy(), ["cseason"]).sort_values("date")
            r = search(df, "cseason", meas, rng)
            if r:
                hits.append(dict(family="host x season (raw)", seq=h, measure=meas, **r))
    # family 2: host country by season, model residual, 2016 on
    for h in hosts:
        mk = (a["host"] == h).to_numpy() & a["has_res"].to_numpy()
        df = match_rows(a, mk, ["cseason"]).sort_values("date")
        r = search(df, "cseason", "r_log_rpw", rng)
        if r:
            hits.append(dict(family="host x season (residual)", seq=h, measure="r_log_rpw", **r))
    # family 3: team batting and bowling by series, model residual, 2016 on
    teams = [t for t, n in a.groupby("bat_team")["match_id"].nunique().items() if n >= 30]
    for t in teams:
        for side, col in (("bat", "bat_team"), ("bowl", "bowl_team")):
            mk = (a[col] == t).to_numpy() & a["has_res"].to_numpy()
            df = match_rows(a, mk, ["series"]).sort_values("date")
            r = search(df, "series", "r_log_rpw", rng)
            if r:
                hits.append(dict(family="team x series (residual)", seq=f"{t} {side}", measure="r_log_rpw", **r))
    out = pd.DataFrame(hits)
    out["n_family"] = out.groupby("family")["seq"].transform("size")
    out["p_bonf"] = np.minimum(1.0, out["p_perm"] * out["n_family"])
    out = out.sort_values(["family", "p_perm"])
    print(out.to_string())
    (CACHE / "explore.json").write_text(out.to_json(orient="records", indent=1))
    return out


if __name__ == "__main__":
    run()
