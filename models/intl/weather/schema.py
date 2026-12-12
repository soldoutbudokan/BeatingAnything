"""Shared shapes for the weather work: the ground table with time zones and the per-day weather table.

Every source (observed history, archived forecasts, live forecasts) is reduced to one row per ground and local
calendar day with the same columns, so the time-lost model is fitted on one and applied to another.

    python -m models.intl.weather.schema      # rebuild static/weather/grounds_tz.csv from the conditions grounds table
"""
# %% imports
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from models.intl.config import ROOT

STATIC = ROOT / "models" / "intl" / "static" / "weather"
GROUNDS = STATIC / "grounds_tz.csv"
RAW = ROOT / "data" / "raw" / "weather"            # verbatim downloads (gitignored)
# local clock hours of the playing window, start inclusive and end exclusive. Tests are scheduled inside it in
# every country (day-night Tests run later; the data has no day-night flag, so they are treated the same).
PLAY_WINDOW = (9, 19)
WET_HOUR_MM = 0.2                                   # an hour with at least this much rain counts as wet

# one row per ground and local calendar day
DAY_COLS = {
    "venue": "string",          # cricsheet venue key, as in grounds_tz.csv
    "date_local": "string",     # YYYY-MM-DD at the ground
    "kind": "string",           # observed | forecast | climatology
    "source": "string",         # gsod, isd, ghcn, gfs, open-meteo, ...
    "issued_utc": "string",     # forecasts: run time (ISO); empty otherwise
    "lead_days": "float64",     # forecasts: days from issue to the local day; NaN otherwise
    "rain_24h_mm": "float64",   # rain in the local calendar day
    "rain_play_mm": "float64",  # rain inside PLAY_WINDOW; NaN when the source has daily totals only
    "wet_hours_play": "float64",  # hours inside PLAY_WINDOW with at least WET_HOUR_MM; NaN when not known
    "cloud_play": "float64",    # mean total cloud cover inside PLAY_WINDOW, 0-1; NaN when not known
}

TZ_COUNTRY = {"Bangladesh": "Asia/Dhaka", "England": "Europe/London", "India": "Asia/Kolkata", "New Zealand": "Pacific/Auckland",
              "Pakistan": "Asia/Karachi", "South Africa": "Africa/Johannesburg", "Sri Lanka": "Asia/Colombo",
              "United Arab Emirates": "Asia/Dubai", "Zimbabwe": "Africa/Harare", "Ireland": "Europe/Dublin",
              "West Indies": "America/Port_of_Spain", "Australia": "Australia/Sydney"}
TZ_CITY = {"Adelaide": "Australia/Adelaide", "Brisbane": "Australia/Brisbane", "Mackay": "Australia/Brisbane",
           "Cairns": "Australia/Brisbane", "Townsville": "Australia/Brisbane", "Darwin": "Australia/Darwin",
           "Hobart": "Australia/Hobart", "Melbourne": "Australia/Melbourne", "Perth": "Australia/Perth",
           "Belfast": "Europe/London", "Kingston": "America/Jamaica", "Bridgetown": "America/Barbados",
           "Georgetown": "America/Guyana", "Providence": "America/Guyana", "Gros Islet": "America/St_Lucia",
           "Basseterre": "America/St_Kitts", "Kingstown": "America/St_Vincent", "St George's": "America/Grenada",
           "Roseau": "America/Dominica", "North Sound": "America/Antigua", "St John's": "America/Antigua"}


# %% grounds
def build_grounds():
    """grounds_tz.csv: the conditions stream's ground table plus an IANA time zone per ground."""
    g = pd.read_csv(ROOT / "models" / "intl" / "static" / "conditions" / "grounds.csv")
    g["tz"] = [TZ_CITY.get(str(c), TZ_COUNTRY[k]) for c, k in zip(g["city"], g["country"])]
    for z in g["tz"].unique():
        ZoneInfo(z)
    STATIC.mkdir(parents=True, exist_ok=True)
    g[["venue", "country", "city", "lat", "lon", "tz"]].to_csv(GROUNDS, index=False)
    return g


def grounds():
    return pd.read_csv(GROUNDS)


# %% time
def play_window_utc(date_local, tz):
    """(start, end) of the playing window on a local date, as UTC datetimes."""
    d = datetime.strptime(str(date_local)[:10], "%Y-%m-%d").date()
    z = ZoneInfo(tz)
    a = datetime.combine(d, time(PLAY_WINDOW[0]), tzinfo=z)
    b = datetime.combine(d, time(PLAY_WINDOW[1]), tzinfo=z)
    return a.astimezone(ZoneInfo("UTC")), b.astimezone(ZoneInfo("UTC"))


def local_day_utc(date_local, tz):
    """(start, end) of the local calendar day as UTC datetimes."""
    d = datetime.strptime(str(date_local)[:10], "%Y-%m-%d").date()
    a = datetime.combine(d, time(0), tzinfo=ZoneInfo(tz))
    return a.astimezone(ZoneInfo("UTC")), (a + timedelta(days=1)).astimezone(ZoneInfo("UTC"))


def empty_days():
    return pd.DataFrame({c: pd.Series(dtype=t) for c, t in DAY_COLS.items()})


if __name__ == "__main__":
    g = build_grounds()
    print(g.groupby("tz").size().to_string())
