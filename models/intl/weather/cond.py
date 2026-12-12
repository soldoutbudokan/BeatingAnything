"""Overs available in a Test given the rain, as conditional Kaplan-Meier curves.

timelost.py takes a fixed number of overs off for every wet playing hour. That point prediction fails whenever the
station and the ground disagree, rain falls in a break, or the time is made up. Here nothing is fixed:

    S(k | W5) = P(overs available > k | W5 wet playing hours over the five scheduled days)

is a Kaplan-Meier curve of the training Tests (a draw shows the overs available, a result a lower bound) weighted
by a Gaussian kernel in log(1 + W5). The noise between measured rain and time lost ends up in the spread of the
curve. The curves are pooled over countries. Two country adjustments were tried in the walk-forward and neither
helped, so both are off: extra kernel weight on same-country Tests, and a power theta on the pooled curves fitted
to the country's own Tests (fit_theta, kept as an option; see the report).

W5 for a match is drawn day by day, whatever the source of the rows (shared schema):

* observed: the day's measured wet playing hours (a look-ahead: not known before a match);
* forecast: wet hours drawn from what was measured on past Test days with a similar forecast, by lead time and
  forecast rain in playing hours (fc_table: built from the archived GFS runs and the station record). Past
  FC_MAX_LEAD days ahead the forecast is not used;
* climatology: the ground's half-month climatology as a two-state Markov chain (timelost._clim_draw).

The predictive curve is the average of the conditional curves over the draws. quantiles() turns it into the
equally likely overs values the simulator takes as opts.availQ.

    python -m models.intl.weather.cond tune      # bandwidth and country weight, on Tests before 2015 only
    python -m models.intl.weather.cond static    # the live tables: static/weather/{overs_given_rain.json, forecast_wet.csv}
"""
# %% imports
import json
import sys

import numpy as np
import pandas as pd

from models.intl.weather import climatology as cl
from models.intl.weather import timelost as tl
from models.intl.weather.schema import STATIC

NOM = tl.NOM
GW = np.array([0, 0.5, 1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 18, 22, 27, 35.0])   # wet-hour grid of the stored curves
SINCE = "2001-01-01"
MIN_OBS = 4                 # days of a training Test that must have weather
MIN_COUNTRY = 30            # training Tests a host country needs for its own curves
N_EFF = 25                  # effective Tests every stored curve must rest on
# Kernel bandwidth in log(1 + W5): the best leave-one-year-out draw log loss on Tests before 2015 (`tune`; 0.2 and
# 0.3 tie, wider is worse).
H = 0.3
H_GRID = [0.2, 0.3, 0.5, 0.8, 1.2, 50.0]
SINCE_C = "2010-01-01"      # the optional country theta is fitted to Tests from here (the published curve's window)
THETAS = np.exp(np.linspace(-1.5, 1.5, 61))
TAU = 0.5                   # prior SD of log theta
N_DRAW = 2000
FC_BINS = [0.05, 0.5, 2.0, 5.0]       # forecast rain in playing hours (mm): five bins
LEAD_EDGES = [3.5, 6.0, 8.0]          # lead buckets in days: under 3.5, 3.5-6, 6-8
FC_MAX_LEAD = LEAD_EDGES[-1]
FC_QS = (np.arange(20) + 0.5) / 20
FC_MIN = 25                           # pairs a cell needs; a thinner cell borrows the lead bucket before it
CURVES = STATIC / "overs_given_rain.json"
FCW = STATIC / "forecast_wet.csv"


# %% conditional curves
def g(w):
    return np.log1p(np.asarray(w, float))


def grid_curves(x, T, ev, wt, h):
    """S[j, k] = P(A > k | W5 = GW[j]) for k = 0..NOM: Kaplan-Meier weighted by wt x kernel in x = log(1 + W5).
    Where Tests are sparse (very wet matches) the bandwidth widens until the weights are worth N_EFF Tests."""
    out = np.empty((len(GW), NOM + 1))
    for j, w in enumerate(GW):
        hj = h
        for _ in range(12):
            k = wt * np.exp(-0.5 * ((x - g(w)) / hj) ** 2)
            if k.sum() ** 2 / max((k ** 2).sum(), 1e-12) >= N_EFF:
                break
            hj *= 1.25
        S = tl.km0(T, ev, k, top=NOM)
        S[NOM] = 0.0
        out[j] = S
    return out


