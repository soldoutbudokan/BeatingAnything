"""Blend a simulation's two-way price with Elo, written as a derived simulation so the report and the market
scorer read it like any other entry.

    python -m models.intl.backtest.blend VARIANT:SIM [--elo cut|live] [--weight 0.5] [--fit] [--name NAME]

Two-way log-odds of the blend = weight x the simulator's + (1 - weight) x Elo's. The draw chance stays the
simulator's; the two sides share the rest in the blended proportion. Elo is the harness's results-only benchmark:
"cut" is frozen at the fold's cut-off (the information the fold's fit had), "live" knows every result before the
match. --fit replaces the fixed weight from the third fold on by a logistic regression without intercept on the two
log-odds, fitted on the decided held-out Tests of earlier folds only.

Declared in reports/cricket-test-books-declaration-2026-12-20.md before any blend was scored.
"""
# %% imports
import argparse
import sys

import numpy as np
import pandas as pd

from models.intl.backtest import elo as elo_mod
from models.intl.backtest import folds, report, scoring, simulate

FIT_FROM = 2   # index of the first fold whose weights are fitted (earlier folds use the fixed weight)


# %% the blend
def two(p, e, w=0.5, we=None):
    """Blended P(A wins | decided): w on the simulator's log-odds, we (default 1 - w) on Elo's."""
    we = 1 - w if we is None else we
    return 1 / (1 + np.exp(-(w * scoring.logit(np.asarray(p, float)) + we * scoring.logit(np.asarray(e, float)))))


def resplit(x, e, w=0.5, we=None):
    """Simulation rows with p_* (pre-toss) and q_* (toss known) re-split between the sides; draws untouched."""
    x = x.copy()
    for pre in "pq":
        a, b = x[f"{pre}_A"].to_numpy(float), x[f"{pre}_B"].to_numpy(float)
        t = two(scoring.two_way(a, b), e, w, we)
        x[f"{pre}_A"], x[f"{pre}_B"] = (a + b) * t, (a + b) * (1 - t)
    return x


def fitted_weights(x, e, fold_list, fixed=0.5):
    """fold -> (weight on the simulator, weight on Elo): the fixed pair for the first FIT_FROM folds, then a
    logistic regression without intercept on the decided matches of earlier folds."""
    out = {}
    dec = x["res"].isin(["A", "B"]).to_numpy()
    p = scoring.two_way(x["p_A"].to_numpy(float), x["p_B"].to_numpy(float))
    y = (x["res"] == "A").to_numpy(float)
    for i, f in enumerate(fold_list):
        prev = dec & x["fold"].isin(fold_list[:i]).to_numpy()
        if i < FIT_FROM or prev.sum() < 20:
            out[f] = (fixed, 1 - fixed)
            continue
        b = scoring.logistic(np.column_stack([scoring.logit(p[prev]), scoring.logit(e[prev])]), y[prev])
        out[f] = (float(b[0]), float(b[1]))
    return out


# %% write the derived simulation
def write(entry, elo="cut", weight=0.5, fit=False, name=None, base=None):
    v, s = report.parse(entry)
    fl = folds.FOLDS
    x = simulate.load_sims(v, s, fl, base)
    x["match_id"] = x["match_id"].astype(str)
    el = elo_mod.load()
    el["match_id"] = el["match_id"].astype(str)
    col = {"cut": "elo_cut_A", "live": "elo_A"}[elo]
    x = x.merge(el[["match_id", col]], on="match_id", how="left")
    if x[col].isna().any():
        raise RuntimeError("a held-out match has no Elo forecast")
    e = x[col].to_numpy(float)
    w = fitted_weights(x, e, fl, weight) if fit else {f: (weight, 1 - weight) for f in fl}
    name = name or f"{s}_elo{'fit' if fit else ''}{'' if elo == 'cut' else '_live'}"
    for f in fl:
        k = (x["fold"] == f).to_numpy()
        out = resplit(x[k].drop(columns=col), e[k], *w[f]).assign(sim=name)
        out.to_parquet(folds.fold_dir(v, f, base) / f"sim_{name}.parquet", index=False)
    print(f"{v}:{name}: {len(x)} matches; weights (simulator, Elo {elo}) by fold: "
          + ", ".join(f"{f} {a:.2f}/{b:.2f}" for f, (a, b) in w.items()), flush=True)
    return f"{v}:{name}"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m models.intl.backtest.blend")
    ap.add_argument("entry")
    ap.add_argument("--elo", choices=["cut", "live"], default="cut")
    ap.add_argument("--weight", type=float, default=0.5)
    ap.add_argument("--fit", action="store_true")
    ap.add_argument("--name")
    a = ap.parse_args(argv)
    write(a.entry, a.elo, a.weight, a.fit, a.name)


if __name__ == "__main__":
    main(sys.argv[1:])
