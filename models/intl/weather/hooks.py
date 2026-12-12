"""Backtest hooks: give each held-out Test an overs-available distribution from the weather (opts.availQ).

    UNC_VARIANT=adopted python -m models.intl.backtest sim adopted --name wx_clim \
        --edit models.intl.uncertainty.sizing:edit_lofo --job-edit models.intl.weather.hooks:clim
    UNC_VARIANT=adopted python -m models.intl.backtest sim adopted --name wx_obs \
        --edit models.intl.uncertainty.sizing:edit_lofo --job-edit models.intl.weather.hooks:observed

clim: the ground's climatology for the five scheduled days. observed: the match's own observed weather (a
look-ahead upper bound, not usable before a match). For both, the time-lost model (alpha, the A0 curve) is fitted
on Tests from 2010 to the fold's cut-off, and the climatology and rain table use weather days before the cut-off.
Every value given is logged to data/processed/intl/weather/hooks_<kind>.csv.
"""
# %% imports
import numpy as np
import pandas as pd

from models.intl.backtest import folds
from models.intl.weather import climatology as cl
from models.intl.weather import timelost as tl
from models.intl.weather import walkforward as wf
from models.intl.weather.observed import PROC
from models.intl.weather.schema import grounds

_CACHE = {}
_DATA = {}
_LOG = {}


# %% fold models
def fold_model(fold):
    if fold in _CACHE:
        return _CACHE[fold]
    if not _DATA:
        _DATA["m"], _DATA["td"], _DATA["g"] = wf.load()
    m, td, g = _DATA["m"], _DATA["td"], _DATA["g"]
    cut = folds.cut_of(fold)
    clim, wfr, mm = wf.fold_inputs(m, td, g, cut)
    train = mm[(mm["date"] >= tl.SINCE) & (mm["date"] < cut)]
    mod = tl.fit(train, clim, wfr, "pooled")
    country = grounds().set_index("venue")["country"]
    t = td.copy()
    t["w"] = cl.effective_w(t, country, wfr)
    t["kind"] = "observed"
    _CACHE[fold] = (mod, {k: g.sort_values("day").to_dict("records") for k, g in t.groupby("match_id")})
    print(f"[weather] {fold}: alpha {mod.alpha}, {len(train)} training Tests", flush=True)
    return _CACHE[fold]


def _seed(mid):
    return int(mid) % 100003 + 1 if str(mid).isdigit() else 1


def _days(row, kind, obs):
    d0 = pd.Timestamp(row["date"])
    dates = [(d0 + pd.Timedelta(days=k)).strftime("%Y-%m-%d") for k in range(5)]
    if kind == "observed" and obs:
        return [dict(r) for r in obs]
    return [{"kind": "climatology", "date_local": d, "w": np.nan} for d in dates]


def _apply(job, row, fold, kind):
    mod, obs = fold_model(fold)
    mid = str(row["match_id"])
    key = (kind, fold, mid)
    if key not in _LOG:
        days = _days(row, kind, obs.get(mid))
        q, info = tl.quantiles(days, row["country"], row["venue"], model=mod, seed=_seed(mid))
        _LOG[key] = (q, info)
        p = PROC / f"hooks_{kind}.csv"
        pd.DataFrame([{"fold": fold, "match_id": mid, "venue": row["venue"], "date": str(row["date"])[:10], **info,
                       "q": " ".join(map(str, q))}]).to_csv(p, mode="a", header=not p.exists(), index=False)
    job["opts"]["availQ"] = list(_LOG[key][0])
    return job


def clim(job, row, fold):
    return _apply(job, row, fold, "clim")


def observed(job, row, fold):
    return _apply(job, row, fold, "observed")
