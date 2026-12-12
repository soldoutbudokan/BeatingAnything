"""Time lost to weather in a Test: overs available from the rain on the match days.

Model. A Test's overs available A = min(NOM, A0 - L), where L = alpha x W5 is the overs lost to rain, W5 the wet
playing hours summed over the five scheduled days, and A0 the overs it would have had in the dry (slow over rates,
bad light and anything the gauges miss). A0 has a Kaplan-Meier curve built like the conditions stream's (a draw
at T shows A0 = T + L; a result at T shows A0 >= T + L), pooled over countries or shrunk by country (k = 40).
alpha is chosen by leave-one-year-out log-likelihood on the training years only.

The same model takes any source of per-day rows in the shared schema (schema.DAY_COLS):

* observed: w (wet playing hours) is known each day (measured, or from the daily total via wet_from_rain);
* climatology: each day's w is drawn from the ground's half-month climatology as a two-state Markov chain (wet
  after wet with p_ww, after dry with p_wd; wet amounts from the ten quantiles), so wet spells persist;
* forecast: see forecast_w(); a forecast day is a mixture of the forecast's w and the climatology.

The predictive curve is the mixture of A0 shifted by each simulated L. quantiles() turns it into the 40 equally
likely overs values the simulator takes as opts.availQ.

Walk-forward tests and the live tables: models/intl/weather/walkforward.py.
"""
# %% imports
import json
import sys

import numpy as np
import pandas as pd

from models.intl.weather import climatology as cl
from models.intl.weather.schema import STATIC

NOM = 450
MAXL = 1500                        # grid of A0 runs to NOM + MAXL
GRID0 = np.arange(NOM + MAXL + 1)
SINCE = "2010-01-01"
K_COUNTRY = 40.0
ALPHAS = [0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 15.0, 18.0, 22.0, 26.0]
N_DRAW = 2000
PARAMS = STATIC / "timelost.json"
# forecast days: weight on the forecast's own w by lead (days ahead), the rest on climatology. Not fitted (no
# forecast archive exists yet); see the report. Forecast daily rain under FC_DRY_MM is treated as dry.
FC_WEIGHT = {0: 0.85, 1: 0.8, 2: 0.7, 3: 0.6, 4: 0.5, 5: 0.4, 6: 0.3, 7: 0.2}
FC_DRY_MM = 1.0


# %% Kaplan-Meier on a long grid
def km0(t, ev, w=None, top=len(GRID0) - 1):
    """S[k] = P(A0 > k) for k = 0..top from times t (ints) and events ev (draws)."""
    t = np.clip(np.asarray(t, int), 1, top)
    w = np.ones(len(t)) if w is None else np.asarray(w, float)
    C = np.bincount(t, weights=w, minlength=top + 2)
    E = np.bincount(t, weights=w * np.asarray(ev, float), minlength=top + 2)
    R = np.cumsum(C[::-1])[::-1]
    h = np.where(R > 0, E / np.where(R > 0, R, 1.0), 0.0)
    return np.cumprod(1.0 - h)[: top + 1]


def base_curves(T, draw, L, country, levels="pooled", train_country=None):
    """A0 curves: pooled, or by country shrunk toward pooled (k = 40). Returns (pooled, {country: S})."""
    t0 = np.asarray(T) + np.round(L).astype(int)
    S = km0(t0, draw)
    out = {}
    if levels == "country":
        for c in np.unique(country):
            m = country == c
            w = m.sum() / (m.sum() + K_COUNTRY)
            out[c] = w * km0(t0[m], np.asarray(draw)[m]) + (1 - w) * S
    return S, out


# %% predictive curves
def shift_mix(S0, Ls, p=None):
    """Curve of A = min(NOM, A0 - L) on 0..NOM, mixed over L values (ints) with weights p."""
    Ls = np.clip(np.asarray(Ls, int), 0, MAXL)
    p = np.full(len(Ls), 1.0 / len(Ls)) if p is None else np.asarray(p, float)
    k = np.arange(NOM + 1)
    S = (p[:, None] * S0[k[None, :] + Ls[:, None]]).sum(axis=0)
    S[NOM] = 0.0                                          # A never exceeds NOM
    return S


def l_hist(W, alpha):
    """Distinct L values (overs) and their weights from draws of W5."""
    L = np.round(alpha * np.asarray(W, float)).astype(int)
    u, c = np.unique(L, return_counts=True)
    return u, c / c.sum()


# %% scoring (same rules as conditions.overs)
FLOOR = 0.005


def floor(S):
    return (1 - FLOOR) * S + FLOOR * (1 - np.arange(S.shape[-1]) / NOM)


