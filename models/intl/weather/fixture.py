"""Weather for an upcoming Test in the schedule build: per-day rows (forecast where W2's live module has them,
climatology otherwise) turned into the overs-available values the simulator takes (opts.availQ).

Reads only tracked files (static/weather/climatology.csv, wet_from_rain.csv, timelost.json, grounds_tz.csv) and
needs only numpy and pandas. Any failure of the forecast falls back to climatology; any failure here returns None
and the fixture keeps the host country's curve.
"""
# %% imports
from datetime import date, timedelta

import numpy as np

from models.intl.weather import timelost as tl

FORECAST_DAYS = 16          # ask for a forecast only when the first day is this close
_MODEL = {}


def _model():
    if "m" not in _MODEL:
        _MODEL["m"] = tl.load_model()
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
        days = []
        for d in dates:
            r = by.get(d)
            days.append(dict(r, kind="forecast", w=np.nan) if r is not None else {"kind": "climatology", "date_local": d, "w": np.nan})
        m = _model()
        q, info = tl.quantiles(days, country, venue, model=m, seed=seed)
        cr = tl.clim_rows(m.clim, venue, dates, country)
        rec = {"source": source, "median_overs": info["median_overs"], "mean_wet_hours": round(info["mean_wet_hours"], 2),
               "p_dry": round(info["p_dry"], 3), "alpha": m.alpha,
               "days": [{"date": d, "kind": x["kind"], "rain_mm": _num(x.get("rain_24h_mm")),
                         "lead_days": _num(x.get("lead_days")), "issued_utc": x.get("issued_utc") or None,
                         "clim_rain_day": _num((c or {}).get("rain_day")), "clim_wet_hours": _num((c or {}).get("wet_hours"))}
                        for d, x, c in zip(dates, days, cr)]}
        for d in rec["days"]:
            d["rain_mm"] = None if d["rain_mm"] is None else round(d["rain_mm"], 1)
        return q, rec
    except Exception as e:  # noqa: BLE001 (falls back to the country curve; reported in the fixture record)
        return None, {"source": "country curve", "error": f"{type(e).__name__}: {e}"}
