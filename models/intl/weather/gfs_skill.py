"""How good the archived GFS rain forecasts are at the grounds: a check against NOAA GSOD daily rain.

A sample, not the observed table W1 builds: for every Test ground with an ISD station within 25 km (stations.csv,
rank 1), the GSOD daily summary for the years of its Tests (GSOD on AWS ends in August 2025). Days with PRCP flag
"I" (no precipitation report) or 99.99 are dropped.

GSOD days are not local calendar days and the reporting hours differ by country, so the forecast is summed over a
24-hour window [D 00 UTC + k, + 24 h) for each GSOD date D, with one shift k per host country chosen from -12..+12
hours by the correlation of log rain (an alignment choice, reported). Lead = (window start - issued) in days.

    python -m models.intl.weather.gfs_skill       # needs eccodes and the raw archive; writes the tables to PROC
"""
# %% imports
import io
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from models.intl.weather import gfs
from models.intl.weather.gfs_reduce import amount_in
from models.intl.weather.schema import STATIC, grounds

GSOD = "https://noaa-gsod-pds.s3.amazonaws.com"
RAW_OBS = gfs.GFS_RAW / "gsod_check"
MAX_KM = 25.0
WET = 1.0                     # mm in 24 h for a "rain day"
SHIFTS = range(-12, 13, 3)
H = 3600


# %% observations
def stations():
    s = pd.read_csv(STATIC / "stations.csv", dtype={"station": str})
    s = s[(s["network"] == "isd") & (s["km"] <= MAX_KM)].sort_values(["venue", "rank"]).drop_duplicates("venue")
    return s[["venue", "station", "name", "km"]]


def gsod(station, year):
    p = RAW_OBS / str(year) / f"{station}.csv"
    if not p.exists():
        b = gfs.http(f"{GSOD}/{year}/{station}.csv", timeout=60)
        if b is None:
            return None
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b)
    d = pd.read_csv(p, usecols=["DATE", "PRCP", "PRCP_ATTRIBUTES"], dtype={"PRCP_ATTRIBUTES": str})
    d = d[(d["PRCP"] < 99) & (d["PRCP_ATTRIBUTES"].str.strip() != "I")]
    return pd.DataFrame({"station": station, "date": d["DATE"], "obs_mm": d["PRCP"] * 25.4})


def observed(plan):
    st = stations()
    p = plan.merge(st, on="venue")
    jobs = sorted({(s, int(d[:4])) for s, ds in zip(p["station"], p["dates"]) for d in (ds[0], ds[-1])
                   if int(d[:4]) <= 2025})
    with ThreadPoolExecutor(4) as ex:
        got = [x for x in ex.map(lambda j: gsod(*j), jobs) if x is not None]
    return st, pd.concat(got, ignore_index=True).drop_duplicates(["station", "date"])


# %% forecast windows
def windows(plan, st, res=gfs.RES):
    """Forecast rain in [D 00 UTC + k, +24 h) for every GSOD date D inside each run's coverage and every shift k."""
    g = grounds().set_index("venue")
    p = plan.merge(st, on="venue")
    rows = []
    for (cycle, ), grp in p.groupby(["cycle"]):
        venues = sorted(grp["venue"].unique())
        fhs = sorted({f for x in grp["fh"] for f in x})
        pts = gfs.run_points(cycle, fhs, g.loc[venues, "lat"].to_numpy(float), g.loc[venues, "lon"].to_numpy(float), res)
        if pts.empty:
            continue
        for r in grp.itertuples():
            rain, _, _ = gfs.series(pts[pts["pt"] == venues.index(r.venue)], cycle)
            t0, t1, mm = rain
            if not len(t0):
                continue
            days = pd.date_range(pd.Timestamp(r.dates[0]) - pd.Timedelta(days=1), pd.Timestamp(r.dates[-1]) + pd.Timedelta(days=1))
            for D in days:
                base = pd.Timestamp(D, tz="UTC").timestamp()
                for k in SHIFTS:
                    a = base + k * H
                    v = amount_in(t0, t1, mm, a, a + 24 * H)
                    if np.isfinite(v):
                        rows.append((r.match_id, r.run, r.venue, r.country, r.station, str(D.date()), k,
                                     (a - r.issued.timestamp()) / 86400.0, v))
    return pd.DataFrame(rows, columns=["match_id", "run", "venue", "country", "station", "date", "shift", "lead", "fc_mm"])


# %% tables
def align(j):
    """Shift per country with the highest correlation of log1p(rain), forecast against observed."""
    c = j.groupby(["country", "shift"]).apply(lambda x: np.corrcoef(np.log1p(x["fc_mm"]), np.log1p(x["obs_mm"]))[0, 1],
                                               include_groups=False).rename("r").reset_index()
    best = c.loc[c.groupby("country")["r"].idxmax()].set_index("country")
    return best, c


def skill(j, by):
    """Rain-day reliability and amount summary for a grouping."""
    def f(x):
        fw, ow = x["fc_mm"] >= WET, x["obs_mm"] >= WET
        return pd.Series({"n": len(x), "obs_wet": ow.mean(), "fc_wet": fw.mean(),
                          "P(wet|fc wet)": ow[fw].mean() if fw.any() else np.nan,
                          "P(wet|fc dry)": ow[~fw].mean() if (~fw).any() else np.nan,
                          "hit": (fw & ow).sum() / max(ow.sum(), 1), "false": (fw & ~ow).sum() / max(fw.sum(), 1),
                          "fc_mean": x["fc_mm"].mean(), "obs_mean": x["obs_mm"].mean(),
                          "r_log": np.corrcoef(np.log1p(x["fc_mm"]), np.log1p(x["obs_mm"]))[0, 1]})
    return j.groupby(by).apply(f, include_groups=False)


