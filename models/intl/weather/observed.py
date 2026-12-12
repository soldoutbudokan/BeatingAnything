"""Observed weather at Test grounds: NOAA hourly reports (ISD global-hourly) and daily totals (GHCN-Daily).

Fetch: every station-year file of the stations in stations.csv, 2001-2025 (the public ISD copy ends in August 2025),
and the whole GHCN-Daily record of the GHCN stations (to the present). Saved verbatim, gzipped, under
data/raw/weather/{isd/hourly,ghcn/by_station}/ with a fetch log. A saved file is never fetched again.

Reduce: each station's reports to one row per local calendar day at the ground (time zone of the ground the
station serves) in the shared schema (schema.DAY_COLS), kind "observed":

* rain amounts (AA1-AA4: period, mm). Cumulative reports that share a start (Indian synops count from 03 UTC) are
  differenced; then intervals are spread evenly over their hours, shortest first, never over an hour already filled.
  rain_24h_mm needs 20 of 24 hours filled, rain_play_mm 8 of the 10 playing hours (scaled up to 10).
* wet hours: an hour of the playing window is wet if a report in it shows precipitation (present weather MW 50-99,
  automated AW 40-99, or MW 20-27 / AW 20-26 in the hour before) or a one-hour rain amount of at least WET_HOUR_MM.
  wet_hours_play = 10 x wet / known hours, when at least 3 hours have a report (3-hourly synops give 3-4).
* cloud_play: mean of GA1-GA6 / GF1 total cover in oktas / 8 inside the window.

GHCN-Daily PRCP gives rain_24h_mm only. Its day is the observer's day (24 hours to the morning reading in
Australia, India, New Zealand, ...), so each country's shift (0 or -1 days) is chosen where ISD and GHCN overlap.

Ground rows: the best station with the field on that day (ISD rank 1, 2, 3, then GHCN 1, 2).

    python -m models.intl.weather.observed fetch       # downloads (about 12 GB raw, gzipped to about 2 GB)
    python -m models.intl.weather.observed reduce      # station days -> data/processed/intl/weather/station_days.parquet
    python -m models.intl.weather.observed grounds     # ground days -> ground_days.parquet (all days), test_days.parquet
"""
# %% imports
import gzip
import io
import json
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl.config import ROOT
from models.intl.weather import stations as st
from models.intl.weather.schema import DAY_COLS, PLAY_WINDOW, RAW, WET_HOUR_MM, grounds

HOURLY = "https://noaa-global-hourly-pds.s3.amazonaws.com/{y}/{s}.csv"
GHCN = "https://noaa-ghcn-pds.s3.amazonaws.com/csv/by_station/{s}.csv"
UA = {"User-Agent": "research-client"}
PROC = ROOT / "data" / "processed" / "intl" / "weather"
Y0, Y1 = 2001, 2025