def fit_curves(train, h=H):
    """Pooled curves from training Tests (columns T, draw, W5)."""
    return grid_curves(g(train["W5"].to_numpy()), train["T"].to_numpy(), train["draw"].to_numpy(), np.ones(len(train)), h)


def fit_theta(C, train, since=SINCE_C):
    """{country: theta}: the power on the pooled curves that best fits the country's own Tests since `since`
    (censored log-likelihood of the overs available at their observed W5, prior log theta ~ N(0, TAU))."""
    t = train[train["date"] >= since]
    out = {}
    for c, x in t.groupby(t["country"].astype(str)):
        if len(x) < MIN_COUNTRY:
            continue
        S = np.array([mix_weights(np.atleast_1d(w)) @ C for w in x["W5"]])
        ll = [tl.loglik(S ** th, x["T"], x["draw"]).sum() - np.log(th) ** 2 / (2 * TAU ** 2) for th in THETAS]
        out[c] = float(THETAS[int(np.argmax(ll))])
    return out


def mix_weights(W):
    """Weights on the grid curves for draws W of W5 (linear in log(1 + W5) between grid points)."""
    gx = g(GW)
    x = np.clip(g(W), gx[0], gx[-1])
    i = np.clip(np.searchsorted(gx, x, side="right") - 1, 0, len(GW) - 2)
    f = (x - gx[i]) / (gx[i + 1] - gx[i])
    wt = np.zeros(len(GW))
    np.add.at(wt, i, 1 - f)
    np.add.at(wt, i + 1, f)
    return wt / wt.sum()


# %% forecast days: measured wet hours given the forecast
def fc_pairs(fc, td):
    """Archived forecast days joined to the measured wet playing hours of the same Test day.
    fc: gfs.load_tracked() (runs d1 and d3); td: observed test days. Returns date_local, lead, rain, w."""
    a = fc[["match_id", "date_local", "lead_days", "rain_play_mm"]].assign(match_id=lambda d: d["match_id"].astype(str))
    b = td[["match_id", "date_local", "wet_hours_play"]].assign(match_id=lambda d: d["match_id"].astype(str))
    x = a.merge(b, on=["match_id", "date_local"])
    x = x[x["wet_hours_play"].notna() & x["rain_play_mm"].notna() & x["lead_days"].notna()]
    return pd.DataFrame({"date_local": x["date_local"].astype(str).to_numpy(), "lead": x["lead_days"].to_numpy(float),
                         "rain": x["rain_play_mm"].to_numpy(float), "w": x["wet_hours_play"].to_numpy(float)})


def fc_cell(lead, rain):
    """(lead bucket, rain bin) of a forecast day, or None when it is too far ahead or has no rain value."""
    if lead is None or rain is None or not np.isfinite(lead) or not np.isfinite(rain) or lead > FC_MAX_LEAD:
        return None
    return int(np.searchsorted(LEAD_EDGES, lead, side="right")), int(np.digitize(rain, FC_BINS))


def fc_table(pairs):
    """{(lead bucket, rain bin): [min, 20 quantiles, max] of measured wet hours}. A cell with under FC_MIN pairs
    takes the same rain bin from the lead bucket before it (or after, for the first)."""
    lb = np.searchsorted(LEAD_EDGES, pairs["lead"].to_numpy(), side="right")
    rb = np.digitize(pairs["rain"].to_numpy(), FC_BINS)
    w = pairs["w"].to_numpy()
    n_l, n_r = len(LEAD_EDGES), len(FC_BINS) + 1
    raw = {(a, b): np.sort(w[(lb == a) & (rb == b)]) for a in range(n_l) for b in range(n_r)}
    out = {}
    for (a, b), v in raw.items():
        for a2 in [a] + list(range(a - 1, -1, -1)) + list(range(a + 1, n_l)):
            if len(raw[(a2, b)]) >= FC_MIN:
                v = raw[(a2, b)]
                break
        if len(v):
            out[(a, b)] = np.r_[v[0], np.quantile(v, FC_QS), v[-1]]
    return out


