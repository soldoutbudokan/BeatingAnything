"""Rain data for Test grounds from Open-Meteo: ERA5 reanalysis (archive) and the 16-day forecast.

Every response is saved verbatim under data/raw/weather/openmeteo/ with a sidecar holding the URL and fetch time.
A cached response is never fetched again. Requests go one at a time with a pause, and back off on 429 or a reset.

    python -m models.intl.conditions.weather archive      # daily rain 2000-01-01 .. ARCHIVE_END for every point
    python -m models.intl.conditions.weather forecast johannesburg
"""
# %% imports
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
STATIC = ROOT / "models/intl/static/conditions"
RAW = ROOT / "data/raw/weather/openmeteo"
ARCHIVE_START, ARCHIVE_END = "2000-01-01", "2026-12-08"
DAILY = ["precipitation_sum", "precipitation_hours"]
PAUSE = 3.0


# %% points
def points():
    """One weather point per city: the mean position of its grounds (all within one ERA5 cell or close)."""
    g = pd.read_csv(STATIC / "grounds.csv")
    return g.groupby("wx_point").agg(lat=("lat", "mean"), lon=("lon", "mean"), country=("country", "first")).round(4)


# %% fetch
def _get(url, out, tries=6):
    meta = out.with_suffix(".meta.json")
    if out.exists() and meta.exists():
        return json.loads(out.read_text())
    wait = 30.0
    for k in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                body = r.read()
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(body)
            meta.write_text(json.dumps({"url": url, "fetched_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                        "bytes": len(body)}, indent=1))
            time.sleep(PAUSE)
            return json.loads(body)
        except urllib.error.HTTPError as e:
            body = e.read()[:300]
            print(f"  HTTP {e.code} {body!r}; wait {wait:.0f}s", flush=True)
            if e.code == 429 and b"Daily" in body:
                raise RuntimeError("daily limit") from e
            if e.code not in (429, 500, 502, 503, 504):
                raise
        except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
            print(f"  {type(e).__name__} {e}; wait {wait:.0f}s", flush=True)
        time.sleep(wait)
        wait = min(wait * 2, 600)
    raise RuntimeError(f"gave up on {url}")


def archive_url(lat, lon, start=ARCHIVE_START, end=ARCHIVE_END):
    q = {"latitude": lat, "longitude": lon, "start_date": start, "end_date": end, "daily": ",".join(DAILY),
         "timezone": "auto"}
    return "https://archive-api.open-meteo.com/v1/archive?" + urllib.parse.urlencode(q)


def forecast_url(lat, lon):
    q = {"latitude": lat, "longitude": lon, "daily": ",".join(DAILY + ["precipitation_probability_max"]),
         "timezone": "auto", "forecast_days": 16}
    return "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(q)


def fetch_archive(only=None):
    p = points()
    for name, r in p.iterrows():
        if only and name not in only:
            continue
        out = RAW / "archive" / f"{name}.json"
        if out.exists():
            continue
        print("archive", name, flush=True)
        _get(archive_url(r.lat, r.lon), out)


def fetch_forecast(name):
    r = points().loc[name]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M")
    return _get(forecast_url(r.lat, r.lon), RAW / "forecast" / f"{name}_{stamp}.json")


# %% load
def load_archive():
    """Daily rain for every cached point: columns point, date, rain_mm, rain_h."""
    rows = []
    for f in sorted((RAW / "archive").glob("*.json")):
        if f.name.endswith(".meta.json"):
            continue
        d = json.loads(f.read_text())["daily"]
        rows.append(pd.DataFrame({"point": f.stem, "date": pd.to_datetime(d["time"]),
                                  "rain_mm": np.asarray(d["precipitation_sum"], float),
                                  "rain_h": np.asarray(d["precipitation_hours"], float)}))
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=["point", "date", "rain_mm", "rain_h"])


if __name__ == "__main__":
    if sys.argv[1] == "archive":
        fetch_archive(sys.argv[2:] or None)
    elif sys.argv[1] == "forecast":
        print(json.dumps(fetch_forecast(sys.argv[2]))[:2000])