# %% fetch
def _fetch(url, out, tries=5):
    if out.exists():
        return "cached"
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180) as r:
                body = r.read()
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(".part")
            tmp.write_bytes(gzip.compress(body, 6))
            tmp.rename(out)
            with open(out.parent / "fetch_log.jsonl", "a") as f:
                f.write(json.dumps({"url": url, "file": out.name, "bytes": len(body),
                                    "fetched_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}) + "\n")
            return "ok"
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return "404"
            time.sleep(5 * (k + 1))
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
            time.sleep(5 * (k + 1))
    return "failed"


def fetch(workers=4):
    t = st.load()
    ls = st.isd_listing()
    ids = set(t.loc[t["network"] == "isd", "station"])
    todo = [(HOURLY.format(y=y, s=s), RAW / "isd" / "hourly" / str(y) / f"{s}.csv.gz")
            for s, y in ls.loc[ls["id"].isin(ids), ["id", "year"]].itertuples(index=False)]
    todo += [(GHCN.format(s=s), RAW / "ghcn" / "by_station" / f"{s}.csv.gz") for s in sorted(set(t.loc[t["network"] == "ghcn", "station"]))]
    print(f"{len(todo)} files", flush=True)
    done = {}
    with ThreadPoolExecutor(workers) as ex:
        for k, r in enumerate(ex.map(lambda a: _fetch(*a), todo)):
            done[r] = done.get(r, 0) + 1
            if k % 200 == 0:
                print(k, done, flush=True)
    print(done)


# %% parse ISD
WET_MW = set(range(50, 100))
WET_MW_PAST = set(range(20, 28)) - {22, 26}                # precipitation (not snow) in the past hour
WET_AW = set(range(40, 100))
WET_AW_PAST = {20, 21, 23, 24, 25, 26}


def _code(s):
    """First comma field of an ISD additional-data column as int (NaN-safe)."""
    return pd.to_numeric(s.astype("string").str.split(",").str[0], errors="coerce")


def read_isd(path):
    cols = ["DATE", "REPORT_TYPE"] + [f"AA{k}" for k in range(1, 5)] + [f"MW{k}" for k in range(1, 4)] + \
           [f"AW{k}" for k in range(1, 4)] + ["GF1"]
    raw = gzip.decompress(Path(path).read_bytes())
    d = pd.read_csv(io.BytesIO(raw), usecols=lambda c: c in cols, dtype=str, low_memory=False)
    for c in cols:
        if c not in d:
            d[c] = pd.NA
    d["t"] = pd.to_datetime(d["DATE"], utc=True, errors="coerce")
    return d[d["t"].notna()]


def rain_records(d):
    """(start, end, mm) rain intervals from AA1-AA4, cumulative reports differenced. Times are UTC."""
    recs = []
    for c in ("AA1", "AA2", "AA3", "AA4"):
        s = d[c].dropna()
        if not len(s):
            continue
        p = s.str.split(",", expand=True)
        if p.shape[1] < 4:
            continue
        per = pd.to_numeric(p[0], errors="coerce")
        mm = pd.to_numeric(p[1], errors="coerce") / 10.0
        q = p[3].astype(str)
        ok = per.between(1, 24) & mm.notna() & (mm < 999) & ~q.isin(["2", "3", "6", "7"])
        e = d.loc[s.index, "t"][ok]
        recs.append(pd.DataFrame({"end": e.to_numpy(), "per": per[ok].to_numpy().astype(int), "mm": mm[ok].to_numpy()}))
    if not recs:
        return pd.DataFrame(columns=["start", "end", "mm"])
    r = pd.concat(recs, ignore_index=True)
    r["end"] = pd.to_datetime(r["end"], utc=True).dt.floor("h")
    r = r.drop_duplicates(["end", "per"])
    r["start"] = r["end"] - pd.to_timedelta(r["per"], unit="h")
    out = []
    for s0, g in r.groupby("start"):                          # same start: cumulative -> increments
        g = g.sort_values("end")
        prev_e, prev_mm = s0, 0.0
        for e, mm in zip(g["end"], g["mm"]):
            out.append((prev_e, e, max(mm - prev_mm, 0.0)))
            prev_e, prev_mm = e, max(mm, prev_mm)
    return pd.DataFrame(out, columns=["start", "end", "mm"])


def hourly_rain(recs):
    """Frame hour(UTC start) -> mm and the length of the interval it came from (h), intervals spread evenly,
    shortest first, never over a filled hour."""
    if not len(recs):
        return pd.DataFrame(columns=["mm", "h"], dtype=float)
    recs = recs.assign(h=((recs["end"] - recs["start"]).dt.total_seconds() // 3600).astype(int))
    recs = recs[recs["h"] > 0].sort_values(["h", "end"])
    filled = {}
    for s0, h, mm in zip(recs["start"], recs["h"], recs["mm"]):
        hrs = [s0 + pd.Timedelta(hours=k) for k in range(h)]
        if any(x in filled for x in hrs):
            continue
        for x in hrs:
            filled[x] = (mm / h, h)
    return pd.DataFrame.from_dict(filled, orient="index", columns=["mm", "h"]).sort_index()


def wet_flags(d):
    """Series hour(UTC start) -> 1 wet / 0 dry for every hour with a report."""
    t = d["t"].dt.floor("h")
    wet = pd.Series(False, index=d.index)
    past = pd.Series(False, index=d.index)
    for c in ("MW1", "MW2", "MW3"):
        k = _code(d[c])
        wet |= k.isin(WET_MW).fillna(False).astype(bool)
        past |= k.isin(WET_MW_PAST).fillna(False).astype(bool)
    for c in ("AW1", "AW2", "AW3"):
        k = _code(d[c])
        wet |= k.isin(WET_AW).fillna(False).astype(bool)
        past |= k.isin(WET_AW_PAST).fillna(False).astype(bool)
    now = pd.DataFrame({"h": t, "w": wet.astype(int)}).groupby("h")["w"].max()
    prev = pd.DataFrame({"h": t - pd.Timedelta(hours=1), "w": past.astype(int)}).groupby("h")["w"].max()
    out = now.reindex(now.index.union(prev.index)).fillna(0)
    return np.maximum(out, prev.reindex(out.index).fillna(0)).astype(int)


def cloud(d):
    """Series hour -> total cloud 0-1 from GF1 (oktas; 9/10 = obscured / missing)."""
    k = _code(d["GF1"])
    ok = k.between(0, 8)
    return pd.DataFrame({"h": d["t"].dt.floor("h")[ok], "c": k[ok] / 8.0}).groupby("h")["c"].mean()


def station_days(paths, tz, station):
    """Local-day rows in the shared schema for one ISD station's files."""
    frames = [read_isd(p) for p in paths]
    d = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if not len(d):
        return None
    d = d.sort_values("t").drop_duplicates(["DATE", "REPORT_TYPE"])
    rain = hourly_rain(rain_records(d))
    wet = wet_flags(d)
    cl = cloud(d)
    rep = pd.Series(1, index=d["t"].dt.floor("h").unique())
    if len(rain):                                             # a one-hour rain amount of >= WET_HOUR_MM is wet too
        one = rain.loc[rain["h"] == 1, "mm"]
        wet = wet.reindex(wet.index.union(one.index)).fillna(0)
        wet = np.maximum(wet, (one.reindex(wet.index).fillna(0) >= WET_HOUR_MM).astype(int))
        rep = rep.reindex(rep.index.union(one.index)).fillna(1)
    rain = rain["mm"] if len(rain) else pd.Series(dtype=float)
    hrs = pd.date_range(rep.index.min().floor("D") - pd.Timedelta(days=1), rep.index.max().ceil("D") + pd.Timedelta(days=1),
                        freq="h", tz="UTC")
    H = pd.DataFrame(index=hrs)
    H["rep"] = rep.reindex(hrs).notna()
    H["wet"] = wet.reindex(hrs)
    H["rain"] = rain.reindex(hrs)
    H["cloud"] = cl.reindex(hrs)
    loc = hrs.tz_convert(tz)
    H["day"] = loc.strftime("%Y-%m-%d")
    H["play"] = (loc.hour >= PLAY_WINDOW[0]) & (loc.hour < PLAY_WINDOW[1])
    H["wet"] = H["wet"].where(H["rep"])
    g = H.groupby("day")
    P = H[H["play"]].groupby("day")
    nplay = PLAY_WINDOW[1] - PLAY_WINDOW[0]
    out = pd.DataFrame({
        "rain_24h_mm": g["rain"].sum().where(g["rain"].count() >= 20),
        "rain_play_mm": (P["rain"].sum() * nplay / P["rain"].count().clip(lower=1)).where(P["rain"].count() >= 8),
        "wet_hours_play": (P["wet"].sum() * nplay / P["wet"].count().clip(lower=1)).where(P["wet"].count() >= 3),
        "cloud_play": P["cloud"].mean(),
        "n_rep_play": P["rep"].sum(),
    }).reset_index().rename(columns={"day": "date_local"})
    out = out[out[["rain_24h_mm", "rain_play_mm", "wet_hours_play", "cloud_play"]].notna().any(axis=1)]
    return out.assign(station=station, source="isd")


def read_ghcn(path):
    d = pd.read_csv(io.BytesIO(gzip.decompress(Path(path).read_bytes())), dtype=str)
    d = d[(d["ELEMENT"] == "PRCP") & (d["Q_FLAG"].isna())]
    return pd.DataFrame({"date": pd.to_datetime(d["DATE"], format="%Y%m%d"), "mm": pd.to_numeric(d["DATA_VALUE"]) / 10.0})


# %% reduce
def _one_station(args):
    station, tz = args
    paths = [p for p in sorted((RAW / "isd" / "hourly").glob(f"*/{station}.csv.gz")) if Y0 <= int(p.parent.name) <= Y1]
    try:
        return station_days(paths, tz, station)
    except Exception as e:  # noqa: BLE001 (one bad station must not stop the rest; reported)
        print("fail", station, e, flush=True)
        return None


def reduce(workers=3):
    """Every ISD station's days (one station per task) -> station_days.parquet; GHCN days -> ghcn_days.parquet."""
    from concurrent.futures import ProcessPoolExecutor
    t = st.load()
    tz = grounds().set_index("venue")["tz"]
    isd = t[t["network"] == "isd"].drop_duplicates("station")
    PROC.mkdir(parents=True, exist_ok=True)
    out = []
    with ProcessPoolExecutor(workers) as ex:
        for k, r in enumerate(ex.map(_one_station, [(s, tz[v]) for s, v in zip(isd["station"], isd["venue"])])):
            if r is not None:
                out.append(r)
            if k % 20 == 0:
                print(k, flush=True)
    sd = pd.concat(out, ignore_index=True)
    sd.to_parquet(PROC / "station_days.parquet", index=False)
    g = []
    for s in sorted(set(t.loc[t["network"] == "ghcn", "station"])):
        p = RAW / "ghcn" / "by_station" / f"{s}.csv.gz"
        if p.exists():
            x = read_ghcn(p)
            g.append(x[x["date"] >= "2000-12-01"].assign(station=s))
    gd = pd.concat(g, ignore_index=True)
    gd.to_parquet(PROC / "ghcn_days.parquet", index=False)
    print(len(sd), len(gd))
    return sd, gd


# %% GHCN day shift
def ghcn_shift(t, sd, gd):
    """Per country, the shift (0 or -1 days) of GHCN dates that best matches ISD local-day totals at the same ground."""
    out = {}
    isd1 = t[(t["network"] == "isd")]
    gh1 = t[(t["network"] == "ghcn")]
    for c in sorted(t["country"].unique()):
        best, best_r = 0, -1.0
        pairs = isd1[isd1["country"] == c].merge(gh1[gh1["country"] == c], on="venue", suffixes=("_i", "_g"))
        pairs = pairs[(pairs["rank_i"] == 1) & (pairs["rank_g"] == 1)]
        if not len(pairs):
            out[c] = 0
            continue
        for sh in (0, -1):
            a, b = [], []
            for p in pairs.itertuples(index=False):
                x = sd.loc[sd["station"] == p.station_i, ["date_local", "rain_24h_mm"]].dropna()
                y = gd[gd["station"] == p.station_g]
                y = y.assign(date_local=(y["date"] + pd.Timedelta(days=sh)).dt.strftime("%Y-%m-%d"))
                j = x.merge(y, on="date_local")
                a += list(j["rain_24h_mm"])
                b += list(j["mm"])
            r = np.corrcoef(a, b)[0, 1] if len(a) > 50 else -1.0
            if r > best_r:
                best, best_r = sh, r
        out[c] = best
        print(c, "GHCN shift", best, round(best_r, 3), flush=True)
    return out


# %% ground days
FIELDS = ["rain_24h_mm", "rain_play_mm", "wet_hours_play", "cloud_play"]


def ground_days(t=None, sd=None, gd=None, shift=None):
    """One row per ground and local day (2001 on): each field from the best-ranked station that has it."""
    t = st.load() if t is None else t
    sd = pd.read_parquet(PROC / "station_days.parquet") if sd is None else sd
    gd = pd.read_parquet(PROC / "ghcn_days.parquet") if gd is None else gd
    shift = ghcn_shift(t, sd, gd) if shift is None else shift
    rows = []
    for v, tt in t.groupby("venue"):
        c = tt["country"].iloc[0]
        parts = []
        for r in tt.sort_values(["network", "rank"], key=lambda s: s.map({"isd": 0, "ghcn": 1}) if s.name == "network" else s).itertuples(index=False):
            if r.network == "isd":
                x = sd.loc[sd["station"] == r.station, ["date_local"] + FIELDS].copy()
                x["source"] = "isd"
            else:
                y = gd[gd["station"] == r.station]
                x = pd.DataFrame({"date_local": (y["date"] + pd.Timedelta(days=shift.get(c, 0))).dt.strftime("%Y-%m-%d"),
                                  "rain_24h_mm": y["mm"].to_numpy()})
                for f in FIELDS[1:]:
                    x[f] = np.nan
                x["source"] = "ghcn"
            x["station"] = r.station
            parts.append(x.set_index("date_local"))
        days = sorted(set().union(*[set(p.index) for p in parts]))
        out = pd.DataFrame(index=pd.Index(days, name="date_local"))
        src = pd.Series("", index=out.index)
        for f in FIELDS:
            col = pd.Series(np.nan, index=out.index)
            for p in parts:
                pp = p[~p.index.duplicated()]
                fill = col.isna() & pp[f].reindex(out.index).notna()
                col[fill] = pp[f].reindex(out.index)[fill]
                if f in ("wet_hours_play", "rain_24h_mm"):
                    lab = pp["source"].reindex(out.index).astype(str) + ":" + pp["station"].reindex(out.index).astype(str)
                    src[fill & (src == "")] = lab[fill & (src == "")]
            out[f] = col
        out = out.reset_index().assign(venue=v, source=src.to_numpy())
        rows.append(out)
    g = pd.concat(rows, ignore_index=True)
    g["kind"], g["issued_utc"], g["lead_days"] = "observed", "", np.nan
    g = g[g["date_local"] >= "2001-01-01"]
    return g[list(DAY_COLS)].astype(DAY_COLS)


def test_days(g, matches):
    """The five scheduled days of every Test from its first day, with the ground's observed rows (NaN when none)."""
    m = matches[["match_id", "date", "venue"]].copy()
    rows = []
    for r in m.itertuples(index=False):
        for k in range(5):
            rows.append((r.match_id, k + 1, r.venue, (r.date + pd.Timedelta(days=k)).strftime("%Y-%m-%d")))
    d = pd.DataFrame(rows, columns=["match_id", "day", "venue", "date_local"])
    return d.merge(g, on=["venue", "date_local"], how="left")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "grounds"
    if cmd == "fetch":
        fetch()
    elif cmd == "reduce":
        reduce()
    elif cmd == "grounds":
        g = ground_days()
        g.to_parquet(PROC / "ground_days.parquet", index=False)
        m = pd.read_parquet(ROOT / "data" / "processed" / "intl" / "test" / "matches.parquet")
        td = test_days(g, m)
        td.to_parquet(PROC / "test_days.parquet", index=False)
        print(td[["rain_24h_mm", "rain_play_mm", "wet_hours_play", "cloud_play"]].notna().mean().round(3).to_string())