def fc_frame(tab, pairs=None):
    rows = []
    for (a, b), v in sorted(tab.items()):
        rows.append({"lead_bucket": a, "rain_bin": b, **{f"q{i:02d}": round(float(x), 3) for i, x in enumerate(v)}})
    return pd.DataFrame(rows)


def fc_from_frame(df):
    qc = [c for c in df.columns if c.startswith("q")]
    return {(int(r["lead_bucket"]), int(r["rain_bin"])): r[qc].to_numpy(float) for _, r in df.iterrows()}


_FC_U = np.r_[0.0, FC_QS, 1.0]


# %% draws of W5
def draw_w5(days, clim_list, fct=None, n=N_DRAW, seed=1):
    """Draws of W5 from per-day rows (dicts: kind, and w for observed days, lead_days and rain_play_mm for forecast
    days) and their climatology rows (dict or None). Returns (draws, kinds used per day)."""
    rng = np.random.default_rng(seed)
    W = np.zeros(n)
    prev, used = None, []
    for d, c in zip(days, clim_list):
        kind, x = d.get("kind") or "climatology", None
        if kind == "observed" and np.isfinite(_f(d.get("w"))):
            x, u = np.full(n, _f(d["w"])), "observed"
        elif kind == "forecast" and fct:
            cell = fc_cell(_f(d.get("lead_days")), _f(d.get("rain_play_mm")))
            if cell is not None and cell in fct:
                x, u = np.interp(rng.random(n), _FC_U, fct[cell]), "forecast"
        if x is None:
            x, u = (tl._clim_draw(c, prev, rng, n), "climatology") if c is not None else (np.zeros(n), "none")
        W += x
        prev = x >= cl.WET_DAY
        used.append(u)
    return W, used


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return np.nan


# %% model object
class Model:
    """The conditional curves, each country's theta, the forecast table and the climatology a prediction needs."""

    def __init__(self, pooled, theta=None, clim=None, fct=None, h=H, n_train=0):
        self.C, self.theta, self.clim, self.fct, self.h, self.n_train = pooled, theta or {}, clim, fct, h, n_train

    def given(self, W, country):
        """Curve on 0..NOM for draws (or one value) of W5."""
        return (mix_weights(np.atleast_1d(W)) @ self.C) ** self.theta.get(str(country), 1.0)

    def curve(self, days, country, venue, seed=1, n=N_DRAW):
        dates = [d["date_local"] for d in days]
        cr = tl.clim_rows(self.clim, venue, dates, country) if self.clim is not None else [None] * len(days)
        W, used = draw_w5(days, cr, self.fct, n=n, seed=seed)
        return self.given(W, country), W, used


def quantiles(days, country, venue=None, model=None, n_q=40, seed=1):
    """Equally likely overs-available values for a match from its per-day rows (DataFrame or list of dicts in the
    shared schema; observed rows may carry 'w', else the measured wet hours are used). Returns (values, info)."""
    model = model or load_model()
    rows = days.to_dict("records") if isinstance(days, pd.DataFrame) else [dict(r) for r in days]
    venue = venue or (rows[0].get("venue") if rows else None)
    for r in rows:
        if (r.get("kind") == "observed") and not np.isfinite(_f(r.get("w"))):
            r["w"] = _f(r.get("wet_hours_play"))
    S, W, used = model.curve(rows, country, venue, seed)
    q = tl.to_quantiles(S, n_q)
    return q, {"median_overs": float(np.median(q)), "mean_overs": float(np.mean(q)), "mean_wet_hours": float(W.mean()),
               "p_dry": float((W < cl.WET_DAY).mean()), "p_wet10": float((W >= 10).mean()), "used": used}


