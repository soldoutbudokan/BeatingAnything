"""Weather for an upcoming Test in the schedule build: per-day rows (forecast where the live module has them,
climatology otherwise) turned into the overs-available values the simulator takes (opts.availQ) by the
conditional curves of cond.py.

Reads only tracked files (static/weather/overs_given_rain.json, forecast_wet.csv, climatology.csv, grounds_tz.csv)
and needs only numpy and pandas. Any failure of the forecast falls back to climatology; any failure here returns
None and the fixture keeps the host country's curve.
"""
# %% imports
from datetime import date, timedelta

import numpy as np

from models.intl.weather import cond
from models.intl.weather import timelost as tl

FORECAST_DAYS = 9           # ask for a forecast when the first day is this close (cond.FC_MAX_LEAD is 8 days ahead)
_MODEL = {}


def _model():
    if "m" not in _MODEL:
        _MODEL["m"] = cond.load_model()
    return _MODEL["m"]


def forecast(venue, first_day, days_ahead):
    """Forecast rows from models.intl.weather.live, or [] (module missing, too far ahead, request failed)."""
    if venue is None or days_ahead is None or days_ahead > FORECAST_DAYS:
        return [], "climatology"
    try:
        from models.intl.weather import live
        f = live.forecast_days(venue, first_day, days=5)
        rows = [] if f is None or len(f) == 0 else f.to_dict("records")
        return rows, ("forecast+climatology" if rows else "climatology (no forecast)")
    except Exception as e:  # noqa: BLE001 (the schedule build must never break on the forecast)
        return [], f"climatology (forecast failed: {type(e).__name__})"


def _num(x):
    try:
        x = float(x)
        return x if np.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def for_fixture(venue, country, first_day, days_ahead=None, seed=1):
    """(availQ, record) for a Test from its first local day, or (None, record with the error)."""
    try:
        d0 = date.fromisoformat(str(first_day)[:10])
        dates = [str(d0 + timedelta(days=k)) for k in range(5)]
        fc, source = forecast(venue, dates[0], days_ahead)
        by = {str(r.get("date_local"))[:10]: r for r in fc}
        days = [dict(by[d], kind="forecast") if d in by else {"kind": "climatology", "date_local": d} for d in dates]
        m = _model()
        q, info = cond.quantiles(days, country, venue, model=m, seed=seed)
        cr = tl.clim_rows(m.clim, venue, dates, country)
        n_fc = sum(u == "forecast" for u in info["used"])
        if fc and not n_fc:
            source = "climatology (forecast too far ahead)"
        elif n_fc and n_fc < len(dates):
            source = f"forecast for {n_fc} of {len(dates)} days, climatology for the rest"
        elif n_fc:
            source = "forecast"
        rec = {"source": source, "median_overs": info["median_overs"], "mean_overs": round(info["mean_overs"], 1),
               "mean_wet_hours": round(info["mean_wet_hours"], 2), "p_dry": round(info["p_dry"], 3),
               "p_very_wet": round(info["p_wet10"], 3), "avail_q": [int(x) for x in q],
               "days": [{"date": d, "used": u, "rain_play_mm": _r1(x.get("rain_play_mm")), "rain_mm": _r1(x.get("rain_24h_mm")),
                         "lead_days": _r1(x.get("lead_days")), "issued_utc": x.get("issued_utc") or None,
                         "clim_wet_day": _r2((c or {}).get("p_wet")), "clim_wet_hours": _r2((c or {}).get("wet_hours"))}
                        for d, u, x, c in zip(dates, info["used"], days, cr)]}
        return q, rec
    except Exception as e:  # noqa: BLE001 (falls back to the country curve; reported in the fixture record)
        return None, {"source": "country curve", "error": f"{type(e).__name__}: {e}"}


def _r1(x):
    x = _num(x)
    return None if x is None else round(x, 1)


def _r2(x):
    x = _num(x)
    return None if x is None else round(x, 2)
