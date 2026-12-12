"""Innings-level residual tables: actual against the ball model's expectation for the XIs that played.

One row per (match, innings): balls, runs, expected runs, wickets, expected wickets, their sampling variances and
the 2 x 2 gradient G (rows runs, wickets; columns the scoring and wicket shock axes: the change in the innings sums
per unit log-odds shift, the simulator's dir_r and dir_w). A residual r = (runs - xr, w - xw) is G z + noise
for a shock z, so team offsets in shock coordinates are read straight off r.

Held-out rows: each fold's model on its own six-month window (resid.parquet). In-sample rows: a fold's model on a
window before its cut-off (it was fitted on them), used to see how much of a team's recent form the refit absorbs.

    python -m models.intl.strength.data VARIANT [--insample MONTHS]
"""
# %% imports
import json
import pickle
import sys

import numpy as np
import pandas as pd

from models.intl.backtest import folds
from models.intl.backtest import resid as R

SUMS = ["n", "runs", "xr", "w", "xw", "vr", "vw", "vrw", "g_rr", "g_wr", "g_rw", "g_ww", "h_r", "h_w", "a_r", "a_w"]
WV = (np.arange(len(R.CLASSES)) == R.C["wicket"]) | (np.arange(len(R.CLASSES)) == R.C["runout"])


# %% innings table
def innings_table(d):
    """Per innings sums of a per-ball residual table (columns as resid.ball_table writes)."""
    d = d.assign(n=1.0, runs=d["runs_total"].astype(float), bat=d["bat_team"].astype(str), bowl=d["bowl_team"].astype(str))
    g = d.groupby(["match_id", "inn", "bat", "bowl"], observed=True)[[c for c in SUMS if c in d]].sum().reset_index()
    meta = d.drop_duplicates("match_id").set_index("match_id")[["date", "country"]]
    g = g.join(meta, on="match_id")
    g["country"] = g["country"].astype(str)
    g["match_id"] = g["match_id"].astype(str)
    hb = d.groupby(["match_id", "inn"], observed=True)[["bat_home", "bowl_home"]].first().reset_index()
    hb["match_id"] = hb["match_id"].astype(str)
    g = g.merge(hb, on=["match_id", "inn"], how="left")
    g["edge"] = g["bat_home"].astype(float) - g["bowl_home"].astype(float)   # +1 home side batting, -1 bowling
    return g.drop(columns=["bat_home", "bowl_home"])


def held_out(variant, fold_list=None, base=None, force=False, frame=None):
    """Held-out innings of every fold (a fold's model on its own six-month window), with the fold name (cached)."""
    out = []
    for f in fold_list or folds.FOLDS:
        p = folds.fold_dir(variant, f, base) / "strength_heldout.parquet"
        if p.exists() and not force:
            out.append(pd.read_parquet(p))
            continue
        frame = R.load("test") if frame is None else frame
        lo, hi = folds.window(f)
        g = innings_table(predict_window(variant, f, lo, hi, base, frame)).assign(fold=f, held=True)
        g.to_parquet(p, index=False)
        out.append(g)
    return pd.concat(out, ignore_index=True).sort_values(["date", "match_id", "inn"]).reset_index(drop=True)


# %% in-sample windows
def predict_window(variant, fold, lo, hi, base=None, frame=None):
    """Per-ball table of a fold's model on [lo, hi) (may lie before the cut-off: in sample), with h_r and h_w: the
    change in expected runs and wickets per unit of home-edge scale (the simulator's opts.homeScale)."""
    d = folds.fold_dir(variant, fold, base)
    with open(d / "model.pkl", "rb") as fh:
        m = pickle.load(fh)
    sp = json.loads((d / "sim_params.json").read_text())
    ha = sp["ha"]
    f = R.load("test") if frame is None else frame
    cut = folds.cut_of(fold)
    test = R.map_env(f[f["date"] < cut], f[(f["date"] >= lo) & (f["date"] < hi)].reset_index(drop=True))
    _, X = R.build_design(test, m["idx"], R.FORMATS["test"], m["lam"])
    eta = np.asarray(X @ np.insert(m["W"], R.REF, 0.0, axis=1))
    e = np.exp(eta - eta.max(1, keepdims=True))
    P = e / e.sum(1, keepdims=True)
    out = R.ball_table(P, test[R.COLS], test["y"].to_numpy())
    sign = test["bat_home"].astype(float).to_numpy() - test["bowl_home"].astype(float).to_numpy()
    H = np.where(test["bowl_spin"].astype(bool).to_numpy()[:, None], np.add(ha["edge"], ha["edge_spin"]), np.asarray(ha["edge"]))
    ph = (P * H).sum(1)
    out["h_r"] = sign * ((P * H) @ R.RV - ph * out["xr"].to_numpy())
    out["h_w"] = sign * ((P * H) @ WV - ph * out["xw"].to_numpy())
    # the players' own away terms (not scaled by homeScale): their total effect on the ball, for comparison
    z = np.zeros(len(R.CLASSES))
    ab = np.stack([np.asarray(sp["batters"].get(b, {}).get("aw", z), float) for b in test["batter"].astype(str)])
    aw = np.stack([np.asarray(sp["bowlers"].get(b, {}).get("aw", z), float) for b in test["bowler"].astype(str)])
    A = ab * (~test["bat_home"].astype(bool).to_numpy())[:, None] + aw * (~test["bowl_home"].astype(bool).to_numpy())[:, None]
    pa = (P * A).sum(1)
    out["a_r"] = (P * A) @ R.RV - pa * out["xr"].to_numpy()
    out["a_w"] = (P * A) @ WV - pa * out["xw"].to_numpy()
    return out


def in_sample(variant, months=24, fold_list=None, base=None, force=False, frame=None):
    """Each fold's model on the `months` before its cut-off, innings sums (cached per fold)."""
    out = []
    for f in fold_list or folds.FOLDS:
        p = folds.fold_dir(variant, f, base) / f"strength_insample_{months}.parquet"
        if p.exists() and not force:
            out.append(pd.read_parquet(p))
            continue
        frame = R.load("test") if frame is None else frame
        c = folds.cut_of(f)
        g = innings_table(predict_window(variant, f, c - pd.DateOffset(months=months), c, base, frame)).assign(fold=f, held=False)
        g.to_parquet(p, index=False)
        print(f"[{variant}/{f}] in-sample {months} months: {g['match_id'].nunique()} matches", flush=True)
        out.append(g)
    return pd.concat(out, ignore_index=True)


# %% per-side match summary
def side_table(inn):
    """Per match and batting side: runs, wickets and their expectations over the side's innings, plus G and V sums."""
    return inn.groupby(["match_id", "date", "bat", "bowl", "fold"], observed=True)[SUMS].sum().reset_index()


if __name__ == "__main__":
    v = sys.argv[1] if len(sys.argv) > 1 else "baseline"
    mo = int(sys.argv[sys.argv.index("--insample") + 1]) if "--insample" in sys.argv else 24
    in_sample(v, mo)
