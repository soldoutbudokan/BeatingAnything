"""Rain climatology per Test ground and time of year, from every observed day (not only match days).

The time-lost model works in wet playing hours a day (w, 0-10: hours of 09:00-19:00 local with rain). Where a
day has hourly reports, w is measured; where it has only a daily total (GHCN after August 2025, gaps), w is the
mean w of days with a similar total in the same country (wet_from_rain).

For each ground and each of 24 half-month points (the 1st and 16th of each month), days within 15 days either side
in every year are pooled (so the table is smoothed over the calendar):

* n_days, rain_day (share of days with >= 1 mm), rain_mm (mean daily rain), wet_hours (mean w),
* p_wet (share of days with w >= 0.5), p_wd and p_ww (chance of a wet day after a dry and after a wet day),
* q05 ... q95: ten quantiles of w on wet days.

Grounds with few days are shrunk toward their country (k = 60 days for the shares, 30 wet days for the quantiles).
The tracked table (static/weather/climatology.csv) uses every year; a backtest fold builds its own from the days
before its cut-off (clim_table(g, before=cut)).

    python -m models.intl.weather.climatology      # needs data/processed/intl/weather/ground_days.parquet
"""
# %% imports
import numpy as np
import pandas as pd

from models.intl.weather.schema import STATIC, grounds

CLIM = STATIC / "climatology.csv"
WFR = STATIC / "wet_from_rain.csv"
RAIN_BINS = [0.0, 0.1, 1.0, 3.0, 10.0, 25.0, np.inf]
WET_DAY = 0.5                     # wet playing hours that make a day "wet"
HALF = 15                         # days either side of each half-month point
K_SHARE, K_Q = 60.0, 30.0
QS = np.arange(0.05, 1.0, 0.1)
QCOLS = [f"q{int(round(q * 100)):02d}" for q in QS]
# day of year of the 1st and 16th of each month (non-leap year)
POINTS = [pd.Timestamp(2001, m, d).dayofyear for m in range(1, 13) for d in (1, 16)]


# %% wet hours from a daily total
def wet_from_rain(g, country):
    """Mean wet playing hours by country and daily-rain bin, from days that have both (ISD hourly days)."""
    d = g[g["wet_hours_play"].notna() & g["rain_24h_mm"].notna()].copy()
    d["country"] = d["venue"].map(country)
    d["bin"] = pd.cut(d["rain_24h_mm"], RAIN_BINS, right=False, labels=False)
    t = d.groupby(["country", "bin"])["wet_hours_play"].agg(["mean", "count"]).reset_index()
    p = d.groupby("bin")["wet_hours_play"].mean()
    t["pooled"] = t["bin"].map(p)
    t["w"] = (t["mean"] * t["count"] + 20 * t["pooled"]) / (t["count"] + 20)
    pool = pd.DataFrame({"country": "_pooled", "bin": p.index, "w": p.to_numpy(), "count": d.groupby("bin").size().to_numpy()})
    return pd.concat([t[["country", "bin", "w", "count"]], pool], ignore_index=True)


def effective_w(days, country_of, wfr):
    """w for each day row: measured wet playing hours, else the mean for its daily rain bin, else NaN."""
    w = days["wet_hours_play"].astype(float).to_numpy().copy()
    miss = np.isnan(w) & days["rain_24h_mm"].notna().to_numpy()
    if miss.any():
        tab = {(c, int(b)): v for c, b, v in zip(wfr["country"], wfr["bin"], wfr["w"])}
        b = pd.cut(days.loc[miss, "rain_24h_mm"], RAIN_BINS, right=False, labels=False).to_numpy()
        c = days.loc[miss, "venue"].map(country_of).to_numpy()
        w[miss] = [tab.get((cc, int(bb)), tab.get(("_pooled", int(bb)), np.nan)) for cc, bb in zip(c, b)]
    return w


# %% table
def _circ(doy, centre):
    d = np.abs(doy - centre)
    return np.minimum(d, 365 - d)


