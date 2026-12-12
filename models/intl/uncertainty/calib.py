"""FAILED EXPERIMENT, NO LONGER RUNS. Kept as the record of test T4 in reports/cricket-test-uncertainty-2026-12-11.md.

Held-out level offsets by wickets fallen (one scoring and one wicket shift per bucket, sized on other folds'
residuals) were tested on top of the unrated-bowler fix and the held-out shocks. They failed: two-way log loss
+0.006 [+0.000, +0.012], three-way +0.012 [+0.003, +0.023], first-innings bias +2 to +12 runs. The simulator option
that read them (sim_params.calib.wk) has been removed from docs/models/cricket/sim.js, so the edit functions below
would now change nothing; they raise instead. The offset arithmetic is left for reference.

Original description: the held-out per-ball model makes 4% too few runs and too many late wickets: with six or more
down, actual wickets were 7% below expected on 153 held-out Tests. The offset for a bucket is one Newton step from
zero: z = G^-1 r, with r the summed (actual - expected) runs and wickets and G the summed per-ball gradients
(resid.parquet columns g_rr, g_rw, g_wr, g_ww).
"""
# %% imports
import os
import sys

import numpy as np
import pandas as pd

from models.intl.backtest import folds
from models.intl.uncertainty.sizing import training_folds

BUCKETS = (0, 0, 0, 1, 1, 1, 2, 2, 3, 3)   # wickets fallen 0-9 -> bucket (0-2, 3-5, 6-7, 8-9)
SUMS = ["rr", "rw", "g_rr", "g_rw", "g_wr", "g_ww"]


# %% per-fold sums
def fold_sums(variant, fold, base=None):
    """Residual and gradient sums by wickets-fallen bucket of one fold's held-out balls (cached)."""
    d = folds.fold_dir(variant, fold, base)
    out, src = d / "unc_calib_sums.parquet", d / "resid.parquet"
    if out.exists() and out.stat().st_mtime >= src.stat().st_mtime:
        return pd.read_parquet(out)
    r = pd.read_parquet(src)
    lo, hi = folds.window(fold)
    r = r[(r["date"] >= lo) & (r["date"] < hi)]
    wk = r.groupby(["match_id", "inn"], sort=False)["w"].cumsum() - r["w"]   # deliveries are in order within an innings
    r = r.assign(b=np.asarray(BUCKETS)[np.clip(wk.astype(int), 0, 9)], rr=r["runs_total"] - r["xr"], rw=r["w"] - r["xw"])
    s = r.groupby("b")[SUMS].sum().reindex(range(max(BUCKETS) + 1), fill_value=0.0).reset_index()
    s.to_parquet(out, index=False)
    return s


def offsets(sums):
    """[scoring, wicket] log-odds offset per bucket from summed residuals and gradients."""
    z = []
    for x in sums.itertuples():
        G = np.array([[x.g_rr, x.g_rw], [x.g_wr, x.g_ww]])
        z.append(np.linalg.solve(G, [x.rr, x.rw]) if abs(np.linalg.det(G)) > 0 else np.zeros(2))
    return np.array(z)


def calib_for(variant, fold, mode="lofo", base=None, which=("r", "w")):
    """sim_params 'calib' for a fold, or None when no training fold qualifies (strict, first fold)."""
    tr = training_folds(fold, mode)
    if not tr:
        return None
    s = sum(fold_sums(variant, f, base)[SUMS] for f in tr).assign(b=range(max(BUCKETS) + 1))
    z = offsets(s)
    if "r" not in which:
        z[:, 0] = 0
    if "w" not in which:
        z[:, 1] = 0
    return {"wk": [[round(float(z[b, 0]), 4), round(float(z[b, 1]), 4)] for b in BUCKETS]}


def make_edit(variant="baseline", mode="lofo", which=("r", "w"), shocks=True, base=None):
    """edit(sim_params, fold): the wickets-fallen offsets, plus the held-out shock sizes if shocks. Retired: sim.js
    no longer reads sim_params.calib."""
    raise RuntimeError("calib.wk failed its held-out test (T4) and sim.js no longer reads it")
    from models.intl.uncertainty import sizing
    sz = sizing.make_edit(variant, mode, base=base) if shocks else None

    def edit(sp, fold):
        if sz is not None:
            sp = sz(sp, fold)
        c = calib_for(variant, fold, mode, base, which)
        if c is not None:
            sp["calib"] = c
        return sp
    return edit


def edit_lofo(sp, fold):
    return make_edit(os.environ.get("UNC_VARIANT", "baseline"), "lofo")(sp, fold)


def edit_strict(sp, fold):
    return make_edit(os.environ.get("UNC_VARIANT", "baseline"), "strict")(sp, fold)


if __name__ == "__main__":
    sys.exit("models.intl.uncertainty.calib is a failed experiment (T4) and no longer runs")


def edit_fix_all(sp, fold):
    """Retired (T4 failed): unrated-bowler subtypes, held-out shocks and the wickets-fallen offsets."""
    return make_edit(os.environ.get("UNC_VARIANT", "baseline"), "lofo")(sp, fold)