def by_amount(j, edges=(0, 0.2, 1, 3, 10, np.inf)):
    """Observed rain-day frequency and amounts by forecast amount band (the reliability curve)."""
    b = pd.cut(j["fc_mm"], edges, right=False)
    return j.groupby([b], observed=True).agg(n=("obs_mm", "size"), fc_mean=("fc_mm", "mean"),
                                              obs_mean=("obs_mm", "mean"), obs_median=("obs_mm", "median"),
                                              P_wet=("obs_mm", lambda x: (x >= WET).mean()),
                                              P_5mm=("obs_mm", lambda x: (x >= 5).mean()))


def quantiles(j, qs=(0.5, 0.75, 0.9, 0.95, 0.99)):
    return pd.DataFrame({"fc_mm": j["fc_mm"].quantile(qs).values, "obs_mm": j["obs_mm"].quantile(qs).values,
                         "fc_sd": j["fc_mm"].std(), "obs_sd": j["obs_mm"].std()}, index=list(qs))


# %% resolution
def resolution(n=30, seed=1, shifts=None):
    """One-degree against quarter-degree rain on a sample of Tests (d1 runs, 2023 to August 2025), both against GSOD."""
    plan = gfs.match_plan(first="2023-01-01", last="2025-08-31")
    st, obs = observed(plan)
    has = obs.assign(year=obs["date"].str[:4]).groupby("station")["year"].agg(set)
    p = plan.merge(st[["venue", "station"]], on="venue")
    ok = [s in has.index and d[0][:4] in has[s] for s, d in zip(p["station"], p["dates"])]
    keep = p[ok & (p["run"] == "d1").to_numpy()]
    plan = plan[plan["run"] == "d1"].merge(keep[["match_id"]].drop_duplicates().sample(n, random_state=seed), on="match_id")
    gfs.fetch_runs(plan)
    gfs.fetch_rain_only(plan, "0p25")
    k = ["match_id", "station", "date", "shift"]
    j = windows(plan, st).merge(windows(plan, st, "0p25")[k + ["fc_mm"]], on=k, suffixes=("_1", "_q"))
    j = j.merge(obs, on=["station", "date"])
    if shifts is not None:
        j = j.merge(shifts[["shift"]].rename(columns={"shift": "best"}), left_on="country", right_index=True)
        j = j[j["shift"] == j["best"]]
    rows = []
    for c, lab in (("fc_mm_1", "one degree"), ("fc_mm_q", "quarter degree")):
        x, o = j[c], j["obs_mm"]
        rows.append({"grid": lab, "n": len(j), "mean_mm": x.mean(), "obs_mean": o.mean(),
                     "r_log_obs": np.corrcoef(np.log1p(x), np.log1p(o))[0, 1],
                     "fc_wet": (x >= WET).mean(), "P(wet|fc wet)": (o[x >= WET] >= WET).mean(),
                     "P(wet|fc dry)": (o[x < WET] >= WET).mean()})
    t = pd.DataFrame(rows)
    a, b = np.log1p(j["fc_mm_1"]), np.log1p(j["fc_mm_q"])
    t["r_log_between"] = np.corrcoef(a, b)[0, 1]
    t["P(same wet/dry)"] = ((j["fc_mm_1"] >= WET) == (j["fc_mm_q"] >= WET)).mean()
    t["mad_between_mm"] = np.mean(np.abs(j["fc_mm_1"] - j["fc_mm_q"]))
    return t, j


# %% main
def main():
    plan = gfs.match_plan(last="2025-08-31")
    st, obs = observed(plan)
    w = windows(plan, st)
    j = w.merge(obs.rename(columns={"date": "date"}), on=["station", "date"])
    best, c = align(j)
    j = j.merge(best[["shift"]].rename(columns={"shift": "best"}), left_on="country", right_index=True)
    j = j[j["shift"] == j["best"]].copy()
    j["lead_day"] = np.floor(j["lead"]).clip(0, 7).astype(int)
    # one row per station-date and lead day: the d1 and d3 runs can both cover a date at different leads
    out = gfs.PROC / "weather_gfs_skill_pairs.parquet"
    j.to_parquet(out, index=False)
    pd.set_option("display.width", 200)
    print("alignment (hours after 00 UTC, correlation of log rain):\n", best.round(3).to_string())
    print(f"\n{j['station'].nunique()} stations, {j['match_id'].nunique()} Tests, {len(j)} forecast-day pairs")
    print("\nby lead day\n", skill(j, "lead_day").round(3).to_string())
    print("\nby country (lead 1-3)\n", skill(j[j["lead_day"].between(1, 3)], "country").round(3).to_string())
    print("\nby forecast amount (lead 1-3)\n", by_amount(j[j["lead_day"].between(1, 3)]).round(3).to_string())
    print("\nby forecast amount (lead 4-7)\n", by_amount(j[j["lead_day"].between(4, 7)]).round(3).to_string())
    print("\nquantiles (lead 1-3)\n", quantiles(j[j["lead_day"].between(1, 3)]).round(2).to_string())
    t, _ = resolution(shifts=best)
    print("\nresolution sample (aligned shift)\n", t.round(3).to_string(index=False))
    print("\nstations\n", st.merge(j.groupby("station").size().rename("pairs"), left_on="station", right_index=True).to_string(index=False))


if __name__ == "__main__":
    main()
