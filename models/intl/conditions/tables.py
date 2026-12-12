"""Write the tracked conditions tables under models/intl/static/conditions/.

    python -m models.intl.conditions.tables

Needs the walk-forward outputs of overs.py and shocks.py (data/processed/intl/test/conditions_*.parquet).
Rain climatology from ERA5 is written only if the Open-Meteo archive has been cached (weather.py archive).
"""
# %% imports
import json
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl.conditions import overs, shocks, weather

ROOT = Path(__file__).resolve().parents[3]
STATIC = ROOT / "models/intl/static/conditions"
PROC = ROOT / "data/processed/intl/test"


# %% ERA5 climatology (used only when the archive is cached)
def climatology(daily, before=None, wet_mm=5.0):
    """By weather point and calendar month, from days before `before`: mean rain (mm/day), mean hours of rain, share
    of days with at least wet_mm, and the number of years. No look-ahead when `before` is the forecast date."""
    d = daily if before is None else daily[daily["date"] < pd.Timestamp(before)]
    d = d.assign(month=d["date"].dt.month, year=d["date"].dt.year, wet=(d["rain_mm"] >= wet_mm).astype(float))
    return (d.groupby(["point", "month"])
             .agg(rain_mm=("rain_mm", "mean"), rain_h=("rain_h", "mean"), wet_share=("wet", "mean"), years=("year", "nunique"))
             .reset_index())


def chol(S):
    S = (S + S.T) / 2
    a = np.sqrt(max(S[0, 0], 0.0))
    b = S[0, 1] / a if a > 0 else 0.0
    c = np.sqrt(max(S[1, 1] - b * b, 0.0))
    return [[round(a, 4), 0.0], [round(b, 4), round(c, 4)]]


# %% build
def main():
    STATIC.mkdir(parents=True, exist_ok=True)
    m = overs.load_tests()
    # ---- time
    wf = pd.read_parquet(PROC / "conditions_overs_wf.parquet")
    summ = overs.summarise(wf)
    summ_recent = overs.summarise(wf[wf["date"] >= np.datetime64("2023-01-01")])
    tab = overs.final_table(m, levels=("country",), ks=[overs.K_COUNTRY])
    out = {"what": "Overs available in a Test: 40 equally likely values per key (sim_params avail_q format). "
                   "Fitted on Tests 2010-01-01 to the end of the data.",
           "recommended": "unchanged: by-country curve shrunk to pooled (k=40). Ground and ground-month levels were "
                          "rejected walk-forward (leave-one-year-out chose no ground level in all 12 years).",
           "avail_q": tab,
           "walk_forward_2015_2026": summ.round(4).to_dict("records"),
           "walk_forward_2023_2026": summ_recent.round(4).to_dict("records")}
    (STATIC / "overs_available.json").write_text(json.dumps(out, indent=1))
    # ---- ODI rain index by ground and month (cricket-only rain climatology)
    o = overs.load_odis()
    f = overs.rain_index(o, pd.Timestamp("2026-12-11"))
    g = o.groupby(["country", "ground", "month"])["hit"].agg(odis="count", rain_hit="sum").reset_index()
    tests = m[["country", "ground", "month"]].drop_duplicates()
    g = g.merge(tests, how="outer", on=["country", "ground", "month"]).fillna({"odis": 0, "rain_hit": 0})
    g["share_shrunk"] = [round(f(r.country, r.ground, r.month), 4) for r in g.itertuples(index=False)]
    g.sort_values(["country", "ground", "month"]).to_csv(STATIC / "rain_index_odi.csv", index=False)
    # ---- ERA5 climatology if cached
    daily = weather.load_archive()
    if len(daily):
        climatology(daily).round(4).to_csv(STATIC / "climatology_era5.csv", index=False)
    # ---- shocks
    inn = shocks.load_innings()
    S = shocks.sizes(shocks.moments(inn))
    st = pd.read_parquet(PROC / "conditions_size_test.parquet")
    res = {}
    for c in ("ll_group", "ll_published", "ll_none"):
        d = st[c] - st["ll_pool"]
        res[c.replace("ll_", "") + "_minus_pooled"] = {"total": round(float(d.sum()), 2), "se": round(float(d.std() * np.sqrt(len(d))), 2),
                                                       "folds_better": int((st.assign(d=d).groupby("fold")["d"].sum() > 0).sum())}
    by_country = {}
    for c, d in inn.groupby("country"):
        Sc = shocks.sizes(shocks.moments(d))
        by_country[c] = {"matches": int(d["match_id"].nunique()), **{k: round(v, 3) for k, v in shocks.sd_row(Sc).items()}}
    out = {"what": "Conditions shocks sized on held-out Tests (eight walk-forward folds, six months after each cut-off, "
                   f"{inn['match_id'].nunique()} matches, {len(inn)} innings). Log-odds on the scoring and wicket axes.",
           "recommended": {"L_match": chol(S["match"]), "L_side": chol(S["side"]), "L_inn": chol(S["inn"])},
           "sd": {k: round(v, 4) for k, v in shocks.sd_row(S).items()},
           "cov": {k: np.round(v, 5).tolist() for k, v in S.items()},
           "size_test_country_vs_pooled": res,
           "by_country_raw_not_recommended": by_country,
           "shape": {"match_level": "skewness and kurtosis inside the normal band",
                     "innings_level": "right-skewed and fat-tailed (outside the normal band); no simple alternative beat "
                                      "the normal out of fold",
                     "match_scale_mixture_not_recommended": {"p": 0.13, "lambda": 2.3, "base_var_scale": 0.86,
                                                             "gain_loglik": 15.05, "se": 8.60, "folds_better": 6}}}
    (STATIC / "shocks.json").write_text(json.dumps(out, indent=1))
    print("wrote", sorted(p.name for p in STATIC.iterdir()))


if __name__ == "__main__":
    main()
