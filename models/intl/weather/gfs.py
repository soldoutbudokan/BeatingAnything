"""Archived GFS forecasts at the Test grounds, from NOAA's GFS archive on AWS (no key).

For every Test from 2021 two runs are taken: the latest run public at least 24 hours before the start of day one
("d1") and the latest public at least 72 hours before ("d3"). Day one starts at the opening of the playing window
(09:00 local, schema.PLAY_WINDOW): matches.parquet has no start times, and 09:00 is no later than any real start,
so the rule errs early.

"Public": a GFS cycle at hour C is taken as public at C + 5 h (PUBLIC_DELAY_H). On AWS the one-degree files out to
f200 carry timestamps 3.5 to 4.5 h after the cycle, so 5 h is on the late side. issued_utc in the output is that
public time, never the nominal cycle time. A run is used only if issued_utc <= start - lead.

Fields, one-degree grid, bilinear interpolation to the ground:
  APCP (precipitation) buckets every 3 h. GFS accumulates rain from the last multiple of 6 h: the f+3 file holds
       the 3-hour bucket and the f+6 file the 6-hour bucket, so the second 3 hours are f+6 minus f+3.
  TCDC (total cloud, entire atmosphere) 6-hour means, from the files at multiples of 6 h.
  CAPE (surface) instantaneous every 6 h.
Each requested field is one HTTP range request, using the byte offsets in the .idx index. Raw bytes are saved
verbatim under data/raw/weather/gfs/<res>/<cycle>/fFFF.grb2 with a .json sidecar (index lines, URL, fetch time)
and never fetched twice. Decoding needs eccodes (`pip install eccodes`), imported lazily; nothing else does.

    python -m models.intl.weather.gfs plan                 # runs, files and an estimated download size
    python -m models.intl.weather.gfs fetch [--limit N]    # download (resumable)
    python -m models.intl.weather.gfs build                # decode -> weather_forecast_days.parquet + tracked csv.gz
    python -m models.intl.weather.gfs upcoming             # current run for upcoming Tests in schedule.json
"""
# %% imports
import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl.config import ROOT
from models.intl.weather import gfs_reduce as red
from models.intl.weather.schema import RAW, STATIC, grounds, local_day_utc, play_window_utc

BUCKET = "https://noaa-gfs-bdp-pds.s3.amazonaws.com"
UA = "research-client"
RES = "1p00"
PUBLIC_DELAY_H = 5
LEADS = {"d1": 24, "d3": 72}           # run tag -> minimum hours between public time and the start of day one
DAYS = 5
FIRST = "2021-01-01"
V16 = datetime(2021, 3, 22, 12, tzinfo=timezone.utc)   # GFS v16: files move under atmos/
GFS_RAW = RAW / "gfs"
PROC = ROOT / "data" / "processed" / "intl" / "test"
OUT = PROC / "weather_forecast_days.parquet"
TRACKED = STATIC / "forecast_days_gfs.csv.gz"
UPCOMING = PROC / "weather_forecast_upcoming.csv"
FALLBACK = GFS_RAW / RES / "missing_runs.json"     # runs found incomplete on AWS
H = 3600
THREADS = 8


# %% runs
def cycle_before(t, lead_h):
    """Latest cycle (UTC datetime) whose public time is at least lead_h hours before t."""
    x = t - timedelta(hours=lead_h + PUBLIC_DELAY_H)
    return x.replace(hour=x.hour - x.hour % 6, minute=0, second=0, microsecond=0)


def fh_needed(cycle, tz, dates):
    """Forecast hours (multiples of 3) covering the local days, plus one bucket before for de-accumulation."""
    a = local_day_utc(dates[0], tz)[0]
    b = local_day_utc(dates[-1], tz)[1]
    lo = int(np.floor((a - cycle).total_seconds() / H / 3)) * 3
    hi = int(np.ceil((b - cycle).total_seconds() / H / 3)) * 3
    lo -= 3 if lo % 6 == 0 else 0     # a 6-hour bucket needs the 3-hour one before it
    return list(range(max(lo, 3), hi + 4, 3))


