"""Draws in Tests against the market: the tests declared in cricket-test-draws-declaration-2026-12-21.md.

    BACKTEST_FOLDS=ext python reports/cricket-test-draws-2026-12-21.py [diagnose|fixes|all]

Writes reports/cricket-test-draws-2026-12-21.json (one key per test) and prints the tables.
"""
# %% imports
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("BACKTEST_FOLDS", "ext")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy.stats import fisher_exact  # noqa: E402

from models.intl.backtest import scoring  # noqa: E402
from models.intl.market import draws as D  # noqa: E402
from models.intl.market.prices import load_prices  # noqa: E402
from models.intl.market.score import boot_mean, fmt  # noqa: E402

ENTRY = "adopted:lofo16"
OUT = ROOT / "reports" / "cricket-test-draws-2026-12-21.json"
pd.set_option("display.width", 250, "display.max_columns", 40, "display.max_rows", 200)


def iv(d):
    m, lo, hi = boot_mean(np.asarray(d, float))
    return dict(mean=m, lo=lo, hi=hi, n=int(len(d)), text=fmt(m, lo, hi))


def boot_slope(x, y, n=10000, seed=0):
    """OLS slope of y on x with a bootstrap interval over Tests."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    k = ~(np.isnan(x) | np.isnan(y))
    x, y = x[k], y[k]
    if len(x) < 10 or np.std(x) == 0:
        return dict(n=int(len(x)))
    sl = lambda a, b: float(np.cov(a, b, bias=True)[0, 1] / np.var(a))
    i = np.random.default_rng(seed).integers(0, len(x), (n, len(x)))
    b = np.array([sl(x[j], y[j]) if np.var(x[j]) > 0 else np.nan for j in i])
    lo, hi = np.nanpercentile(b, [2.5, 97.5])
    return dict(n=int(len(x)), slope=sl(x, y), lo=float(lo), hi=float(hi), r=float(np.corrcoef(x, y)[0, 1]),
                text=fmt(sl(x, y), float(lo), float(hi), 4))


# %% N: noise
def noise(F, P):
    y, p, mk = P["drawn"].to_numpy(), P["mod_d"].to_numpy(), P["mkt_d"].to_numpy()
    out = dict(n=len(P), drawn=int(y.sum()), model_said=float(p.sum()), market_said=float(mk.sum()),
               N1_model_p=D.pb_pvalue(p, y.sum()), N1_market_p=D.pb_pvalue(mk, y.sum()))
    # N2 on the pre-toss chance, in date order; the block is every Test from the first priced one on
    first = P["date"].min()
    width = int((F["date"] >= first).sum())
    last, mx, pv = D.scan_pvalue(F["p_draw"].to_numpy(), F["drawn"].to_numpy(), width)
    out.update(N2_block=width, N2_block_drawn=int(F["drawn"].to_numpy()[-width:].sum()), N2_block_said=float(F["p_draw"].to_numpy()[-width:].sum()),
               N2_surplus=last, N2_max_surplus_anywhere=mx, N2_p=pv,
               N2_one_block_p=D.pb_pvalue(F["p_draw"].to_numpy()[-width:], F["drawn"].to_numpy()[-width:].sum()))
    out["N3_market_minus_model"] = iv(mk - p)
    out["N3_logodds"] = iv(scoring.logit(mk) - scoring.logit(p))
    out["N3_market_higher_share"] = float((mk > p).mean())
    return out


# %% S: shift
def shift(F, P):
    first = P["date"].min()
    per = np.where(F["date"] >= first, "priced era", np.where(F["date"] >= "2023-01-01", "2023 to first price", "2019-22"))
    miss = (F["drawn"] - F["p_draw"]).to_numpy()
    out = {"first_priced": str(first.date()), "S1": {}}
    for k in ("2019-22", "2023 to first price", "priced era"):
        m = per == k
        out["S1"][k] = dict(n=int(m.sum()), said=float(F.loc[m, "p_draw"].mean()), drawn=float(F.loc[m, "drawn"].mean()), miss=iv(miss[m]))
    a, b = miss[per == "priced era"], miss[per != "priced era"]
    rng = np.random.default_rng(0)
    bs = np.array([a[rng.integers(0, len(a), len(a))].mean() - b[rng.integers(0, len(b), len(b))].mean() for _ in range(10000)])
    out["S1"]["late_minus_rest"] = dict(mean=float(a.mean() - b.mean()), lo=float(np.percentile(bs, 2.5)), hi=float(np.percentile(bs, 97.5)))
    # S2
    era = F[F["date"] >= first]
    ip = era["match_id"].isin(P["match_id"])
    out["S2"] = {k: dict(n=int(m.sum()), said=float(era.loc[m, "p_draw"].mean()), drawn=float(era.loc[m, "drawn"].mean()))
                 for k, m in (("priced", ip), ("unpriced", ~ip))}
    out["S2"]["unpriced_list"] = era.loc[~ip, ["date", "A", "B", "res"]].assign(date=lambda d: d["date"].astype(str)).to_dict("records")
    # S3: every Test
    m = pd.read_parquet(D.MATCHES, columns=["match_id", "date", "season", "country", "result", "n_days", "m_legal"])
    m = m[m["date"] >= "2015-01-01"].copy()
    m["drawn"] = (m["result"] != "win").astype(float)
    m["yr"] = m["date"].dt.year
    out["S3_by_year"] = m.groupby("yr").agg(n=("drawn", "size"), drawn=("drawn", "mean"), three_days=("n_days", lambda s: float((s <= 3).mean())),
                                            balls=("m_legal", "mean")).round(3).reset_index().to_dict("records")
    late = m[m["date"] >= first]
    early = m[(m["date"] < first) & (m["date"] >= first - pd.DateOffset(years=8))]
    tab = [[int(late["drawn"].sum()), int(len(late) - late["drawn"].sum())], [int(early["drawn"].sum()), int(len(early) - early["drawn"].sum())]]
    hr = early.groupby("country")["drawn"].mean()
    exp_mix = float(late["country"].map(hr).fillna(early["drawn"].mean()).mean())
    out["S3"] = dict(late_n=len(late), late_rate=float(late["drawn"].mean()), early_n=len(early), early_rate=float(early["drawn"].mean()),
                     fisher_p=float(fisher_exact(tab)[1]), early_rate_at_late_host_mix=exp_mix,
                     late_vs_mix_p=D.pb_pvalue(late["country"].map(hr).fillna(early["drawn"].mean()).to_numpy(), late["drawn"].sum()),
                     three_days=dict(late=float((late["n_days"] <= 3).mean()), early=float((early["n_days"] <= 3).mean())),
                     balls=dict(late=float(late["m_legal"].mean()), early=float(early["m_legal"].mean())),
                     host_mix=pd.DataFrame({"late": late["country"].value_counts(normalize=True), "early": early["country"].value_counts(normalize=True),
                                            "early_draw_rate": hr, "late_draw_rate": late.groupby("country")["drawn"].mean(),
                                            "late_n": late["country"].value_counts()}).fillna(0).round(3).reset_index().to_dict("records"))
    # S4 rain
    since21 = F[F["fc_wet"].notna()]
    g = {"priced": since21["match_id"].isin(P["match_id"]), "earlier from 2021": since21["date"] < first}
    out["S4_rain"] = {k: dict(n=int(v.sum()), fc_wet=float(since21.loc[v, "fc_wet"].mean()), clim_wet=float(since21.loc[v, "clim_wet"].mean()),
                              fc_rain_mm=float(since21.loc[v, "fc_rain"].mean())) for k, v in g.items()}
    a, b = since21.loc[g["priced"], "fc_wet"].to_numpy(), since21.loc[g["earlier from 2021"], "fc_wet"].to_numpy()
    bs = np.array([a[rng.integers(0, len(a), len(a))].mean() - b[rng.integers(0, len(b), len(b))].mean() for _ in range(10000)])
    out["S4_rain"]["fc_wet_diff"] = dict(mean=float(a.mean() - b.mean()), lo=float(np.percentile(bs, 2.5)), hi=float(np.percentile(bs, 97.5)))
    dr = F[F["drawn"] == 1]
    full = dr["m_legal"] >= D.FULL_BALLS
    isp = dr["match_id"].isin(P["match_id"])
    out["S4_draw_type"] = {"priced": dict(n=int(isp.sum()), full_length=int((full & isp).sum())),
                           "not priced": dict(n=int((~isp).sum()), full_length=int((full & ~isp).sum()))}
    return out


# %% I: information
def info_on(x, label):
    """I1 to I3 on a frame with drawn, res, mod_A, mod_B, mod_d, mkt_d, mkt_two."""
    y = x["drawn"].to_numpy()
    p, mk = x["mod_d"].to_numpy(float), x["mkt_d"].to_numpy(float)
    res = x["res"].to_numpy()
    out = dict(label=label, n=len(x), drawn=int(y.sum()), model_said=float(p.mean()), market_said=float(mk.mean()))
    l3 = lambda a, b, d: scoring.ll3_each(a, b, d, res)
    lm = l3((1 - mk) * x["mkt_two"], (1 - mk) * (1 - x["mkt_two"]), mk)
    lo = l3(x["mod_A"].to_numpy(float), x["mod_B"].to_numpy(float), p)
    out["I1"] = dict(model=float(lo.mean()), market=float(lm.mean()), model_minus_market=iv(lo - lm))
    # the model's sides with the market's draw: how much of the three-way gap is the draw
    lx = l3(*D.with_draw(x["mod_A"], x["mod_B"], mk))
    out["I1_model_with_market_draw"] = dict(loss=float(lx.mean()), minus_model=iv(lx - lo), minus_market=iv(lx - lm))
    (llp, brp), (llm, brm) = D.draw_losses(p, y), D.draw_losses(mk, y)
    base = np.full(len(y), y.mean())
    out["I2"] = dict(model_ll=float(llp.mean()), market_ll=float(llm.mean()), ll_model_minus_market=iv(llp - llm),
                     model_brier=float(brp.mean()), market_brier=float(brm.mean()), brier_model_minus_market=iv(brp - brm),
                     base_rate_ll=float(D.draw_losses(base, y)[0].mean()), base_rate_brier=float(D.draw_losses(base, y)[1].mean()))
    a, b, c = D.draw_stack([p], y), D.draw_stack([mk], y), D.draw_stack([p, mk], y)
    avg = D.draw_losses(D.average_logodds(p, mk), y)[0]
    out["I3"] = dict(model_alone=dict(coef=a["coef"].tolist(), se=a["se"].tolist(), loo=float(a["loo"].mean())),
                     market_alone=dict(coef=b["coef"].tolist(), se=b["se"].tolist(), loo=float(b["loo"].mean())),
                     both=dict(coef=c["coef"].tolist(), se=c["se"].tolist(), loo=float(c["loo"].mean())),
                     p_market_adds=D.lr_p(a, c), p_model_adds=D.lr_p(b, c),
                     loo_both_minus_model=iv(c["loo"] - a["loo"]), loo_both_minus_market=iv(c["loo"] - b["loo"]),
                     loo_market_minus_model=iv(b["loo"] - a["loo"]),
                     average_ll=float(avg.mean()), average_minus_model=iv(avg - llp), average_minus_market=iv(avg - llm))
    r = out["I3"]
    r["market_adds"] = bool(r["p_market_adds"] < 0.05 and r["loo_both_minus_model"]["hi"] < 0)
    r["model_adds"] = bool(r["p_model_adds"] < 0.05 and r["loo_both_minus_market"]["hi"] < 0)
    return out


def information(F, P, P24):
    out = {"close": info_on(P, "close"), "h24": info_on(P24, "h24")}
    gap = np.asarray(scoring.logit(P["mkt_d"]) - scoring.logit(P["mod_d"]), float)
    both = P.merge(P24[["match_id", "mkt_d"]].rename(columns={"mkt_d": "mkt_d24"}), on="match_id", how="left")
    fav = np.maximum(P["mkt_two"], 1 - P["mkt_two"]).to_numpy()
    modfav = scoring.two_way(P["mod_A"].to_numpy(float), P["mod_B"].to_numpy(float))
    out["I4"] = {"gap_mean": iv(gap),
                 "fc_wet": boot_slope(P["fc_wet"], gap), "clim_wet": boot_slope(P["clim_wet"], gap),
                 "fc_minus_clim_wet": boot_slope(P["fc_wet"] - P["clim_wet"], gap),
                 "x_overs": boot_slope(P["x_overs"], gap), "market_favourite": boot_slope(fav, gap),
                 "model_favourite": boot_slope(np.maximum(modfav, 1 - modfav), gap),
                 "move_h24_to_close": boot_slope(np.asarray(scoring.logit(both["mkt_d"].to_numpy(float)) - scoring.logit(both["mkt_d24"].to_numpy(float))), gap),
                 "market_d_on_fc_wet": boot_slope(P["fc_wet"], scoring.logit(P["mkt_d"])),
                 "model_d_on_fc_wet": boot_slope(P["fc_wet"], scoring.logit(P["mod_d"])),
                 "market_d_on_clim_wet": boot_slope(P["clim_wet"], scoring.logit(P["mkt_d"])),
                 "model_d_on_clim_wet": boot_slope(P["clim_wet"], scoring.logit(P["mod_d"])),
                 "market_d_on_x_overs": boot_slope(P["x_overs"], scoring.logit(P["mkt_d"])),
                 "model_d_on_x_overs": boot_slope(P["x_overs"], scoring.logit(P["mod_d"])),
                 "corr_logodds_market_model": float(np.corrcoef(scoring.logit(P["mkt_d"]), scoring.logit(P["mod_d"]))[0, 1])}
    h = P.assign(gap=gap).groupby("country").agg(n=("gap", "size"), gap=("gap", "mean"), model=("mod_d", "mean"), market=("mkt_d", "mean"),
                                                  drawn=("drawn", "mean"), x_overs=("x_overs", "mean"), overs=("overs", "mean"))
    out["I4"]["by_host"] = h.round(3).reset_index().to_dict("records")
    d = P[P["drawn"] == 1]
    out["I5"] = d.assign(date=d["date"].astype(str), overs=(d["m_legal"] / 6).round(0))[
        ["date", "A", "B", "country", "overs", "n_days", "mod_d", "mkt_d", "fc_wet", "clim_wet"]].round(3).to_dict("records")
    L = lambda x: dict(n=len(x), sim_overs=float(x["x_overs"].mean()), real_overs=float(x["overs"].mean()),
                       real_decided=float(x.loc[x["drawn"] == 0, "overs"].mean()), real_within_3_days=float((x["m_legal"] <= 3 * D.DAY_BALLS).mean()),
                       real_within_4_days=float((x["m_legal"] <= 4 * D.DAY_BALLS).mean()), diff=iv(x["x_overs"] - x["overs"]))
    out["I6"] = {"priced": L(P), "all": L(F), "unpriced": L(F[~F["match_id"].isin(P["match_id"])])}
    return out


# %% feeds: what the "closing" draw price rests on (added after review; reported, not a declared test)
def feeds(F, P, prices):
    """Per priced Test: how many odds feeds give the draw price the consensus used, and how old those prices are.
    N1, N3 and I2 again on the Tests with two or more feeds."""
    from models.intl.market import score
    o = score.orient(prices, F)
    o = o[(o["state"] == "close") & o["match_id"].isin(P["match_id"])]
    u = pd.concat([score.usable(g) for _, g in o.groupby("match_id")])
    u = u[u["pD"].notna()]
    a = u.groupby("match_id").agg(n_feeds=("feed", "nunique"), min_age=("age_min", "min"), max_age=("age_min", "max"),
                                  feed_names=("feed", lambda s: "+".join(sorted(set(s))))).reset_index()
    x = P.merge(a, on="match_id", how="left")
    one = x["n_feeds"] == 1
    out = dict(n=len(x), one_feed=int(one.sum()), two_or_more=int((~one).sum()), saw_toss=int(x["toss"].sum()),
               one_feed_by=x.loc[one, "feed_names"].value_counts().to_dict(),
               one_feed_dates=[str(x.loc[one, "date"].min().date()), str(x.loc[one, "date"].max().date())],
               one_feed_age_min=dict(min=float(x.loc[one, "min_age"].min()), median=float(x.loc[one, "min_age"].median()), max=float(x.loc[one, "min_age"].max())),
               freshest_age_all=dict(median=float(x["min_age"].median()), max=float(x["min_age"].max()), over_60=int((x["min_age"] > 60).sum())),
               rows_at_start=int((u["age_min"] == 0).sum()), rows_after_start=int((u["age_min"] < 0).sum()), rows=int(len(u)),
               highest=x.sort_values("mkt_d").tail(3).assign(date=lambda d: d["date"].astype(str))[
                   ["date", "A", "B", "mkt_d", "mod_d", "n_feeds", "drawn", "overs"]].round(3).to_dict("records"))
    for k, m in (("two_or_more", ~one), ("one", one)):
        s = x[m.to_numpy()]
        y, p, mk = s["drawn"].to_numpy(), s["mod_d"].to_numpy(float), s["mkt_d"].to_numpy(float)
        (llp, brp), (llm, brm) = D.draw_losses(p, y), D.draw_losses(mk, y)
        out[k + "_feeds"] = dict(n=len(s), drawn=int(y.sum()), model_said=float(p.sum()), market_said=float(mk.sum()),
                                 N1_model_p=D.pb_pvalue(p, y.sum()), N1_market_p=D.pb_pvalue(mk, y.sum()),
                                 N3_market_minus_model=iv(mk - p), N3_market_higher_share=float((mk > p).mean()),
                                 I2_ll_model_minus_market=iv(llp - llm), I2_brier_model_minus_market=iv(brp - brm))
    return out


# %% run
def diagnose():
    F = D.frame(ENTRY)
    prices = load_prices(None)
    P, P24 = D.priced(F, prices, "close"), D.priced(F, prices, "h24")
    out = dict(entry=ENTRY, tests=len(F), drawn=int(F["drawn"].sum()), said=float(F["p_draw"].mean()),
               noise=noise(F, P), shift=shift(F, P), information=information(F, P, P24), feeds=feeds(F, P, prices))
    return out


def main(argv):
    what = argv[0] if argv else "diagnose"
    doc = json.loads(OUT.read_text()) if OUT.exists() else {}
    if what in ("diagnose", "all"):
        doc["diagnosis"] = diagnose()
    if what in ("fixes", "all"):
        from models.intl.market import draw_fix
        doc["fixes"] = draw_fix.run(ENTRY)
    OUT.write_text(json.dumps(doc, indent=1, default=float))
    print(json.dumps(doc[{"diagnose": "diagnosis", "fixes": "fixes"}.get(what, "diagnosis")], indent=1, default=float))


if __name__ == "__main__":
    main(sys.argv[1:])