def loglik(S, T, draw):
    S = floor(np.atleast_2d(S))
    T = np.asarray(T, int)
    lo = (np.ceil(T / 10).astype(int) - 1) * 10
    hi = np.minimum(lo + 10, NOM)
    i = np.arange(len(T))
    p_bin = S[i, lo] - np.where(hi >= NOM, 0.0, S[i, hi])
    return np.where(draw, np.log(np.maximum(p_bin, 1e-12)), np.log(np.maximum(S[i, T - 1], 1e-12)))


def pmf(S):
    p = np.empty_like(S)
    p[:, 0] = 1 - S[:, 0]
    p[:, 1:] = S[:, :-1] - S[:, 1:]
    p[:, -1] += S[:, -1]
    return p


def draw_prob(S_A, S_N):
    return np.clip((pmf(floor(np.atleast_2d(S_A))) * S_N).sum(axis=1), 1e-4, 1 - 1e-4)


def to_quantiles(S, n_q=40):
    """Equally likely overs values (sim_params avail_q format) from a curve on 0..NOM."""
    cdf = 1 - S
    qs = (np.arange(n_q) + 0.5) / n_q
    return [int(min(np.searchsorted(cdf, q, side="left"), NOM)) for q in qs]


# %% weather draws
def clim_rows(clim, venue, dates, country=None):
    """Climatology rows (as dicts) for a ground and its days; the mean over the country's grounds when the ground is
    not in the table; None when neither is."""
    t = clim[clim["venue"] == venue]
    if not len(t) and country is not None and "country" in clim:
        t = clim[clim["country"] == country].groupby("period", as_index=False).mean(numeric_only=True)
    out = []
    for d in dates:
        k = cl.period_of(d)
        r = t[t["period"] == k]
        out.append(r.iloc[0].to_dict() if len(r) else None)
    return out


def _wet_amount(row, u):
    q = np.array([row[c] for c in cl.QCOLS], float)
    x = np.interp(u, np.r_[0.0, cl.QS, 1.0], np.r_[cl.WET_DAY, q, 10.0])
    return np.clip(x, cl.WET_DAY, 10.0)


def forecast_w(row, wfr_country):
    """A forecast day's own wet playing hours. Model rain is spread thin (light rain in many hours), so the daily
    total is used, not the forecast's wet hours: under FC_DRY_MM it is dry, else the mean measured w of days with
    that much rain in the country (wet_from_rain). Rain in the window (x 2.4, the window being 10 of 24 hours)
    stands in when there is no daily total; the forecast's own wet hours only when there are no amounts at all."""
    r24 = row.get("rain_24h_mm")
    rp = row.get("rain_play_mm")
    r = r24 if (r24 is not None and np.isfinite(r24)) else (2.4 * rp if (rp is not None and np.isfinite(rp)) else None)
    if r is None:
        w = row.get("wet_hours_play")
        return float(w) if (w is not None and np.isfinite(w)) else np.nan
    if r < FC_DRY_MM:
        return 0.0
    b = int(np.digitize(r, cl.RAIN_BINS[1:-1]))
    return float(wfr_country.get(b, np.nan))


def draw_w5(days, clim_list, wfr_country=None, n=N_DRAW, seed=1, pi=1.0):
    """Draws of W5 (sum of w over the days). days: list of dicts with 'kind' and the schema columns plus 'w'
    (observed w, may be NaN); clim_list: the matching climatology rows (dict or None). pi: share of draws that
    trust the observed days (the rest draw them from climatology: the station is not the ground)."""
    rng = np.random.default_rng(seed)
    W = np.zeros(n)
    trust = rng.random(n) < pi
    prev = None                                            # bool array of the previous day's wet state, or None
    for d, c in zip(days, clim_list):
        kind = d.get("kind") or "climatology"
        x = None
        if kind == "observed" and np.isfinite(d.get("w", np.nan)):
            x = np.full(n, float(d["w"]))
            if pi < 1 and c is not None:
                x = np.where(trust, x, _clim_draw(c, prev, rng, n))
        elif kind == "forecast":
            f = forecast_w(d, wfr_country or {})
            if np.isfinite(f):
                lead = int(round(d.get("lead_days") if np.isfinite(d.get("lead_days", np.nan)) else 3))
                lam = FC_WEIGHT.get(lead, 0.2 if lead > 7 else 0.85)
                if c is None:
                    x = np.full(n, f)
                else:
                    use = rng.random(n) < lam
                    xc = _clim_draw(c, prev, rng, n)
                    x = np.where(use, f, xc)
        if x is None:
            x = _clim_draw(c, prev, rng, n) if c is not None else np.full(n, 0.0)
        W += x
        prev = x >= cl.WET_DAY
    return W


def _clim_draw(c, prev, rng, n):
    p = np.full(n, c["p_wet"]) if prev is None else np.where(prev, c["p_ww"], c["p_wd"])
    wet = rng.random(n) < p
    return np.where(wet, _wet_amount(c, rng.random(n)), 0.0)


