"""Live weather forecasts for upcoming Tests, in the shared per-day schema.

    from models.intl.weather.live import forecast_days
    forecast_days("the wanderers stadium", "2026-12-17")      # 5 rows (kind "forecast") or schema.empty_days()

Runs inside the twice-daily schedule build, so it uses only the standard library, numpy and pandas, never raises,
and gives up quickly. Sources, tried in order (SOURCES):
  "gfs-aws"     the current GFS run's one-degree files on NOAA's AWS bucket, decoded in numpy (live_grib.py):
                the same model, grid, fields and reduction as the archive (gfs.py), so a model fitted on the
                archive is applied to exactly the same kind of number.
  "open-meteo"  Open-Meteo's forecast API with models=gfs_seamless, hourly, in UTC. Same model at finer
                resolution and hourly steps. Used when AWS fails.
Both are reduced by gfs_reduce.day_rows, the code that reduces the archive.

    python -m models.intl.weather.live "the wanderers stadium" 2026-12-17 [open-meteo|gfs-aws]
"""
# %% imports
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

from models.intl.weather import gfs_reduce as red
from models.intl.weather.schema import DAY_COLS, empty_days, grounds

SOURCES = ("gfs-aws", "open-meteo")
HORIZON_DAYS = 15            # GFS runs to 384 h (16 days); the last local day is rarely complete
TIMEOUT = 10.0               # seconds per request
BUDGET = 60.0                # seconds for one call, all sources together
UA = "research-client"
OM_URL = "https://api.open-meteo.com/v1/forecast"
OM_HOURLY = ["precipitation", "precipitation_probability", "cloud_cover", "cape"]
OM_MODEL = "gfs_seamless"


# %% helpers
def _ground(venue):
    try:
        g = grounds().set_index("venue")
        if venue not in g.index:
            return None
        r = g.loc[venue]
        return float(r["lat"]), float(r["lon"]), str(r["tz"])
    except Exception:   # noqa: BLE001 - never raise
        return None


def _dates(first_day_local, days):
    d0 = date.fromisoformat(str(first_day_local)[:10])
    return [str(d0 + timedelta(days=k)) for k in range(int(days))]


def _shape(df):
    """Shared columns first, in schema dtypes, plus the extras (cape_max_play, pop_play)."""
    if df is None or df.empty:
        return empty_days()
    out = df[[c for c in red.COLS if c in df]].copy()
    return out.astype({c: t for c, t in red.COLS.items() if c in out})


# %% open-meteo
def om_url(lat, lon, dates):
    """Hourly GFS from Open-Meteo in UTC, covering the local dates with a day either side for the time zone."""
    a = date.fromisoformat(dates[0]) - timedelta(days=1)
    b = date.fromisoformat(dates[-1]) + timedelta(days=1)
    q = {"latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}", "hourly": ",".join(OM_HOURLY), "models": OM_MODEL,
         "timezone": "GMT", "timeformat": "unixtime", "start_date": str(a), "end_date": str(b)}
    return OM_URL + "?" + urllib.parse.urlencode(q)


def _om_series(h, name):
    """An hourly array from the response, accepting the plain key or the model-suffixed one."""
    for k in (name, f"{name}_{OM_MODEL}"):
        if k in h and isinstance(h[k], list):
            return np.array([np.nan if x is None else float(x) for x in h[k]], float)
    return None


def parse_open_meteo(js, venue, tz, dates, issued_utc):
    """Rows from an Open-Meteo forecast response (dict). Hourly precipitation and probability are sums or
    values for the preceding hour; cloud cover and CAPE are instants, spread over the hour around them."""
    if not isinstance(js, dict) or js.get("error"):
        return empty_days()
    h = js.get("hourly") or {}
    t = h.get("time")
    if not isinstance(t, list) or not t:
        return empty_days()
    if isinstance(t[0], str):     # ISO strings if timeformat was ignored; the request asks for GMT
        t = np.array([datetime.fromisoformat(x).replace(tzinfo=timezone.utc).timestamp() for x in t], float)
    else:
        t = np.array(t, float)
    off = float(js.get("utc_offset_seconds") or 0)
    t = t - off if (js.get("hourly_units") or {}).get("time") != "unixtime" else t
    n = len(t)
    pr, pp, cc, ca = (_om_series(h, k) for k in OM_HOURLY)
    pr, pp, cc, ca = (x if x is not None and len(x) == n else None for x in (pr, pp, cc, ca))
    rain = (t - 3600, t, pr) if pr is not None and np.isfinite(pr).any() else None
    pop = (t - 3600, t, pp / 100.0) if pp is not None and np.isfinite(pp).any() else None
    cloud = (t - 1800, t + 1800, cc / 100.0) if cc is not None and np.isfinite(cc).any() else None
    cape = (t, ca) if ca is not None and np.isfinite(ca).any() else None
    if rain is None and cloud is None:
        return empty_days()
    d = red.day_rows(venue, tz, dates, rain=rain, cloud=cloud, cape=cape, pop=pop, issued_utc=issued_utc,
                     source="open-meteo-gfs")
    return d[d[["rain_24h_mm", "cloud_play"]].notna().any(axis=1)]


def from_open_meteo(venue, lat, lon, tz, dates, timeout=TIMEOUT):
    req = urllib.request.Request(om_url(lat, lon, dates), headers={"User-Agent": UA})
    now = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        js = json.loads(r.read().decode("utf-8"))
    return parse_open_meteo(js, venue, tz, dates, now)


# %% gfs on aws
def from_gfs_aws(venue, lat, lon, tz, dates, deadline):
    from models.intl.weather import live_grib
    return live_grib.forecast(venue, lat, lon, tz, dates, deadline=deadline)


# %% entry point
def forecast_days(venue, first_day_local, days=5, sources=SOURCES, now=None):
    """Forecast rows (kind "forecast") for a ground and a fixture's local dates, or schema.empty_days().

    Never raises. Returns the first source that gives rows; days beyond the horizon are left out."""
    try:
        g = _ground(venue)
        if g is None:
            return empty_days()
        lat, lon, tz = g
        dates = _dates(first_day_local, days)
        today = (now or datetime.now(timezone.utc)).date()
        dates = [d for d in dates if date.fromisoformat(d) <= today + timedelta(days=HORIZON_DAYS)
                 and date.fromisoformat(d) >= today]
        if not dates:
            return empty_days()
        deadline = time.time() + BUDGET
        for s in sources:
            if time.time() > deadline:
                break
            try:
                if s == "open-meteo":
                    d = from_open_meteo(venue, lat, lon, tz, dates, timeout=min(TIMEOUT, max(deadline - time.time(), 1)))
                elif s == "gfs-aws":
                    d = from_gfs_aws(venue, lat, lon, tz, dates, deadline)
                else:
                    continue
            except Exception:   # noqa: BLE001 - any failure falls through to the next source
                continue
            if d is not None and len(d):
                return _shape(d)
        return empty_days()
    except Exception:           # noqa: BLE001
        return empty_days()


if __name__ == "__main__":
    a = sys.argv[1:]
    src = (a[2],) if len(a) > 2 else SOURCES
    t = time.time()
    d = forecast_days(a[0], a[1], sources=src)
    with pd.option_context("display.width", 250, "display.max_columns", 30):
        print(d.round(2).to_string(index=False))
    print(f"{time.time() - t:.1f}s")