# %% fitting
def training(mm, cut=None, since=SINCE):
    t = mm[(mm["date"] >= since) & (mm["n_obs"] >= MIN_OBS)]
    return t if cut is None else t[t["date"] < cut]


def fit(mm, clim, fct=None, cut=None, h=H, theta=False):
    tr = training(mm, cut)
    C = fit_curves(tr, h)
    return Model(C, fit_theta(C, tr) if theta else {}, clim, fct, h, len(tr))


def tune(mm, before="2015-01-01", first=2005):
    """Leave-one-year-out scores of each bandwidth with observed W5, on Tests before `before` only (so nothing
    scored later chooses it): the log loss of the time-only draw chance (the criterion: it is what the simulator
    uses the curve for) and the log-likelihood of the overs available (which also rewards a smooth curve, so it
    favours wide kernels)."""
    from models.intl.conditions import overs as ov
    tr = training(mm, pd.Timestamp(before))
    rows = []
    for h in H_GRID:
        ll, dl, n = 0.0, 0.0, 0
        for y in sorted(tr["year"].unique()):
            if y < first:
                continue
            a, b = tr[tr["year"] != y], tr[tr["year"] == y]
            mod = Model(fit_curves(a, h))
            S = np.array([mod.given(r.W5, r.country) for r in b.itertuples(index=False)])
            p, d = tl.draw_prob(S, ov.n_curves(a, b)), b["draw"].to_numpy()
            dl += -np.where(d, np.log(p), np.log(1 - p)).sum()
            ll += tl.loglik(S, b["T"], b["draw"]).sum()
            n += len(b)
        rows.append({"h": h, "n": n, "draw_logloss": dl / n, "overs_ll": ll / n})
    return pd.DataFrame(rows).sort_values("draw_logloss")


# %% static tables for the live build
def save_model(model, step=5):
    k = np.arange(0, NOM + 1, step)
    out = {"what": "Overs available in a Test given W5, the wet playing hours over the five days (models/intl/weather/"
                   "cond.py). curves[j][i] = P(overs available > i * step | W5 = wet_hours[j]), pooled over "
                   "countries; a host country in theta uses the curves raised to that power.", "step": step,
           "wet_hours": [float(x) for x in GW], "h": model.h, "n_tests": int(model.n_train), "since": SINCE,
           "theta": {c: round(v, 4) for c, v in sorted(model.theta.items())},
           "curves": [[round(float(x), 4) for x in row[k]] for row in model.C]}
    CURVES.write_text(json.dumps(out, separators=(",", ":")))
    return out


def load_model(path=CURVES, clim=None, fct=None):
    p = json.loads(path.read_text())
    k = np.arange(0, NOM + 1, p["step"])
    C = np.array([np.interp(np.arange(NOM + 1), k, np.array(row, float)) for row in p["curves"]])
    clim = cl.load() if clim is None else clim
    fct = (fc_from_frame(pd.read_csv(FCW)) if FCW.exists() else {}) if fct is None else fct
    return Model(C, p.get("theta"), clim, fct, p["h"], p["n_tests"])


def static():
    """Curves from every Test since 2001 with weather, the forecast table from every archived pair."""
    from models.intl.weather import gfs, walkforward as wf
    m, td, gd = wf.load()
    clim, wfr, mm = wf.fold_inputs(m, td, gd, pd.Timestamp("2100-01-01"))
    tab = fc_table(fc_pairs(gfs.load_tracked(), td))
    fc_frame(tab).to_csv(FCW, index=False)
    mod = fit(mm, clim, tab)
    save_model(mod)
    print("tests", mod.n_train, "theta", mod.theta, "forecast cells", len(tab))
    return mod


# %% main
if __name__ == "__main__":
    from models.intl.weather import walkforward as wf
    if sys.argv[1:] == ["static"]:
        static()
    elif sys.argv[1:] == ["tune"]:
        m, td, gd = wf.load()
        _, _, mm = wf.fold_inputs(m, td, gd, pd.Timestamp("2015-01-01"))
        print(tune(mm).round(4).to_string(index=False))