# %% model object
class Model:
    """alpha, the A0 curve(s) and the climatology a prediction needs."""

    def __init__(self, alpha, S0, S0_country=None, clim=None, wfr=None, levels="pooled", alpha_c=None, pi=1.0):
        self.alpha, self.S0, self.S0c, self.clim, self.wfr, self.levels = alpha, S0, S0_country or {}, clim, wfr, levels
        self.alpha_c, self.pi = alpha_c or {}, pi

    def a(self, country):
        return self.alpha_c.get(country, self.alpha)

    def base(self, country):
        return self.S0c.get(country, self.S0) if self.levels == "country" else self.S0

    def curve(self, days, country, venue, seed=1):
        """Overs-available curve on 0..NOM for one match from its per-day rows (list of dicts, day 1 first)."""
        dates = [d["date_local"] for d in days]
        cr = clim_rows(self.clim, venue, dates, country) if self.clim is not None else [None] * len(days)
        wc = {}
        if self.wfr is not None:
            t = self.wfr[self.wfr["country"] == country]
            t = t if len(t) else self.wfr[self.wfr["country"] == "_pooled"]
            wc = dict(zip(t["bin"].astype(int), t["w"]))
        W = draw_w5(days, cr, wc, seed=seed, pi=self.pi)
        u, p = l_hist(W, self.a(country))
        return shift_mix(self.base(country), u, p), W


def quantiles(days, country, venue=None, model=None, n_q=40, seed=1):
    """Equally likely overs-available values for a match from its per-day rows (DataFrame or list of dicts in the
    shared schema, plus optional 'w'; kind observed / forecast / climatology). Days missing from the rows are
    filled from climatology when date_local is given for them. Returns (values, info)."""
    model = model or load_model()
    rows = days.to_dict("records") if isinstance(days, pd.DataFrame) else list(days)
    venue = venue or (rows[0].get("venue") if rows else None)
    for r in rows:
        if "w" not in r or r["w"] is None:
            r["w"] = observed_w(r, country, model.wfr)
    S, W = model.curve(rows, country, venue, seed)
    q = to_quantiles(S, n_q)
    return q, {"median_overs": float(np.median(q)), "mean_wet_hours": float(W.mean()), "p_dry": float((W < cl.WET_DAY).mean())}


def observed_w(r, country, wfr):
    w = r.get("wet_hours_play")
    if w is not None and np.isfinite(w):
        return float(w)
    r24 = r.get("rain_24h_mm")
    if r24 is None or not np.isfinite(r24) or wfr is None:
        return np.nan
    t = wfr[wfr["country"] == country]
    t = t if len(t) else wfr[wfr["country"] == "_pooled"]
    b = int(np.digitize(r24, cl.RAIN_BINS[1:-1]))
    m = dict(zip(t["bin"].astype(int), t["w"]))
    return float(m.get(b, np.nan))


# %% fitting
def match_w5(td, clim):
    """Observed W5 per match: the sum of w over the five days, a missing day replaced by its climatological mean.
    td: test days with 'w'. Returns DataFrame match_id, W5, n_obs."""
    c = clim.set_index(["venue", "period"])["wet_hours"]
    per = td["date_local"].map(lambda d: cl.period_of(d))
    fill = pd.Series([c.get((v, p), np.nan) for v, p in zip(td["venue"], per)], index=td.index)
    w = td["w"].fillna(fill).fillna(0.0)
    return pd.DataFrame({"match_id": td["match_id"], "w": w, "obs": td["w"].notna()}).groupby("match_id").agg(
        W5=("w", "sum"), n_obs=("obs", "sum")).reset_index()


def fit_alpha(train, levels="pooled", first_inner=2013):
    """alpha by leave-one-year-out log-likelihood of the overs available on the training years (observed W5)."""
    years = sorted(y for y in train["year"].unique() if y >= first_inner)
    best, best_ll = None, -np.inf
    for a in ALPHAS:
        ll = 0.0
        for y in years:
            tr, te = train[train["year"] != y], train[train["year"] == y]
            S0, Sc = base_curves(tr["T"].to_numpy(), tr["draw"].to_numpy(), a * tr["W5"].to_numpy(), tr["country"].to_numpy(), levels)
            for r in te.itertuples(index=False):
                S = shift_mix(Sc.get(r.country, S0) if levels == "country" else S0, [int(round(a * r.W5))])
                ll += loglik(S, [r.T], [r.draw])[0]
        if ll > best_ll:
            best, best_ll = a, ll
    return best


