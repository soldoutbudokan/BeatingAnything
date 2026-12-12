"""Walk-forward tests of the time-lost model (T1 observed rain, look-ahead; T2 climatology) against the
published by-country overs curve, in the conditions stream's framework.

Each calendar year 2015-2026 is scored with models fitted on Tests from 2010 to the end of the year before. The
climatology and the rain-to-wet-hours table for a year use weather days before 1 January of that year only.

Models (overs-available curves):
  M0       by-country Kaplan-Meier, k = 40 toward pooled (the published curve)
  M1       pooled Kaplan-Meier
  T1       A0 pooled, L = alpha x observed W5 of the match (look-ahead: the match's own weather)
  T1c      as T1 with A0 by country (k = 40)
  T2       A0 pooled, W5 drawn from the ground's climatology for the match dates (usable before a match)
  T2c      as T2 with A0 by country (k = 40)
  T1m, T2m added after the first run: alpha by host country (fit_alpha_country), and for T1m a mixture that trusts
           the observed days with weight pi (chosen on the training Tests) and draws them from climatology otherwise
Score: log-likelihood of the overs available per match and the log loss of the time-only draw chance (overs a
result needs: by-country curve, draws censored), as in conditions/overs.py.

    python -m models.intl.weather.walkforward         # writes data/processed/intl/weather/wf_timelost.parquet
    python -m models.intl.weather.walkforward static  # the live tables: static/weather/timelost.json, climatology.csv
"""
# %% imports
import numpy as np
import pandas as pd

from models.intl.conditions import overs as ov
from models.intl.weather import climatology as cl
from models.intl.weather import timelost as tl
from models.intl.weather.observed import PROC
from models.intl.weather.schema import grounds

YEARS = range(2015, 2027)


# %% data
def load():
    m = ov.load_tests()
    td = pd.read_parquet(PROC / "test_days.parquet")
    g = pd.read_parquet(PROC / "ground_days.parquet")
    return m, td, g


def fold_inputs(m, td, g, cut):
    """Climatology, rain table and per-match observed W5 with weather before `cut` only (W5 of the matches
    themselves uses their own days: that is the observed-weather model)."""
    country = grounds().set_index("venue")["country"]
    gb = g[g["date_local"] < str(pd.Timestamp(cut).date())]
    wfr = cl.wet_from_rain(gb, country)
    clim = cl.clim_table(gb, wfr=wfr)
    t = td.copy()
    t["w"] = cl.effective_w(t, country, wfr)
    w5 = tl.match_w5(t, clim)
    mm = m.merge(w5, on="match_id", how="left")
    mm["W5"] = mm["W5"].fillna(0.0)
    mm["n_obs"] = mm["n_obs"].fillna(0)
    return clim, wfr, mm


def _seed(mid):
    return int(mid) % 100003 + 1 if str(mid).isdigit() else 1


def clim_days(r):
    return [{"kind": "climatology", "date_local": (r.date + pd.Timedelta(days=k)).strftime("%Y-%m-%d"), "w": np.nan}
            for k in range(5)]


# %% walk-forward
def run(years=YEARS):
    m, td, g = load()
    rows = []
    for y in years:
        cut = pd.Timestamp(f"{y}-01-01")
        clim, wfr, mm = fold_inputs(m, td, g, cut)
        train = mm[(mm["date"] >= tl.SINCE) & (mm["date"] < cut)]
        test = mm[(mm["date"] >= cut) & (mm["date"] < pd.Timestamp(f"{y + 1}-01-01"))]
        if not len(test):
            continue
        SN = ov.n_curves(train, test)
        res = {"match_id": test["match_id"].to_numpy(), "year": y, "date": test["date"].to_numpy(), "T": test["T"].to_numpy(),
               "draw": test["draw"].to_numpy(), "country": test["country"].to_numpy(), "venue": test["venue"].to_numpy(),
               "W5": test["W5"].to_numpy(), "n_obs": test["n_obs"].to_numpy()}
        for name, lv in (("M0", (["country"], [ov.K_COUNTRY])), ("M1", ([], []))):
            S = ov.predict_curves(train, test, *lv)
            res[f"ll_{name}"] = ov.loglik(S, test["T"], test["draw"])
            res[f"pd_{name}"] = ov.draw_prob(S, SN)
        chosen = {}
        for lev, sfx in (("pooled", ""), ("country", "c")):
            mod = tl.fit(train, clim, wfr, lev)
            chosen[lev] = mod.alpha
            S1 = np.array([tl.shift_mix(mod.base(r.country), [int(round(mod.alpha * r.W5))]) for r in test.itertuples(index=False)])
            S2 = np.array([mod.curve(clim_days(r), r.country, r.venue, seed=_seed(r.match_id))[0]
                           for r in test.itertuples(index=False)])
            for nm, S in ((f"T1{sfx}", S1), (f"T2{sfx}", S2)):
                res[f"ll_{nm}"] = tl.loglik(S, test["T"], test["draw"])
                res[f"pd_{nm}"] = tl.draw_prob(S, SN)
                res[f"med_{nm}"] = [np.searchsorted(1 - s, 0.5) for s in S]
        # added after the first run (see the report): alpha by host country and partial trust in observed days
        tobs = {k: g.sort_values("day").to_dict("records") for k, g in td[td["match_id"].isin(train["match_id"])].groupby("match_id")}
        mod = tl.fit_full(train, clim, wfr, alpha0=chosen["pooled"], td_obs=tobs)
        chosen["alpha_c"], chosen["pi"] = mod.alpha_c, mod.pi
        S2 = np.array([mod.curve(clim_days(r), r.country, r.venue, seed=_seed(r.match_id))[0] for r in test.itertuples(index=False)])
        S1 = np.array([mod.pi * tl.shift_mix(mod.S0, [int(round(mod.a(r.country) * r.W5))]) + (1 - mod.pi) * s2
                       for r, s2 in zip(test.itertuples(index=False), S2)])
        # control (declared with T1m / T2m): the same model, every match given one pooled climatology (the mean of
        # every ground's rows, all year): is the gain from the weather at the ground and time, or from the shape?
        pool = clim.mean(numeric_only=True).to_dict()
        mp = tl.fit(train, None, wfr, "pooled", alpha=chosen["pooled"])
        S3 = np.array([tl.shift_mix(mp.S0, *tl.l_hist(tl.draw_w5(clim_days(r), [pool] * 5, seed=_seed(r.match_id)), mp.alpha))
                       for r in test.itertuples(index=False)])
        for nm, S in (("T1m", S1), ("T2m", S2), ("T2p", S3)):
            res[f"ll_{nm}"] = tl.loglik(S, test["T"], test["draw"])
            res[f"pd_{nm}"] = tl.draw_prob(S, SN)
            res[f"med_{nm}"] = [np.searchsorted(1 - s, 0.5) for s in S]
        rows.append(pd.DataFrame(res))
        print(y, len(test), "alpha", chosen, "train", len(train), flush=True)
    return pd.concat(rows, ignore_index=True)


