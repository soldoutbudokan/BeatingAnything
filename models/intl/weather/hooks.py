"""Backtest hooks: give each held-out Test an overs-available distribution from the weather (opts.availQ).

    UNC_VARIANT=adopted python -m models.intl.backtest sim adopted --name wxc_clim \
        --edit models.intl.uncertainty.sizing:edit_lofo --job-edit models.intl.weather.hooks:clim
    ... --name wxc_fc  --job-edit models.intl.weather.hooks:forecast
    ... --name wxc_obs --job-edit models.intl.weather.hooks:observed

clim: the ground's climatology for the five scheduled days. forecast: the GFS run public at least 24 h before day
one (Tests from 2021; forecast3: the run 72 h before). observed: the match's own observed weather (a look-ahead
upper bound, not usable before a match). All three use the conditional curves of cond.py fitted on Tests before
the fold's cut-off, the climatology from weather days before it and the forecast table from forecast-observation
pairs before it. clim_fixed and observed_fixed are the first model (timelost.py: a fixed number of overs per wet
hour), kept so its numbers in the report can be rebuilt.
Every value given is logged to data/processed/intl/weather/hooks_<kind>.csv.
"""
# %% imports
import numpy as np
import pandas as pd

from models.intl.backtest import folds
from models.intl.weather import climatology as cl
from models.intl.weather import cond
from models.intl.weather import timelost as tl
from models.intl.weather import walkforward as wf
from models.intl.weather.observed import PROC
from models.intl.weather.schema import grounds

_CACHE = {}
_DATA = {}
_LOG = {}


# %% fold models
def _data():
    if not _DATA:
        from models.intl.weather import gfs
        _DATA["m"], _DATA["td"], _DATA["g"] = wf.load()
        fc = gfs.load_tracked().assign(match_id=lambda d: d["match_id"].astype(str))
        _DATA["pairs"] = cond.fc_pairs(fc, _DATA["td"])
        _DATA["fdays"] = {k: v.sort_values("date_local").to_dict("records") for k, v in fc.groupby(["match_id", "run"])}
    return _DATA


def fold_model(fold):
    """(conditional model, fixed-rate model, observed day rows by match) with nothing from after the fold's cut-off."""
    if fold in _CACHE:
        return _CACHE[fold]
    D = _data()
    m, td, g = D["m"], D["td"], D["g"]
    cut = folds.cut_of(fold)
    clim, wfr, mm = wf.fold_inputs(m, td, g, cut)
    tab = cond.fc_table(D["pairs"][D["pairs"]["date_local"] < str(pd.Timestamp(cut).date())])
    mod = cond.fit(mm, clim, tab, cut)
    old = tl.fit(mm[(mm["date"] >= tl.SINCE) & (mm["date"] < cut)], clim, wfr, "pooled")
    country = grounds().set_index("venue")["country"]
    t = td.copy()
    t["w_eff"] = cl.effective_w(t, country, wfr)
    t["kind"] = "observed"
    _CACHE[fold] = (mod, old, {k: v.sort_values("day").to_dict("records") for k, v in t.groupby("match_id")})
    print(f"[weather] {fold}: curves from {mod.n_train} Tests, {len(tab)} forecast cells; fixed rate {old.alpha}", flush=True)
    return _CACHE[fold]


def _seed(mid):
    return int(mid) % 100003 + 1 if str(mid).isdigit() else 1


def _clim_days(row):
    d0 = pd.Timestamp(row["date"])
    return [{"kind": "climatology", "date_local": (d0 + pd.Timedelta(days=k)).strftime("%Y-%m-%d"), "w": np.nan} for k in range(5)]


def _apply(job, row, fold, kind):
    mod, old, obs = fold_model(fold)
    mid = str(row["match_id"])
    key = (kind, fold, mid)
    if key not in _LOG:
        days = _clim_days(row)
        if kind in ("observed", "observed_fixed") and obs.get(mid):
            w = "wet_hours_play" if kind == "observed" else "w_eff"       # measured only / filled from daily rain
            days = [dict(r, w=r[w]) for r in obs[mid]]
        elif kind in ("forecast", "forecast3"):
            f = _data()["fdays"].get((mid, "d1" if kind == "forecast" else "d3")) or []
            by = {str(x["date_local"])[:10]: x for x in f}
            days = [dict(by[d["date_local"]], kind="forecast") if d["date_local"] in by else d for d in days]
        if kind.endswith("_fixed"):
            q, info = tl.quantiles(days, row["country"], row["venue"], model=old, seed=_seed(mid))
        else:
            q, info = cond.quantiles(days, row["country"], row["venue"], model=mod, seed=_seed(mid))
            info = dict(info, used=" ".join(info["used"]))
        _LOG[key] = (q, info)
        p = PROC / f"hooks_{kind}.csv"
        pd.DataFrame([{"fold": fold, "match_id": mid, "venue": row["venue"], "date": str(row["date"])[:10], **info,
                       "q": " ".join(map(str, q))}]).to_csv(p, mode="a", header=not p.exists(), index=False)
    job["opts"]["availQ"] = list(_LOG[key][0])
    return job


def clim(job, row, fold):
    return _apply(job, row, fold, "clim")


def forecast(job, row, fold):
    return _apply(job, row, fold, "forecast")


def forecast3(job, row, fold):
    return _apply(job, row, fold, "forecast3")


def observed(job, row, fold):
    return _apply(job, row, fold, "observed")


def clim_fixed(job, row, fold):
    return _apply(job, row, fold, "clim_fixed")


def observed_fixed(job, row, fold):
    return _apply(job, row, fold, "observed_fixed")
