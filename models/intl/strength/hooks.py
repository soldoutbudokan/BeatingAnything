"""Harness hooks: per-match simulator options (--job-edit) and sim_params edits (--edit) for the strength candidates.

    python -m models.intl.backtest sim VARIANT --name s7_<cand> --job-edit models.intl.strength.hooks:<cand> \
        [--edit models.intl.strength.hooks:heldout_shocks]

A candidate's per-match options are precomputed walk-forward by `python -m models.intl.strength build VARIANT`
into <variant>/strength_opts.parquet (one row per held-out match and candidate: teamAdj for A and B, homeScale);
a hook only looks them up, so nothing here can see the match it prices.
"""
# %% imports
import functools
import json

import numpy as np
import pandas as pd

from models.intl import config
from models.intl.backtest import folds

SHOCKS = config.ROOT / "models" / "intl" / "static" / "conditions" / "shocks.json"
U = np.array([0.535, -0.516])   # shock direction that raises log runs per wicket by 1 (scoring up, wickets down)
DX = 0.10                       # log runs-per-wicket step of the sensitivity run


# %% options table
def opts_path(variant, base=None):
    return folds.fold_dir(variant, folds.FOLDS[0], base).parent / "strength_opts.parquet"


@functools.lru_cache(maxsize=8)
def table(variant):
    t = pd.read_parquet(opts_path(variant))
    return {(c, m): r for c, m, r in zip(t["cand"], t["match_id"], t[["tA_s", "tA_w", "tB_s", "tB_w", "homeScale"]].to_numpy())}


def set_opts(job, adjA=None, adjB=None, home_scale=None):
    o = job["opts"]
    if adjA is not None:
        o["teamAdj"] = {"A": [float(adjA[0]), float(adjA[1])], "B": [float(adjB[0]), float(adjB[1])]}
    if home_scale is not None and np.isfinite(home_scale):
        o["homeScale"] = float(home_scale)
    return job


def _apply(cand, job, row):
    r = table(row["variant"]).get((cand, str(row["match_id"])))
    if r is None:
        raise KeyError(f"no {cand} options for match {row['match_id']}: run python -m models.intl.strength build {row['variant']}")
    return set_opts(job, r[0:2], r[2:4], r[4])


# %% hooks (one per candidate)
def deriv(job, row, fold):
    """Sensitivity run: side A's runs per wicket up DX/2 in log terms, B's down DX/2 (fixed, no data)."""
    return set_opts(job, DX / 2 * U, -DX / 2 * U)


def home(job, row, fold):
    return _apply("home", job, row)


def offsets(job, row, fold):
    return _apply("offsets", job, row)


def offsets_nohome(job, row, fold):
    return _apply("offsets_nohome", job, row)


def blend(job, row, fold):
    return _apply("blend", job, row)


def elolevel(job, row, fold):
    return _apply("elolevel", job, row)


# %% sim_params edits
def heldout_shocks(sp, fold):
    """The conditions stream's held-out match and innings shock sizes (no side shock), without the unrated-bowler fix
    (superseded: kept to reproduce the first, pre-fix runs)."""
    rec = json.loads(SHOCKS.read_text())["recommended"]
    sp["shock"]["L_match"], sp["shock"]["L_inn"] = rec["L_match"], rec["L_inn"]
    return sp


def fixed(sp, fold):
    """Stream 6's unrated-bowler fix only (models/intl/uncertainty/unrated.py): the reference raw simulator."""
    from models.intl.uncertainty import unrated
    return unrated.edit(sp, fold)


def fixed_shocks(sp, fold):
    """The unrated-bowler fix, then the conditions stream's held-out L_match and L_inn (no side shock)."""
    return heldout_shocks(fixed(sp, fold), fold)


def fixed_unc(sp, fold):
    """The unrated-bowler fix plus stream 6's own leave-one-fold-out shock sizes (unrated.edit_all)."""
    from models.intl.uncertainty import unrated
    return unrated.edit_all(sp, fold)


def home0(job, row, fold):
    """Diagnostic: no home edge at all (homeScale 0); the player-level away terms stay."""
    return set_opts(job, home_scale=0.0)


def elolevel0(job, row, fold):
    return _apply("elolevel0", job, row)


def shrink(job, row, fold):
    return _apply("shrink", job, row)


def blend2(job, row, fold):
    return _apply("blend2", job, row)