def match_plan(first=FIRST, last=None):
    """One row per Test and run tag: venue, local dates, cycle, issued time, forecast hours."""
    m = pd.read_parquet(PROC / "matches.parquet", columns=["match_id", "date", "venue", "country"])
    m = m[m["date"].astype(str) >= first]
    if last:
        m = m[m["date"].astype(str) <= last]
    g = grounds().set_index("venue")
    rows = []
    for r in m.itertuples():
        tz = g.at[r.venue, "tz"]
        dates = [str((pd.Timestamp(r.date) + pd.Timedelta(days=k)).date()) for k in range(DAYS)]
        t0 = play_window_utc(dates[0], tz)[0]
        for tag, lead in LEADS.items():
            c = substitute(cycle_before(t0, lead))
            rows.append({"match_id": str(r.match_id), "venue": r.venue, "country": r.country, "tz": tz,
                         "dates": dates, "start_utc": t0, "run": tag, "cycle": c,
                         "issued": c + timedelta(hours=PUBLIC_DELAY_H), "fh": fh_needed(c, tz, dates)})
    return pd.DataFrame(rows)


def substitute(c, sub=None):
    """A run missing from the archive is replaced by the run before it (older, so still public in time)."""
    sub = load_fallback() if sub is None else sub
    while c.strftime("%Y%m%d%H") in sub:
        c -= timedelta(hours=6)
    return c


def load_fallback():
    return set(json.loads(FALLBACK.read_text())) if FALLBACK.exists() else set()


def find_gaps(plan, res=RES):
    """Runs with any needed file absent after fetching (and no later success): recorded so the plan steps back."""
    miss = {c for c, fhs in zip(plan["cycle"], plan["fh"]) for f in fhs
            if not raw_path(c, f, res).with_suffix(".json").exists()}
    gaps = sorted(load_fallback() | {c.strftime("%Y%m%d%H") for c in miss if c >= datetime(2021, 1, 1, tzinfo=timezone.utc)})
    FALLBACK.parent.mkdir(parents=True, exist_ok=True)
    FALLBACK.write_text(json.dumps(gaps, indent=1))
    return gaps


def wanted(fh):
    """Fields requested from one file."""
    w = ["APCP"]
    if fh % 6 == 0:
        w += ["TCDC", "CAPE"]
    return w


# %% http
def http(url, rng=None, timeout=60, tries=5):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **({"Range": f"bytes={rng}"} if rng else {})})
    wait = 2.0
    for k in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return None
            if k == tries - 1:
                raise
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
            if k == tries - 1:
                raise
        time.sleep(wait)
        wait *= 2
    return None


def key(cycle, fh, res=RES, atmos=None):
    atmos = cycle >= V16 if atmos is None else atmos
    d, hh = cycle.strftime("%Y%m%d"), cycle.strftime("%H")
    return f"gfs.{d}/{hh}/{'atmos/' if atmos else ''}gfs.t{hh}z.pgrb2.{res}.f{fh:03d}"


# %% index
LINE = re.compile(r"^(\d+):(\d+):d=(\d{10}):([^:]+):([^:]+):([^:]*):")


def parse_idx(text):
    out = []
    for ln in text.splitlines():
        m = LINE.match(ln)
        if m:
            out.append((int(m.group(1)), int(m.group(2)), m.group(4), m.group(5), m.group(6), ln))
    return out


def pick(lines, fh, var):
    """Index of the line holding the field, or None. APCP: the bucket ending at fh (3 or 6 hours long)."""
    for i, (_, _, v, lev, step, _) in enumerate(lines):
        if var == "APCP" and v == "APCP" and lev == "surface":
            m = re.match(r"(\d+)-(\d+) hour acc fcst", step)
            if m and int(m.group(2)) == fh and int(m.group(1)) in (fh - 3, fh - 6):
                return i
        elif var == "TCDC" and v == "TCDC" and lev == "entire atmosphere" and step == f"{fh - 6}-{fh} hour ave fcst":
            return i
        elif var == "CAPE" and v == "CAPE" and lev == "surface" and step == f"{fh} hour fcst":
            return i
    return None


def ranges(lines, fh, want):
    """[(first byte, last byte or None, line)] for the wanted fields; raises KeyError if one is missing."""
    out = []
    for var in want:
        i = pick(lines, fh, var)
        if i is None or i + 1 >= len(lines) or lines[i + 1][0] != lines[i][0] + 1:
            raise KeyError(var)
        out.append((lines[i][1], lines[i + 1][1] - 1, lines[i][5]))
    return sorted(out)


# %% fetch
def raw_path(cycle, fh, res=RES):
    return GFS_RAW / res / cycle.strftime("%Y%m%d%H") / f"f{fh:03d}.grb2"


