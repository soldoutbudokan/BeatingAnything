"""Held-out per-ball predictions of a fold's fit: expected against actual runs and wickets, their sampling
variances and the logit-shift sensitivities the shock decomposition needs (the columns wf_resid.py wrote).

    python -m models.intl.backtest resid <variant> [fold ...]
"""
# %% imports
import pickle

import numpy as np
import pandas as pd

from models.intl import records
from models.intl.backtest import folds
from models.intl.config import CLASSES, FORMATS, REF
from models.intl.fit import build_design, load, map_env

C = {c: i for i, c in enumerate(CLASSES)}
RV = np.array([1.0, 1.3, 1.3, 0, 0.5, 0, 1, 2, 3, 4, 6])   # run value per class (wide, no-ball, bye and run-out rough means)
BRV = np.array([0, 0.3, 0, 0, 0.5, 0, 1, 2, 3, 4, 6.0])   # runs off the bat per class
SCORING = np.array([0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1.0])
COLS = ["match_id", "date", "inn", "bat_team", "bowl_team", "country", "venue", "batter", "bowler", "bat_home", "bowl_home",
        "bowl_spin", "runs_total", "runs_bat", "cls", "legal", "phase"]


# %% predict
def ball_table(P, d, y):
    """Residual columns from class probabilities P (n x 11), the delivery rows d and the observed classes y."""
    d = d.copy()
    d["ll"] = -np.log(np.clip(P[np.arange(len(y)), y], 1e-12, 1))
    d["xr"] = P @ RV
    d["xbr"] = P @ BRV
    pw = P[:, C["wicket"]]
    d["xw"] = pw + P[:, C["runout"]]
    d["w"] = d["cls"].astype(str).isin(["wicket", "runout"]).astype(float)
    d["xw_b"] = pw
    d["w_b"] = (d["cls"].astype(str) == "wicket").astype(float)
    d["pdot"] = P[:, C["r0"]]
    d["vr"] = P @ RV ** 2 - d["xr"] ** 2
    d["vw"] = d["xw"] * (1 - d["xw"])
    d["vrw"] = -d["xr"] * d["xw"] + P[:, C["runout"]] * RV[C["runout"]]
    s = P @ SCORING
    d["g_rr"] = P @ (RV * SCORING) - s * d["xr"]
    d["g_wr"] = -s * d["xw"]
    d["g_rw"] = -pw * d["xr"]
    d["g_ww"] = pw * (1 - d["xw"])
    return d


def predict(variant, fold, months=None, base=None, frame=None, key="test"):
    """Per-ball held-out table for one fold; the fit only ever saw deliveries before the cut-off. key: the format."""
    with open(folds.fold_dir(variant, fold, base) / "model.pkl", "rb") as fh:
        m = pickle.load(fh)
    lo, hi = folds.window(fold, months)
    f = load(key) if frame is None else frame
    train = f[f["date"] < lo]
    if pd.Timestamp(m["ref_date"]) >= lo:
        raise RuntimeError(f"{variant}/{fold}: model reference date {m['ref_date']} is not before the window")
    test = map_env(train, f[(f["date"] >= lo) & (f["date"] < hi)].reset_index(drop=True))
    if "dom" in m["lam"]:
        test = records.frozen(test, records.load(folds.LIVE / key), key, lo)
    return priced(m, test, key).assign(fold=fold)


def priced(m, test, key):
    """The residual table of prepared deliveries under a fit."""
    _, X = build_design(test, m["idx"], FORMATS[key], m["lam"])
    eta = np.asarray(X @ np.insert(m["W"], REF, 0.0, axis=1))
    e = np.exp(eta - eta.max(1, keepdims=True))
    return ball_table(e / e.sum(1, keepdims=True), test[COLS], test["y"].to_numpy())


def resid_fold(variant, fold, base=None, frame=None, force=False, key="test"):
    out = folds.fold_dir(variant, fold, base) / "resid.parquet"
    if out.exists() and not force:
        return pd.read_parquet(out)
    d = predict(variant, fold, base=base, frame=frame, key=key)
    d.to_parquet(out, index=False)
    print(f"[{variant}/{fold}] {len(d)} balls, {d['match_id'].nunique()} matches; log loss {d['ll'].mean():.5f}; "
          f"runs exp/act {d.xr.sum() / d.runs_total.sum():.4f}; wkts exp/act {d.xw.sum() / d.w.sum():.4f}", flush=True)
    return d


def load_resid(variant, fold_list=None, base=None):
    return pd.concat([pd.read_parquet(folds.fold_dir(variant, f, base) / "resid.parquet") for f in fold_list or folds.FOLDS],
                     ignore_index=True)