# %% summaries
def _dl(r, nm):
    p = r[f"pd_{nm}"]
    return -(r["draw"] * np.log(p) + (~r["draw"]) * np.log(1 - p))


def summarise(r, base="M0", by=None):
    names = [c[3:] for c in r.columns if c.startswith("ll_")]
    out = []
    groups = [("all", r)] if by is None else list(r.groupby(by))
    for key, x in groups:
        for nm in names:
            d = x[f"ll_{nm}"] - x[f"ll_{base}"]
            dd = _dl(x, nm) - _dl(x, base)
            by_year = x.assign(d=d).groupby("year")["d"].sum()
            n = len(x)
            out.append({"group": key, "model": nm, "n": n, "draws": int(x["draw"].sum()), "ll": x[f"ll_{nm}"].mean(),
                        "d_ll": d.mean(), "d_ll_se": d.std() / np.sqrt(n) if n > 1 else np.nan,
                        "years_better": int((by_year > 0).sum()), "years": len(by_year),
                        "draw_ll": _dl(x, nm).mean(), "d_draw": dd.mean(), "d_draw_se": dd.std() / np.sqrt(n) if n > 1 else np.nan,
                        "draw_quoted": x[f"pd_{nm}"].mean(), "draw_actual": x["draw"].mean()})
    return pd.DataFrame(out)


def coverage(td, m):
    """Share of Test days (2001 on) with each field, by host country and overall."""
    t = td.merge(m[["match_id", "country"]], on="match_id")
    f = ["rain_24h_mm", "rain_play_mm", "wet_hours_play", "cloud_play"]
    t["any_w"] = t["wet_hours_play"].notna() | t["rain_24h_mm"].notna()
    a = t[f + ["any_w"]].notna().mean().to_frame("all").T
    a.loc["all", "any_w"] = t["any_w"].mean()
    b = t.groupby("country")[f].apply(lambda x: x.notna().mean())
    b["any_w"] = t.groupby("country")["any_w"].mean()
    b["days"] = t.groupby("country").size()
    return pd.concat([b, a.assign(days=len(t))])


def static():
    """The live model: alpha and A0 fitted on every Test since 2010 with all weather days, the climatology and rain
    table from every year -> static/weather/{timelost.json, climatology.csv, wet_from_rain.csv}."""
    m, td, g = load()
    cl.build(g)
    clim, wfr, mm = fold_inputs(m, td, g, pd.Timestamp("2100-01-01"))
    train = mm[mm["date"] >= tl.SINCE]
    mod = tl.fit(train, clim, wfr, "pooled")
    out = tl.save_model(mod, len(train))
    print("alpha", out["alpha"], "tests", out["n_tests"])
    return mod


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["static"]:
        static()
        sys.exit()
    r = run()
    r.to_parquet(PROC / "wf_timelost.parquet", index=False)
    pd.set_option("display.width", 220)
    print(summarise(r).round(4).to_string())
    print(summarise(r[r["date"] >= np.datetime64("2023-01-01")]).round(4).to_string())
    print(summarise(r, by="country")[lambda x: x["model"].isin(["T1", "T2"])].round(4).to_string())
