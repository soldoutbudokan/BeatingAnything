"""The weather tests in one small tracked file (static/weather/results_test.json) for the method page.

    python -m models.intl.weather.snapshot

Reads the walk-forward of the conditional curves (data/processed/intl/weather/wf_cond.parquet) and the simulator
backtests adopted:lofo (the build without weather), adopted:wxc_clim, adopted:wxc_fc and adopted:wxc_obs.
"""
# %% imports
import json

import numpy as np
import pandas as pd

from models.intl.backtest import report, scoring
from models.intl.weather import cond, gfs, simreport
from models.intl.weather import walkforward as wf
from models.intl.weather.observed import PROC
from models.intl.weather.schema import STATIC

OUT = STATIC / "results_test.json"
REF = "adopted:lofo"
RUNS = {"climatology": "adopted:wxc_clim", "forecast": "adopted:wxc_fc", "observed": "adopted:wxc_obs"}
WET_BINS = [-0.1, 0, 2, 5, 10, 15, 80]


# %% pieces
def _auc(s, y):
    s, y = np.asarray(s, float), np.asarray(y).astype(int)
    k = np.isfinite(s)
    s, y = s[k], y[k]
    rk = pd.Series(s).rank().to_numpy()
    n1, n0 = y.sum(), len(y) - y.sum()
    return float((rk[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def walk_forward(r):
    keep = ("n", "draws", "d_ll", "d_ll_lo", "d_ll_hi", "d_draw", "d_draw_lo", "d_draw_hi")
    cmp = {f"{a}_vs_{b}": {k: (int(v) if k in ("n", "draws") else round(float(v), 4)) for k, v in wf.compare(r, a, b).items() if k in keep}
           for a, b in (("C1", "M0"), ("C2", "M0"), ("C3", "C2"), ("C3", "M0"))}
    f = r[r["pd_C3"].notna()]
    x = r[r["n_obs"] >= 4].assign(b=lambda d: pd.cut(d["W5"], WET_BINS))
    t = x.groupby("b", observed=True).agg(n=("draw", "size"), drawn=("draw", "mean"), country_curve=("pd_M0", "mean"),
                                           observed_rain=("pd_C1", "mean")).reset_index()
    by = [{"wet_hours": f"{max(iv.left, 0):g}-{iv.right:g}" if iv.right < 80 else f"over {iv.left:g}" if iv.left > 0 else "0",
           "n": int(n), "drawn": round(float(d), 3), "country_curve": round(float(a), 3), "observed_rain": round(float(b), 3)}
          for iv, n, d, a, b in zip(t["b"], t["n"], t["drawn"], t["country_curve"], t["observed_rain"])]
    by[0]["wet_hours"] = "0"
    return {"years": [int(r["year"].min()), int(r["year"].max())], "tests": int(len(r)), "draws": int(r["draw"].sum()),
            "forecast_tests": int(len(f)), "forecast_draws": int(f["draw"].sum()), "compare": cmp,
            "auc": {"country_curve": round(_auc(r["pd_M0"], r["draw"]), 3), "climatology": round(_auc(r["pd_C2"], r["draw"]), 3),
                    "observed": round(_auc(r["pd_C1"], r["draw"]), 3)},
            "auc_forecast_tests": {k: round(_auc(f[f"pd_{c}"], f["draw"]), 3) for k, c in
                                   (("country_curve", "M0"), ("climatology", "C2"), ("forecast", "C3"), ("observed", "C1"))},
            "by_observed_wet_hours": by}


def simulator():
    entries = [REF] + [e for e in RUNS.values()]
    d = report.frame(entries)
    L = {e: simreport.losses(d, e) for e in entries}
    out = {"tests": int(len(d)), "decided": int(L[REF][3].sum()), "drawn": round(float((d["res"] == "draw").mean()), 4), "runs": {}}
    for nm, e in [("no_weather", REF)] + list(RUNS.items()):
        l2, l3, ld, _ = L[e]
        r = {"ll2": round(float(np.nanmean(l2)), 4), "ll3": round(float(l3.mean()), 4), "draw_ll": round(float(ld.mean()), 4),
             "draw_said": round(float(d[f"{e}_draw"].mean()), 4), "draw_auc": round(_auc(d[f"{e}_draw"], d["res"] == "draw"), 3),
             "overs_sim": round(float(d[f"{e}|x_overs"].mean()), 1)}
        if e != REF:
            for k, j in (("ll2", 0), ("ll3", 1), ("draw_ll", 2)):
                a, b = L[e][j], L[REF][j]
                m = ~np.isnan(a) & ~np.isnan(b)
                bs = scoring.paired_bootstrap(a[m], b[m], n=10000)
                r[f"d_{k}"] = [round(float(bs[x]), 4) for x in ("diff", "lo", "hi")]
        out["runs"][nm] = r
    out["overs_real"] = round(float(d["overs"].mean()), 1)
    dr = d[d["res"] == "draw"]
    out["draws"] = int(len(dr))
    out["draws_350_overs_or_more"] = int((dr["overs"] >= 350).sum())
    h = pd.read_csv(PROC / "hooks_forecast.csv").drop_duplicates("match_id", keep="last")
    x = d.assign(match_id=d["match_id"].astype(str)).merge(h.assign(match_id=h["match_id"].astype(str))[["match_id", "mean_wet_hours"]], on="match_id")
    x["b"] = pd.cut(x["mean_wet_hours"], [-0.1, 1, 2.5, 4.5, 40])
    x["y"] = (x["res"] == "draw").astype(float)
    t = x.groupby("b", observed=True).agg(n=("y", "size"), drawn=("y", "mean"), no_weather=(f"{REF}_draw", "mean"),
                                           forecast=(f"{RUNS['forecast']}_draw", "mean")).reset_index()
    out["by_forecast_wet_hours"] = [{"wet_hours": f"{max(iv.left, 0):g}-{iv.right:g}" if iv.right < 40 else f"over {iv.left:g}", "n": int(n),
                                     "drawn": round(float(a), 3), "no_weather": round(float(b), 3), "forecast": round(float(c), 3)}
                                    for iv, n, a, b, c in zip(t["b"], t["n"], t["drawn"], t["no_weather"], t["forecast"])]
    return out


def forecast_skill():
    td = pd.read_parquet(PROC / "test_days.parquet")
    p = cond.fc_pairs(gfs.load_tracked(), td)
    near = p[p["lead"] < cond.LEAD_EDGES[1]]
    dry, wet = near[near["rain"] <= cond.FC_BINS[0]], near[near["rain"] > cond.FC_BINS[-1]]
    return {"pairs": int(len(p)), "from": p["date_local"].min(), "to": p["date_local"].max(),
            "spearman": round(float(near["rain"].corr(near["w"], method="spearman")), 3),
            "dry_forecast_days": int(len(dry)), "dry_forecast_wet_share": round(float((dry["w"] >= 1).mean()), 3),
            "wet_forecast_days": int(len(wet)), "wet_forecast_wet_share": round(float((wet["w"] >= 1).mean()), 3),
            "wet_forecast_mean_wet_hours": round(float(wet["w"].mean()), 2)}


# %% main
def build():
    r = pd.read_parquet(PROC / "wf_cond.parquet")
    m = cond.load_model()
    out = {"what": "Tests of the weather input to the Test model (models/intl/weather): the walk-forward of the overs-"
                   "available curves (time-only draw chance; differences are log loss, negative is better) and the "
                   "simulator backtest with the curves in place of the host country's.",
           "model": {"tests": int(m.n_train), "since": cond.SINCE, "bandwidth": m.h, "forecast_max_lead_days": cond.FC_MAX_LEAD,
                     "wet_hours": [0, 5, 10, 15, 22],
                     "median_overs": [int(np.searchsorted(1 - m.given(w, None), 0.5)) for w in (0, 5, 10, 15, 22)],
                     "p_under_350": [round(float(1 - m.given(w, None)[350]), 3) for w in (0, 5, 10, 15, 22)]},
           "forecast_skill": forecast_skill(), "walk_forward": walk_forward(r), "simulator": simulator()}
    OUT.write_text(json.dumps(out, indent=1))
    return out


if __name__ == "__main__":
    print(json.dumps(build(), indent=1)[:3000])