def clim_table(g, before=None, wfr=None):
    """Climatology by ground and half-month point from ground days (venue, date_local, rain_24h_mm, wet_hours_play),
    using days before `before` only when given."""
    gr = grounds()
    country = gr.set_index("venue")["country"]
    g = g[g["date_local"] < str(pd.Timestamp(before).date())] if before is not None else g
    wfr = wet_from_rain(g, country) if wfr is None else wfr
    d = g[["venue", "date_local", "rain_24h_mm", "wet_hours_play"]].copy()
    d["w"] = effective_w(d, country, wfr)
    dt = pd.to_datetime(d["date_local"])
    d["doy"] = np.minimum(dt.dt.dayofyear.to_numpy(), 365)
    d = d.sort_values(["venue", "date_local"])
    prev_day = (dt - pd.Timedelta(days=1)).dt.strftime("%Y-%m-%d")
    key = d["venue"] + "|" + d["date_local"]
    wmap = pd.Series(d["w"].to_numpy(), index=key.to_numpy())
    d["w_prev"] = (d["venue"] + "|" + prev_day.loc[d.index]).map(wmap)
    d["country"] = d["venue"].map(country)
    rows = []
    for c_or_v, level in ((d["country"], "country"), (d["venue"], "venue")):
        for name, x in d.groupby(c_or_v):
            doy = x["doy"].to_numpy()
            for k, ctr in enumerate(POINTS):
                s = x[_circ(doy, ctr) <= HALF]
                ok = s["w"].notna()
                wet = s.loc[ok, "w"] >= WET_DAY
                pr = s["w_prev"].notna() & ok
                pw = s.loc[pr, "w_prev"] >= WET_DAY
                cw = s.loc[pr, "w"] >= WET_DAY
                ww = s.loc[ok & (s["w"] >= WET_DAY), "w"].to_numpy()
                r = {"level": level, "key": name, "period": k + 1, "doy": ctr, "n_days": int(ok.sum()),
                     "n_rain": int(s["rain_24h_mm"].notna().sum()),
                     "rain_day": float((s["rain_24h_mm"] >= 1.0).mean()) if s["rain_24h_mm"].notna().any() else np.nan,
                     "rain_mm": float(s["rain_24h_mm"].mean()), "wet_hours": float(s.loc[ok, "w"].mean()) if ok.any() else np.nan,
                     "p_wet": float(wet.mean()) if ok.any() else np.nan,
                     "n_dry_prev": int((~pw).sum()), "n_wet_prev": int(pw.sum()),
                     "p_wd": float(cw[~pw].mean()) if (~pw).any() else np.nan,
                     "p_ww": float(cw[pw].mean()) if pw.any() else np.nan, "n_wet": len(ww)}
                for qc, q in zip(QCOLS, QS):
                    r[qc] = float(np.quantile(ww, q)) if len(ww) else np.nan
                rows.append(r)
    t = pd.DataFrame(rows)
    ct = t[t["level"] == "country"].set_index(["key", "period"])
    v = t[t["level"] == "venue"].copy()
    v["country"] = v["key"].map(country)
    pooled_nan = t[t["level"] == "country"].groupby("period")[["rain_day", "rain_mm", "wet_hours", "p_wet", "p_wd", "p_ww"] + QCOLS].mean()
    out = []
    for r in v.itertuples(index=False):
        c = ct.loc[(r.country, r.period)] if (r.country, r.period) in ct.index else pooled_nan.loc[r.period]
        rr = r._asdict()
        rr["venue"] = rr.pop("key")
        for col, n, k in (("rain_day", r.n_rain, K_SHARE), ("rain_mm", r.n_rain, K_SHARE), ("wet_hours", r.n_days, K_SHARE),
                          ("p_wet", r.n_days, K_SHARE), ("p_wd", r.n_dry_prev, K_SHARE), ("p_ww", r.n_wet_prev, K_SHARE)):
            x, px = rr[col], c[col]
            rr[col] = px if not np.isfinite(x) else (n * x + k * px) / (n + k) if np.isfinite(px) else x
        for qc in QCOLS:
            x, px = rr[qc], c[qc]
            rr[qc] = px if not np.isfinite(x) else (r.n_wet * x + K_Q * px) / (r.n_wet + K_Q) if np.isfinite(px) else x
        out.append(rr)
    v = pd.DataFrame(out)
    # grounds with no station day at all get their country's row
    missing = set(gr["venue"]) - set(v["venue"])
    for vv in missing:
        c = country[vv]
        for k in range(len(POINTS)):
            rr = (ct.loc[(c, k + 1)] if (c, k + 1) in ct.index else pooled_nan.loc[k + 1]).to_dict()
            rr.update({"venue": vv, "country": c, "period": k + 1, "doy": POINTS[k], "n_days": 0, "n_rain": 0, "n_wet": 0})
            out.append(rr)
    v = pd.DataFrame(out)
    cols = ["venue", "country", "period", "doy", "n_days", "rain_day", "rain_mm", "wet_hours", "p_wet", "p_wd", "p_ww"] + QCOLS
    v = v[cols].sort_values(["venue", "period"]).reset_index(drop=True)
    for c in cols[5:]:
        v[c] = v[c].astype(float).round(3)
    return v


def period_of(date_local):
    """Index (1-24) of the nearest half-month point to a date."""
    doy = min(pd.Timestamp(str(date_local)[:10]).dayofyear, 365)
    return int(np.argmin(_circ(np.array(POINTS), doy))) + 1


def load():
    return pd.read_csv(CLIM)


def build(g=None):
    from models.intl.weather.observed import PROC
    g = pd.read_parquet(PROC / "ground_days.parquet") if g is None else g
    country = grounds().set_index("venue")["country"]
    wfr = wet_from_rain(g, country)
    wfr.assign(w=wfr["w"].round(3)).to_csv(WFR, index=False)
    t = clim_table(g, wfr=wfr)
    t.to_csv(CLIM, index=False)
    return t


if __name__ == "__main__":
    t = build()
    pd.set_option("display.width", 200)
    show = ["the wanderers stadium", "old trafford", "perth stadium", "m chinnaswamy stadium", "galle international stadium"]
    print(t[t["venue"].isin(show)].pivot_table(index="period", columns="venue", values="wet_hours").round(2).to_string())
    print(t[t["venue"].isin(show)].pivot_table(index="period", columns="venue", values="p_wet").round(2).to_string())
