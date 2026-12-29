"""Shock sizes for the simulator from held-out residuals of the backtest folds, never from the matches scored.

For a backtest variant, each fold's resid.parquet holds per-ball predictions for the six months after its cut-off,
from a fit that ended at the cut-off. The conditions stream's moment estimator (models/intl/conditions/shocks.py)
turns innings residuals into three shock covariances on the scoring and wicket axes: match (shared by both
sides), batting side (shared by one side's innings) and innings. Its moments are sums, so folds pool by adding.

Two ways to size the shocks a fold is simulated with:
  lofo    every other fold's residuals (the scored fold is never used; later folds are)
  strict  only folds whose six-month window ended on or before this fold's cut-off. The first fold has none: it
          keeps the fold's own in-sample sizes (from its sim_params, sized on its training data) and no side shock.
          The second fold rests on one fold (about 19 matches) and is noisy.

    python -m models.intl.uncertainty.sizing VARIANT          sizes per fold, both modes
    python -m models.intl.uncertainty.sizing --write-static [VARIANT]   pooled sizes -> models/intl/static/shocks_test.json
    python -m models.intl.backtest sim VARIANT --name unc_lofo --edit models.intl.uncertainty.sizing:edit_lofo

For the comparison of 2019 to 2026 with the model of December 2026 (models/intl/backtest/confirm.py) the first Test model gets one set of
sizes, from its held-out innings of 2015 to 2018, as the new one's were found before 2019: "lofo" gave its early folds what later ones showed.

    python -m models.intl.backtest sim adopted <folds> --name same --edit models.intl.uncertainty.sizing:edit_early

The edit functions size from the variant named by the environment variable UNC_VARIANT (default "baseline"),
because the harness passes edit() only the parameters and the fold. make_edit(variant, mode) gives one directly.
"""
# %% imports
import json
import os
import pickle
import sys

import numpy as np
import pandas as pd

from models.intl.backtest import folds
from models.intl.conditions.shocks import innings_table, moments, sizes

AXES = ("match", "side", "inn")
KEYS = {"match": "L_match", "side": "L_side", "inn": "L_inn"}


# %% held-out innings and moments per fold
def fold_innings(variant, fold, base=None):
    """Innings residual table of one fold's held-out window (cached next to the fold's resid.parquet)."""
    d = folds.fold_dir(variant, fold, base)
    out = d / "unc_innings.parquet"
    src = d / "resid.parquet"
    if out.exists() and (not src.exists() or out.stat().st_mtime >= src.stat().st_mtime):
        return pd.read_parquet(out)
    r = pd.read_parquet(src)
    lo, hi = folds.window(fold)
    r = r[(r["date"] >= lo) & (r["date"] < hi)].assign(fold=fold)
    g = innings_table(r)
    g.to_parquet(out, index=False)
    return g


def pool(mos):
    """Add moment dicts of disjoint sets of matches."""
    keys = ("Ct", "dt", "Cm", "dm", "Cs", "ds", "G", "n", "matches")
    return {k: sum(m[k] for m in mos) for k in keys}


def chol(S):
    """Lower Cholesky factor of a 2 x 2 positive semi-definite matrix (rank one allowed)."""
    a = float(np.sqrt(max(S[0, 0], 0.0)))
    b = float(S[1, 0] / a) if a > 0 else 0.0
    c = float(np.sqrt(max(S[1, 1] - b * b, 0.0)))
    return [[round(a, 5), 0.0], [round(b, 5), round(c, 5)]]


# %% sizes for a fold
def training_folds(fold, mode="lofo", fold_list=None):
    fl = list(fold_list or folds.FOLDS)
    if mode == "lofo":
        return [f for f in fl if f != fold]
    if mode == "strict":
        cut = folds.cut_of(fold)
        return [f for f in fl if folds.window(f)[1] <= cut]
    raise ValueError(mode)


def fold_sizes(variant, fold, mode="lofo", base=None, fold_list=None):
    """{'match','side','inn'} -> 2 x 2 covariance, and the folds and matches they rest on. None if no fold qualifies."""
    tr = training_folds(fold, mode, fold_list)
    if not tr:
        return None
    mo = pool([moments(fold_innings(variant, f, base)) for f in tr])
    return {"S": sizes(mo), "folds": tr, "matches": int(mo["matches"])}


def shock_for(variant, fold, mode="lofo", base=None, scale=1.0):
    """The sim_params 'shock' keys (L_match, L_side, L_inn) for a fold, or None (strict, first fold). scale
    multiplies every covariance."""
    s = fold_sizes(variant, fold, mode, base)
    if s is None:
        return None
    return {KEYS[a]: chol(scale * s["S"][a]) for a in AXES}