def fetch_file(cycle, fh, res=RES, want=None):
    """Download the wanted fields of one file (one range request each) and save them; returns the path or None."""
    want = want or wanted(fh)
    out = raw_path(cycle, fh, res)
    side = out.with_suffix(".json")
    if out.exists() and side.exists():
        return out
    for atmos in ([cycle >= V16, cycle < V16]):
        url = f"{BUCKET}/{key(cycle, fh, res, atmos)}"
        tail = http(url + ".idx", rng="-16000")
        if tail is None:
            continue
        text = tail.decode("ascii", "replace")
        try:
            rr = ranges(parse_idx(text), fh, want)
        except KeyError:
            full = http(url + ".idx")
            if full is None:
                return None
            text = full.decode("ascii", "replace")
            try:
                rr = ranges(parse_idx(text), fh, want)
            except KeyError:
                return None
        parts = []
        for a, b, _ in rr:
            body = http(url, rng=f"{a}-{b}")
            if body is None or body[:4] != b"GRIB" or len(body) != b - a + 1:
                return None
            parts.append(body)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"".join(parts))
        side.write_text(json.dumps({"url": url, "fetched_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                    "records": [ln for _, _, ln in rr]}, indent=1))
        return out
    return None


def fetch_runs(plan, res=RES, limit=None, log=print):
    """Fetch every (cycle, fh) the plan needs. Returns the number of files missing afterwards."""
    jobs = sorted({(c, f) for c, fhs in zip(plan["cycle"], plan["fh"]) for f in fhs})
    todo = [(c, f) for c, f in jobs if not raw_path(c, f, res).with_suffix(".json").exists()]
    todo = todo[:limit] if limit else todo
    log(f"{len(jobs)} files needed, {len(jobs) - len(todo)} cached, fetching {len(todo)}")
    missing, t = 0, time.time()
    with ThreadPoolExecutor(THREADS) as ex:
        for k, p in enumerate(ex.map(lambda cf: _safe_fetch(cf[0], cf[1], res), todo)):
            missing += p is None
            if (k + 1) % 500 == 0:
                log(f"  {k + 1}/{len(todo)} files, {missing} missing, {time.time() - t:.0f}s")
    return missing


def _safe_fetch(c, f, res):
    try:
        return fetch_file(c, f, res)
    except Exception as e:      # noqa: BLE001 - logged and counted as missing; a rerun retries it
        print(f"  fail {c:%Y%m%d%H} f{f:03d}: {type(e).__name__} {e}", flush=True)
        return None


# %% decode
def bilinear_weights(lat, lon, la0, lo0, dla, dlo, ni, nj):
    """Flat grid indices and weights of the four points around (lat, lon) on a regular lat-lon grid."""
    y = (lat - la0) / dla
    x = ((lon - lo0) % 360.0) / dlo
    j0 = np.clip(np.floor(y).astype(int), 0, nj - 2)
    i0 = np.floor(x).astype(int) % ni
    fy, fx = y - j0, x - np.floor(x)
    i1 = (i0 + 1) % ni
    idx = np.stack([j0 * ni + i0, j0 * ni + i1, (j0 + 1) * ni + i0, (j0 + 1) * ni + i1], 1)
    w = np.stack([(1 - fy) * (1 - fx), (1 - fy) * fx, fy * (1 - fx), fy * fx], 1)
    return idx, w


def decode(path, lat, lon):
    """[(var, start_step, end_step, values at the points)] for every message in a saved file."""
    import eccodes as ec    # archive tool only; not in requirements-lock.txt
    out = []
    with open(path, "rb") as f:
        while True:
            h = ec.codes_grib_new_from_file(f)
            if h is None:
                break
            try:
                g = {k: ec.codes_get(h, k) for k in ("shortName", "startStep", "endStep", "Ni", "Nj",
                                                      "latitudeOfFirstGridPointInDegrees", "longitudeOfFirstGridPointInDegrees",
                                                      "jDirectionIncrementInDegrees", "iDirectionIncrementInDegrees",
                                                      "jScansPositively")}
                v = ec.codes_get_values(h)
            finally:
                ec.codes_release(h)
            dla = g["jDirectionIncrementInDegrees"] * (1 if g["jScansPositively"] else -1)
            idx, w = bilinear_weights(lat, lon, g["latitudeOfFirstGridPointInDegrees"], g["longitudeOfFirstGridPointInDegrees"],
                                      dla, g["iDirectionIncrementInDegrees"], g["Ni"], g["Nj"])
            var = {"tp": "APCP", "tcc": "TCDC", "cape": "CAPE"}.get(g["shortName"], g["shortName"])
            out.append((var, int(g["startStep"]), int(g["endStep"]), np.sum(v[idx] * w, 1)))
    return out


def run_points(cycle, fhs, lat, lon, res=RES):
    """Long table of the decoded fields at the points: var, start, end, point index, value."""
    rows = []
    for fh in fhs:
        p = raw_path(cycle, fh, res)
        if not p.with_suffix(".json").exists():
            continue
        for var, s, e, vals in decode(p, lat, lon):
            for k, v in enumerate(vals):
                rows.append((var, s, e, k, float(v)))
    return pd.DataFrame(rows, columns=["var", "s", "e", "pt", "value"])


# %% series
def deaccumulate(apcp):
    """3-hour rain from GFS buckets. apcp: frame with s, e, value for one point. Returns (t0_h, t1_h, mm).

    A bucket ending at e started at s = e - 3 (first half of a 6-hour period) or s = e - 6 (whole period). The
    second half of a period is the 6-hour bucket minus the 3-hour bucket of the same period."""
    b = {(int(s), int(e)): v for s, e, v in zip(apcp["s"], apcp["e"], apcp["value"])}
    t0, t1, mm = [], [], []
    for (s, e), v in sorted(b.items(), key=lambda kv: kv[0][1]):
        if e - s == 3:
            amt = v
        elif e - s == 6 and (s, e - 3) in b:
            amt = v - b[(s, e - 3)]
        else:
            continue
        t0.append(e - 3)
        t1.append(e)
        mm.append(max(amt, 0.0))     # packing rounds to 1/16 mm, so a difference can dip just below zero
    return np.array(t0, float), np.array(t1, float), np.array(mm, float)


def series(pts, cycle):
    """Rain, cloud and CAPE series for one point in epoch seconds."""
    c = cycle.timestamp()
    t0, t1, mm = deaccumulate(pts[pts["var"] == "APCP"])
    rain = (c + t0 * H, c + t1 * H, mm)
    cl = pts[(pts["var"] == "TCDC") & (pts["e"] - pts["s"] == 6)].drop_duplicates(["s", "e"]).sort_values("e")
    cloud = (c + cl["s"].to_numpy(float) * H, c + cl["e"].to_numpy(float) * H, cl["value"].to_numpy(float) / 100.0)
    ca = pts[pts["var"] == "CAPE"].drop_duplicates(["e"]).sort_values("e")
    cape = (c + ca["e"].to_numpy(float) * H, ca["value"].to_numpy(float))
    return rain, cloud, cape


# %% build
def build(plan=None, res=RES, log=print):
    """Per-day forecast rows for every planned Test and run tag."""
    plan = match_plan() if plan is None else plan
    g = grounds().set_index("venue")
    out = []
    for (cycle, ), grp in plan.groupby(["cycle"]):
        venues = sorted(grp["venue"].unique())
        fhs = sorted({f for x in grp["fh"] for f in x})
        pts = run_points(cycle, fhs, g.loc[venues, "lat"].to_numpy(float), g.loc[venues, "lon"].to_numpy(float), res)
        if pts.empty:
            continue
        for r in grp.itertuples():
            rain, cloud, cape = series(pts[pts["pt"] == venues.index(r.venue)], cycle)
            d = red.day_rows(r.venue, r.tz, r.dates, rain=rain, cloud=cloud, cape=cape,
                             issued_utc=r.issued.timestamp(), source="gfs")
            d.insert(0, "match_id", r.match_id)
            d.insert(1, "run", r.run)
            d.insert(2, "day", np.arange(1, len(d) + 1))
            d["cycle_utc"] = cycle.strftime("%Y-%m-%dT%HZ")
            d["res"] = res
            out.append(d)
    df = pd.concat(out, ignore_index=True) if out else red.empty()
    log(f"{len(df)} rows, {df['match_id'].nunique() if len(df) else 0} matches")
    return df


def save(df):
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(OUT, index=False)
    t = df.copy()
    for c in ("rain_24h_mm", "rain_play_mm", "cloud_play", "lead_days"):
        t[c] = t[c].round(3)
    t["cape_max_play"] = t["cape_max_play"].round(0)
    t.drop(columns=["pop_play"]).to_csv(TRACKED, index=False, compression="gzip")
    return OUT, TRACKED


def load_tracked():
    """The tracked copy as a frame in the shared schema (plus match_id, run, day, cycle_utc, res, cape_max_play)."""
    d = pd.read_csv(TRACKED, dtype={"match_id": str})
    d["pop_play"] = np.nan
    return d.astype({c: t for c, t in red.COLS.items() if c in d})


# %% upcoming
def latest_cycle(max_fh, now=None, res=RES):
    """Latest cycle whose file at max_fh is on AWS (so the run is public now)."""
    now = now or datetime.now(timezone.utc)
    c = now.replace(hour=now.hour - now.hour % 6, minute=0, second=0, microsecond=0)
    for _ in range(12):
        if http(f"{BUCKET}/{key(c, max_fh, res)}.idx", rng="0-100") is not None:
            return c
        c -= timedelta(hours=6)
    return None


def upcoming(days_ahead=16, res=RES, log=print):
    """Rows from the latest public run for every upcoming Test in schedule.json within the forecast horizon."""
    sch = json.loads((ROOT / "docs" / "models" / "test" / "data" / "schedule.json").read_text())
    g = grounds().set_index("venue")
    now = datetime.now(timezone.utc)
    fx = [f for f in sch["fixtures"] if f.get("venue") in g.index and f.get("status") == "pre"
          and date.fromisoformat(f["date"]) <= (now + timedelta(days=days_ahead)).date()]
    if not fx:
        return red.empty()
    c = latest_cycle(384, now, res)
    if c is None:
        log("no current run found")
        return red.empty()
    rows = []
    for f in fx:
        tz = g.at[f["venue"], "tz"]
        dates = [str(date.fromisoformat(f["date"]) + timedelta(days=k)) for k in range(DAYS)]
        fhs = [x for x in fh_needed(c, tz, dates) if x <= 384]
        rows.append({"match_id": f["id"], "venue": f["venue"], "country": f["country"], "tz": tz, "dates": dates,
                     "start_utc": f.get("start_utc"), "run": "latest", "cycle": c,
                     "issued": min(c + timedelta(hours=PUBLIC_DELAY_H), now), "fh": fhs})
    plan = pd.DataFrame(rows)
    fetch_runs(plan, res, log=log)
    d = build(plan, res, log=log)
    names = {f["id"]: f"{f['A']} v {f['B']}" for f in fx}
    d.insert(1, "fixture", d["match_id"].map(names))
    return d


# %% other resolutions
def fetch_rain_only(plan, res, log=print):
    """Rain buckets only, for the resolution sample (gfs_skill.resolution)."""
    jobs = sorted({(c, f) for c, fhs in zip(plan["cycle"], plan["fh"]) for f in fhs})
    log(f"{len(jobs)} {res} files")
    with ThreadPoolExecutor(THREADS) as ex:
        return sum(p is None for p in ex.map(lambda cf: _fetch_apcp(cf[0], cf[1], res), jobs))


def _fetch_apcp(c, f, res):
    try:
        return fetch_file(c, f, res, want=["APCP"])
    except Exception as e:      # noqa: BLE001
        print(f"  fail {c:%Y%m%d%H} f{f:03d} {res}: {e}", flush=True)
        return None


def size_of(res=RES):
    tot = n = 0
    for p in (GFS_RAW / res).rglob("*.grb2"):
        tot += p.stat().st_size
        n += 1
    return n, tot


# %% main
def main(argv):
    cmd = argv[0] if argv else "plan"
    if cmd == "plan":
        p = match_plan()
        files = {(c, f) for c, fhs in zip(p["cycle"], p["fh"]) for f in fhs}
        n6 = sum(f % 6 == 0 for _, f in files)
        est = len(files) * 32e3 + n6 * 118e3 + len(files) * 16e3
        print(f"{p['match_id'].nunique()} Tests, {p['cycle'].nunique()} runs, {len(files)} files "
              f"({n6} with cloud and CAPE); estimated {est / 1e9:.2f} GB")
    elif cmd == "fetch":
        lim = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else None
        print(f"missing after fetch: {fetch_runs(match_plan(), limit=lim)}")
        if not lim:
            for _ in range(3):      # step back from runs AWS does not have in full, then fetch their replacements
                print("incomplete runs:", find_gaps(match_plan()))
                if not fetch_runs(match_plan()):
                    break
        print("raw files and bytes:", size_of())
    elif cmd == "build":
        d = build()
        print(save(d))
    elif cmd == "upcoming":
        d = upcoming()
        UPCOMING.parent.mkdir(parents=True, exist_ok=True)
        d.to_csv(UPCOMING, index=False)
        with pd.option_context("display.width", 250, "display.max_columns", 30):
            print(d[["fixture", "venue", "date_local", "issued_utc", "lead_days", "rain_24h_mm", "rain_play_mm",
                     "wet_hours_play", "cloud_play", "cape_max_play"]].round(2).to_string(index=False))
        print(UPCOMING)

if __name__ == "__main__":
    main(sys.argv[1:])
