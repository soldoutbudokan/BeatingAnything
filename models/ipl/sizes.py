"""Sizes the priors of the T20 ball model (models/ipl/design.py) on the deliveries before an IPL season.

    python -m models.ipl.sizes 2019 --rounds 8 [--start FILE] [--hold]   (every prior at once, models/intl/priors.py; --hold: not the swings')
    python -m models.ipl.sizes 2019 --swings                             (the swings by whole matches, models/intl/swings.py)
    python -m models.ipl.sizes 2019 --doubt                              (what a fit with those sizes does not know, for the simulator to draw)
    python -m models.ipl.sizes 2019 --publish                            (into models/intl/static/priors_t20.json, which the fit reads)

Each step starts from what the one before left in data/processed/ipl/priors_<year>.json and .pkl.
"""
# %% imports
import argparse
import json
import pickle
import time
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl import priors as PR
from models.intl.fit import RANDOM
from models.ipl.config import PROC, STATIC

TERMS = STATIC / "hyper_t20.json"         # {"half_life": years, "terms": {term: penalty}, "more": {…}, "priors": "t20"}
NAME = "t20"
SIZED_BEFORE = 2019                       # the sizes in use come from the deliveries before this IPL season: the seasons of the final test are all later


# %% what a fit sees
def settings():
    """(half-life, terms with the penalties to start from)."""
    h = json.loads(TERMS.read_text())
    return h["half_life"], {**h["terms"], **h.get("more", {})}


def season_start(f, year):
    return f.loc[(f["comp"].astype(str) == "IPL") & (f["date"].dt.year == year), "date"].min()


def training(year, lam, half_life, f=None):
    """(deliveries before the season's first IPL match, their weights, covariates, index, opts) of a fit."""
    from models.ipl.fit import design_opts, indices, load
    from models.ipl.prep import player_covariates
    f = load()[0] if f is None else f
    f = f[f["date"] < season_start(f, year)]
    w = 0.5 ** ((f["date"].max() - f["date"]).dt.days.to_numpy() / 365.25 / half_life)
    f, w = f[w > 0.01].reset_index(drop=True), w[w > 0.01]
    idx = indices(f)
    return f, w, player_covariates(f, pd.read_parquet(PROC / "styles.parquet")), (*idx[:3], sorted({*idx[3], "IPL"}), idx[4]), design_opts(f, {**lam, "priors": NAME})


def design(year, lam, half_life):
    from models.ipl.design import build
    f, w, cov, idx, opts = training(year, lam, half_life)
    D, X = build(f, cov, *idx, opts)
    return f, w, D, X


# %% steps
def at(year, tag=""):
    return PROC / f"priors_{year}{tag}.json"


def begin(year, D, start=None):
    """Sizes and coefficients to start from: the file `start`, else what the last step left; none at the first."""
    from models.intl.backtest.warm import warm_start
    p = Path(start) if start else at(year)
    if not p.exists():
        return None, None
    d = pickle.loads(p.with_suffix(".pkl").read_bytes()) if p.with_suffix(".pkl").exists() else None
    return json.loads(p.read_text()), None if d is None else warm_start(d["W"], d["blocks"], D.blocks, D.p)[0]


def size(year, rounds=8, probes=6, start=None, hold=False, way=None):
    half_life, lam = settings()
    f, w, D, X = design(year, lam, half_life)
    pri, W0 = begin(year, D, start)
    say = lambda s: print(f"{time.strftime('%H:%M')} {year} {s}", flush=True)
    say(f"{len(f):,} deliveries, {D.p:,} rows")
    y = f["y"].to_numpy().copy()
    del f                            # a gigabyte or two that the rounds do not need

    def keep(priors, T, r, W):
        at(year).write_text(json.dumps(priors))
        at(year).with_suffix(".pkl").write_bytes(pickle.dumps(dict(W=W, blocks=D.blocks)))
        T.to_csv(at(year).with_suffix(".csv"), index=False)
    return PR.size(X, y, w, D, lam, W0, pri, rounds, probes, say=say, keep=keep, way=way or (0.5 if pri else 1.0),
                   hold=["ridge_" + b for b in RANDOM] if hold else ())


def settled(year):
    """A fit with the sizes so far, settled: its fitter, deliveries and sizes."""
    from models.intl import swings
    half_life, lam = settings()
    f, w, D, X = design(year, lam, half_life)
    pri, W0 = begin(year, D)
    return swings.settled(PR.PriorFitter(X, f["y"].to_numpy(), w, D, lam, pri), f, W0), f, pri


def size_swings(year, rounds=4, times=3):
    from models.intl import swings
    half_life, lam = settings()
    f, w, D, X = design(year, lam, half_life)

    def keep(pri, W):
        at(year).write_text(json.dumps(pri))
        at(year).with_suffix(".pkl").write_bytes(pickle.dumps(dict(W=W, blocks=D.blocks)))
    return swings.refine(lambda y, pri: PR.PriorFitter(X, y, w, D, lam, pri), f, *begin(year, D), rounds, times,
                         lambda s: print(time.strftime("%H:%M"), s, flush=True), keep)[0]


def write_doubt(year):
    fitr, f, _ = settled(year)
    out = {"doubt": {k: np.round(c, 8).tolist() for k, c in PR.doubt(fitr, f).items()}, "share": np.round(fitr.share, 4).tolist()}
    at(year, "_doubt").write_text(json.dumps(out))
    return out


def publish(year):
    d = json.loads(at(year, "_doubt").read_text())
    return PR.write_static(json.loads(at(year).read_text()), NAME, d["doubt"], share=d["share"], sized_on=f"deliveries before the IPL of {year}")


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("year", type=int), a.add_argument("--rounds", type=int), a.add_argument("--start"), a.add_argument("--way", type=float)
    for k in ("hold", "swings", "doubt", "publish"):
        a.add_argument("--" + k, action="store_true")
    a = a.parse_args()
    if a.publish:
        print("wrote", publish(a.year))
    elif a.doubt:
        d = write_doubt(a.year)
        print(pd.DataFrame({**{k: np.sqrt(np.diag(c)) for k, c in d["doubt"].items()}, "share": d["share"]}, PR.NAMES).T.round(3).to_string())
    elif a.swings:
        size_swings(a.year, a.rounds or 4)
    else:
        size(a.year, a.rounds or 8, start=a.start, hold=a.hold, way=a.way)