def make_edit(variant="baseline", mode="lofo", scale=1.0, base=None):
    """edit(sim_params, fold) for the harness: replaces the shock sizes, adds the side shock."""
    cache = {}

    def edit(sp, fold):
        if fold not in cache:
            cache[fold] = shock_for(variant, fold, mode, base, scale)
        sh = cache[fold]
        if sh is not None:
            sp["shock"].update(sh)
        return sp
    return edit


def edit_lofo(sp, fold):
    return make_edit(os.environ.get("UNC_VARIANT", "baseline"), "lofo")(sp, fold)


def edit_strict(sp, fold):
    return make_edit(os.environ.get("UNC_VARIANT", "baseline"), "strict")(sp, fold)


# %% the first model's sizes from 2015 to 2018, for the folds of 2019 on
def early_innings(fold):
    """Innings residuals of the first Test model in a year it had not seen (2015 to 2018: the lab's fits of it)."""
    from models.intl.backtest import lab, resid
    from models.intl.fit import map_env
    d = folds.fold_dir("lab_test_base", fold)
    out = d / "unc_innings.parquet"
    if not out.exists() or out.stat().st_mtime < (d / "model.pkl").stat().st_mtime:
        m, (cut, end) = pickle.loads((d / "model.pkl").read_bytes()), folds.window(fold)
        f = lab.frame("test", "old")
        f = lab.fold_rows(f[f["date"] < end], "test", fold)
        test = map_env(f[f["date"] < cut], lab.held_out_rows(f, cut, "test", "base"))
        innings_table(resid.priced(m, test, "test").assign(fold=fold)).to_parquet(out, index=False)
    return pd.read_parquet(out)


def edit_early(sp, fold):
    """The one set of sizes for every fold from 2019 on."""
    if folds.cut_of(fold) < pd.Timestamp("2019-01-01"):
        raise ValueError(f"{fold} is one of the years these sizes come from")
    S = sizes(pool([moments(early_innings(f)) for f in folds.TUNE]))
    sp["shock"].update({KEYS[a]: chol(S[a]) for a in AXES})
    return sp


# %% the sizes of the Test build published until December 29, 2026 (static/shocks_test.json); the sized design has swings of its own
def static_sizes(variant="baseline", base=None, fold_list=None, written=None):
    """Shock sizes pooled over every fold's held-out residuals, for the live build: every fold lies before the live
    fit's last match, so nothing here looks ahead of a published forecast. Returns the dict the file holds."""
    from datetime import date
    fl = list(fold_list or folds.FOLDS)
    gs = [fold_innings(variant, f, base) for f in fl]
    mo = pool([moments(g) for g in gs])
    S = sizes(mo)
    g = pd.concat(gs, ignore_index=True)
    sd = {f"{a}_{x}": round(float(np.sqrt(S[a][i, i])), 4) for a in AXES for i, x in enumerate("rw")}
    return {"note": ("Simulator shock sizes (log-odds, scoring and wicket axes) from the held-out innings residuals of the "
                     "walk-forward folds: models/intl/uncertainty/sizing.py, pooled over the folds listed. Read by "
                     "models/intl/ratings.py for the live Test build only."),
            "variant": variant, "folds": fl, "matches": int(mo["matches"]), "innings": int(len(g)),
            "first": str(pd.Timestamp(g["date"].min()).date()), "last": str(pd.Timestamp(g["date"].max()).date()),
            "written": written or str(date.today()), "sd": sd, **{KEYS[a]: chol(S[a]) for a in AXES}}


def write_static(variant="baseline", path=None, base=None):
    """Refresh the tracked shock file from the backtest cache (needs each fold's resid.parquet or unc_innings.parquet)."""
    from models.intl.config import STATIC
    path = path or STATIC / "shocks_test.json"
    out = static_sizes(variant, base)
    path.write_text(json.dumps(out, indent=1) + "\n")
    print(f"wrote {path}: {out['matches']} Tests, {out['innings']} innings, {out['first']} to {out['last']}; sd {out['sd']}")
    return out


# %% table
def size_table(variant="baseline", base=None):
    rows = []
    for mode in ("lofo", "strict"):
        for f in folds.FOLDS:
            s = fold_sizes(variant, f, mode, base)
            if s is None:
                rows.append({"mode": mode, "fold": f, "matches": 0})
                continue
            rows.append({"mode": mode, "fold": f, "matches": s["matches"],
                         **{f"{a}_{x}": float(np.sqrt(s["S"][a][i, i])) for a in AXES for i, x in enumerate("rw")}})
    return pd.DataFrame(rows)


if __name__ == "__main__":
    if "--write-static" in sys.argv:   # python -m models.intl.uncertainty.sizing --write-static [VARIANT]
        a = [x for x in sys.argv[1:] if x != "--write-static"]
        write_static(a[0] if a else "baseline")
        sys.exit(0)
    v = sys.argv[1] if len(sys.argv) > 1 else "baseline"
    print(size_table(v).round(3).to_string(index=False))
    print(json.dumps({f: shock_for(v, f) for f in folds.FOLDS}))
