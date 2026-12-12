"""Reduce a forecast time series at one ground to the shared per-day table (schema.DAY_COLS).

Archive (GFS files, 3-hour rain buckets, 6-hour cloud means) and live (Open-Meteo, hourly) both arrive here as
intervals in UTC, so the two are reduced by the same code. Only the standard library, numpy and pandas.

Intervals are numpy arrays of epoch seconds [t0, t1) with a value that is either an amount spread evenly over the
interval (rain, mm) or a mean over it (cloud, 0-1). Instants (CAPE) are (t, value).
"""
# %% imports
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from models.intl.weather.schema import DAY_COLS, PLAY_WINDOW, WET_HOUR_MM, local_day_utc, play_window_utc

EXTRA_COLS = {"cape_max_play": "float64",   # largest instantaneous surface CAPE (J/kg) within the window +-3 h
              "pop_play": "float64"}         # largest hourly precipitation probability in the window, 0-1 (live only)
COLS = {**DAY_COLS, **EXTRA_COLS}
H = 3600.0


def empty():
    return pd.DataFrame({c: pd.Series(dtype=t) for c, t in COLS.items()})


def ts(dt):
    return dt.replace(tzinfo=dt.tzinfo or timezone.utc).timestamp()


def iso(t):
    return datetime.fromtimestamp(float(t), timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


# %% interval arithmetic
def overlap(t0, t1, a, b):
    """Seconds of each interval [t0, t1) inside [a, b)."""
    return np.clip(np.minimum(t1, b) - np.maximum(t0, a), 0.0, None)


def amount_in(t0, t1, v, a, b):
    """Amount (rain) inside [a, b) when each interval's amount is spread evenly over it; NaN unless fully covered."""
    ok = np.isfinite(v)
    w = overlap(t0[ok], t1[ok], a, b)
    if w.sum() < (b - a) - 1.0:
        return np.nan
    return float(np.sum(v[ok] * w / (t1[ok] - t0[ok])))


def mean_in(t0, t1, v, a, b):
    """Time-weighted mean of interval means over [a, b); NaN unless at least 90% covered."""
    ok = np.isfinite(v)
    w = overlap(t0[ok], t1[ok], a, b)
    if w.sum() < 0.9 * (b - a):
        return np.nan
    return float(np.sum(v[ok] * w) / w.sum())


# %% days
def day_rows(venue, tz, dates, rain=None, cloud=None, cape=None, pop=None, issued_utc=None, source="gfs"):
    """One row per local date. rain/cloud/pop: (t0, t1, v) arrays; cape: (t, v). issued_utc: epoch seconds."""
    rows = []
    for d in dates:
        d = str(d)[:10]
        a, b = (ts(x) for x in local_day_utc(d, tz))
        pa, pb = (ts(x) for x in play_window_utc(d, tz))
        r = {"venue": venue, "date_local": d, "kind": "forecast", "source": source,
             "issued_utc": iso(issued_utc) if issued_utc is not None else "",
             "lead_days": round((pa - issued_utc) / 86400.0, 3) if issued_utc is not None else np.nan}
        r["rain_24h_mm"] = r["rain_play_mm"] = r["wet_hours_play"] = np.nan
        if rain is not None and len(rain[0]):
            t0, t1, v = (np.asarray(x, float) for x in rain)
            r["rain_24h_mm"] = amount_in(t0, t1, v, a, b)
            r["rain_play_mm"] = amount_in(t0, t1, v, pa, pb)
            hrs = [amount_in(t0, t1, v, pa + k * H, pa + (k + 1) * H) for k in range(int(round((pb - pa) / H)))]
            r["wet_hours_play"] = np.nan if np.any(np.isnan(hrs)) else float(np.sum(np.array(hrs) >= WET_HOUR_MM - 1e-9))
        r["cloud_play"] = mean_in(*(np.asarray(x, float) for x in cloud), pa, pb) if cloud is not None and len(cloud[0]) else np.nan
        r["cape_max_play"] = np.nan
        if cape is not None and len(cape[0]):
            t, v = (np.asarray(x, float) for x in cape)
            m = (t >= pa - 3 * H) & (t <= pb + 3 * H) & np.isfinite(v)
            r["cape_max_play"] = float(v[m].max()) if m.any() else np.nan
        r["pop_play"] = np.nan
        if pop is not None and len(pop[0]):
            t0, t1, v = (np.asarray(x, float) for x in pop)
            m = (overlap(t0, t1, pa, pb) > 0) & np.isfinite(v)
            r["pop_play"] = float(v[m].max()) if m.sum() >= 0.9 * (pb - pa) / H else np.nan
        rows.append(r)
    out = pd.DataFrame(rows, columns=list(COLS)) if rows else empty()
    return out.astype(COLS)