def fit(train, clim, wfr, levels="pooled", alpha=None):
    a = fit_alpha(train, levels) if alpha is None else alpha
    S0, Sc = base_curves(train["T"].to_numpy(), train["draw"].to_numpy(), a * train["W5"].to_numpy(), train["country"].to_numpy(), levels)
    return Model(a, S0, Sc, clim, wfr, levels)


MIN_COUNTRY = 20                   # Tests a host country needs in training for its own alpha
PIS = [0.5, 0.7, 0.85, 1.0]


def fit_alpha_country(train, alpha0, first_inner=2013):
    """alpha by host country (the stations differ: half-hourly airport reports see more wet hours than 3-hourly
    synops), each chosen by leave-one-year-out log-likelihood of that country's training Tests, the others at
    alpha0, A0 pooled. Countries with fewer than MIN_COUNTRY training Tests keep alpha0."""
    years = sorted(y for y in train["year"].unique() if y >= first_inner)
    C, W5, T, D = train["country"].to_numpy(), train["W5"].to_numpy(), train["T"].to_numpy(), train["draw"].to_numpy()
    Y = train["year"].to_numpy()
    out = {}
    for c in sorted(set(C)):
        m = C == c
        if m.sum() < MIN_COUNTRY:
            continue
        best, best_ll = alpha0, -np.inf
        for a in ALPHAS:
            al = np.where(m, a, alpha0)
            ll = 0.0
            for y in years:
                tr, te = Y != y, (Y == y) & m
                if not te.any():
                    continue
                S0 = km0(T[tr] + np.round(al[tr] * W5[tr]).astype(int), D[tr])
                for t, d, w in zip(T[te], D[te], W5[te]):
                    ll += loglik(shift_mix(S0, [int(round(a * w))]), [t], [d])[0]
            if ll > best_ll:
                best, best_ll = a, ll
        out[c] = best
    return out


def fit_full(train, clim, wfr, alpha0=None, td_obs=None):
    """Pooled alpha, then alpha by country, then pi (trust in the observed days) by log-likelihood on the
    training Tests (in sample for the A0 curve). td_obs: {match_id: [day rows with 'w']} for pi; skipped if None."""
    a0 = fit_alpha(train) if alpha0 is None else alpha0
    ac = fit_alpha_country(train, a0)
    al = train["country"].map(ac).fillna(a0).to_numpy()
    S0 = km0(train["T"].to_numpy() + np.round(al * train["W5"].to_numpy()).astype(int), train["draw"].to_numpy())
    mod = Model(a0, S0, None, clim, wfr, "pooled", ac, 1.0)
    if td_obs is not None:
        So, Sc = [], []
        for r in train.itertuples(index=False):
            rows = td_obs.get(r.match_id)
            So.append(shift_mix(S0, [int(round(mod.a(r.country) * r.W5))]))
            days = [{"kind": "climatology", "date_local": x["date_local"], "w": np.nan} for x in rows] if rows else \
                [{"kind": "climatology", "date_local": (r.date + pd.Timedelta(days=k)).strftime("%Y-%m-%d"), "w": np.nan} for k in range(5)]
            Sc.append(mod.curve(days, r.country, r.venue, seed=7)[0])
        So, Sc = np.array(So), np.array(Sc)
        lls = {p: loglik(p * So + (1 - p) * Sc, train["T"], train["draw"]).sum() for p in PIS}
        mod.pi = max(lls, key=lls.get)
    return mod


# %% static parameters for the live build
def save_model(model, n_train):
    """alpha and the A0 curve (P(A0 > k) at every 5 overs to NOM + MAXL, 4 decimals) -> static/weather/timelost.json."""
    k = np.arange(0, len(GRID0), 5)
    out = {"what": "Time lost to weather in a Test (models/intl/weather/timelost.py). A = min(450, A0 - alpha * W5): "
                   "W5 wet playing hours over the five days, A0 the overs in the dry (survival curve S0[k] = P(A0 > k), "
                   "every 5 overs). alpha_c: alpha by host country; pi: trust in observed days.", "alpha": model.alpha,
           "alpha_c": model.alpha_c, "pi": model.pi, "levels": model.levels, "step": 5,
           "S0": [round(float(x), 4) for x in model.S0[k]], "n_tests": int(n_train), "since": SINCE}
    PARAMS.write_text(json.dumps(out, indent=1))
    return out


def load_model(path=PARAMS, clim=None, wfr=None):
    p = json.loads(path.read_text())
    k = np.arange(0, len(GRID0), p["step"])
    S0 = np.interp(GRID0, k, np.array(p["S0"], float))
    clim = cl.load() if clim is None else clim
    wfr = pd.read_csv(cl.WFR) if wfr is None else wfr
    return Model(p["alpha"], S0, None, clim, wfr, "pooled", p.get("alpha_c"), p.get("pi", 1.0))
