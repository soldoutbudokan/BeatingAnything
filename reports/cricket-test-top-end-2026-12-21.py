"""Numbers for reports/cricket-test-top-end-2026-12-21.md: why Test favourites given 90% or more won about 80% on the
sixteen walk-forward folds, and the three candidate fixes declared in
reports/cricket-test-top-end-declaration-2026-12-21.md.

    BACKTEST_FOLDS=ext python reports/cricket-test-top-end-2026-12-21.py

Reads data/backtest/test/forecasts_ext.csv (tracked). The first-innings part of the diagnosis, the Elo history and
candidate 3 also read the backtest cache (data/processed/intl/backtest/); they are left out when it is absent.
Candidate 3 needs the simulations te_k2 and te_k4 (see models/intl/uncertainty/topend.py); with the cache present
their per-Test chances are written to reports/cricket-test-top-end-2026-12-21-shocks.csv, and without it the
declared comparison of candidate 3 is rebuilt from that file. Writes reports/cricket-test-top-end-2026-12-21.json.

A parameter is fitted on Tests of earlier folds that started at least GAP before the cut-off, so that a Test which
began in the last days of June or December and finished after the cut-off is not used. The figures without the gap
(the rule as first run) are kept beside it under "as_first_run".
"""
# %% imports
import json
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl.backtest import folds, scoring
from models.intl.uncertainty import topend

ROOT = Path(__file__).resolve().parents[1]
N_BOOT = 10000
ORDER = list(folds.EARLY) + folds.STANDARD
CUTS = {f: folds.cut_of(f) for f in ORDER}
ENDS = {f: folds.window(f)[1] for f in ORDER}
GAP = pd.Timedelta(days=5)   # a Test lasts at most five days: start + GAP <= cut-off means it had finished
SHOCK_CSV = Path(__file__).with_name(Path(__file__).stem + "-shocks.csv")


# %% helpers
def rnd(x, d=4):
    if isinstance(x, dict):
        return {str(k): rnd(v, d) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [rnd(v, d) for v in x]
    if isinstance(x, (float, np.floating)):
        return None if not np.isfinite(x) else round(float(x), d)
    if isinstance(x, (np.integer, np.bool_)):
        return x.item()
    return x


def logit(p):
    return scoring.logit(p)


def expit(z):
    return 1 / (1 + np.exp(-z))


def diff(a, b, groups=None):
    r = scoring.paired_bootstrap(a, b, n=N_BOOT, groups=groups)
    return dict(diff=r["diff"], lo=r["lo"], hi=r["hi"], n=int(len(a)))


def top_bin(p, y, lo=0.9, hi=1.01):
    """Favourites with a chance in [lo, hi): n, said, won, binomial z."""
    fav, won = np.maximum(p, 1 - p), np.where(p >= 0.5, y, 1 - y)
    k = (fav >= lo) & (fav < hi)
    if not k.any():
        return dict(n=0)
    z = (won[k] - fav[k]).sum() / np.sqrt((fav[k] * (1 - fav[k])).sum())
    return dict(n=int(k.sum()), said=float(fav[k].mean()), won=float(won[k].mean()), lost=int((1 - won[k]).sum()),
                expected_lost=float((1 - fav[k]).sum()), z=float(z))


def cluster_z(p, y, groups, lo=0.9):
    """z of (won - said) for favourites at or above lo, with each group's residuals summed first."""
    fav, won = np.maximum(p, 1 - p), np.where(p >= 0.5, y, 1 - y)
    k = fav >= lo
    s = pd.Series((won - fav)[k]).groupby(np.asarray(groups)[k]).sum()
    return dict(groups=int(len(s)), z=float(s.sum() / np.sqrt((s ** 2).sum())))


# %% data
def load():
    d = pd.read_csv(ROOT / "data" / "backtest" / "test" / "forecasts_ext.csv", parse_dates=["date"])
    d["dec"] = d["res"].isin(["A", "B"])
    d["y"] = (d["res"] == "A").astype(float)
    d["model"] = scoring.two_way(d["model_pA"], d["model_pB"])
    d["blend"] = scoring.two_way(d["blend_pA"], d["blend_pB"])
    d["series"] = [f"{min(a, b)}|{max(a, b)}|{f}" for a, b, f in zip(d["A"], d["B"], d["fold"])]
    return d


def sims(name):
    """Per-match simulations of the adopted build under a simulation name, or None when the cache lacks them."""
    ps = [folds.fold_dir("adopted", f) / f"sim_{name}.parquet" for f in ORDER]
    if not all(p.exists() for p in ps):
        return None
    s = pd.concat([pd.read_parquet(p) for p in ps], ignore_index=True)
    s["match_id"] = s["match_id"].astype(int)
    return s.drop_duplicates("match_id")


# %% diagnosis
def diagnosis(d):
    x = d[d["dec"]].reset_index(drop=True)
    y, out = x["y"].to_numpy(), {}
    cols = {"model": "model", "blend": "blend", "elo_frozen": "elo_cut", "elo_live": "elo"}
    for name, c in cols.items():
        p = x[c].to_numpy()
        fav, favA = np.maximum(p, 1 - p), p >= 0.5
        won = np.where(favA, y, 1 - y)
        fav_home = np.where(x["home"].isna(), "neutral", np.where(favA, "home", "away"))   # A is the home side
        dog = np.where(favA, x["B"], x["A"])
        r = {"top": top_bin(p, y), "cluster": cluster_z(p, y, x["series"]), "bin_80_90": top_bin(p, y, 0.8, 0.9)}
        k9, k8 = fav >= 0.9, fav >= 0.8
        r["top_by_place"] = {h: dict(n=int((k9 & (fav_home == h)).sum()), said=float(fav[k9 & (fav_home == h)].mean()),
                                     won=float(won[k9 & (fav_home == h)].mean())) for h in ("home", "away") if (k9 & (fav_home == h)).any()}
        r["p80_by_place"] = {h: dict(n=int((k8 & (fav_home == h)).sum()), said=float(fav[k8 & (fav_home == h)].mean()),
                                     won=float(won[k8 & (fav_home == h)].mean())) for h in ("home", "away") if (k8 & (fav_home == h)).any()}
        r["p80_by_underdog"] = {t: dict(n=int((k8 & (dog == t)).sum()), lost=int((1 - won[k8 & (dog == t)]).sum()),
                                        expected_lost=float((1 - fav[k8 & (dog == t)]).sum())) for t in sorted(set(dog[k8]))}
        nb = k9 & (dog != "Bangladesh")
        r["top_without_bangladesh"] = dict(n=int(nb.sum()), said=float(fav[nb].mean()), won=float(won[nb].mean()),
                                           lost=int((1 - won[nb]).sum()), expected_lost=float((1 - fav[nb]).sum()))
        r["lost"] = [dict(date=str(a.date()), fav=f, dog=g, said=float(s)) for a, f, g, s in
                     zip(x["date"][k9 & (won == 0)], np.where(favA, x["A"], x["B"])[k9 & (won == 0)], dog[k9 & (won == 0)], fav[k9 & (won == 0)])]
        out[name] = r
    # sides away from home: wins against the simulator's and Elo's expectation
    away = {}
    for t in sorted(set(x["B"])):
        k = (x["B"] == t) & x["home"].notna()
        if k.sum() >= 5:
            pm, pe, w = 1 - x["model"][k], 1 - x["elo_cut"][k], 1 - y[k]
            away[t] = dict(n=int(k.sum()), wins=int(w.sum()), model=float(pm.sum()), elo=float(pe.sum()),
                           z_model=float((w.sum() - pm.sum()) / np.sqrt((pm * (1 - pm)).sum())))
    out["away_sides"] = away
    return out


def diag_totals(d, s):
    """First-innings totals at the top end: is the weak side underrated, or the spread too small?"""
    x = d[d["dec"]].merge(s[["match_id", "t1A", "t1B", "x_t1A", "x_t1B", "sd_t1A", "sd_t1B"]], on="match_id")
    favA = x["model"] >= 0.5
    fav = np.maximum(x["model"], 1 - x["model"])
    f = lambda a, b: np.where(favA, x[a], x[b])
    out = {}
    for lo in (0.8, 0.9):
        k = (fav >= lo).to_numpy()
        zd = ((f("t1B", "t1A") - f("x_t1B", "x_t1A")) / f("sd_t1B", "sd_t1A"))[k]
        zf = ((f("t1A", "t1B") - f("x_t1A", "x_t1B")) / f("sd_t1A", "sd_t1B"))[k]
        gap = (f("t1A", "t1B") - f("t1B", "t1A"))[k]
        xgap = (f("x_t1A", "x_t1B") - f("x_t1B", "x_t1A"))[k]
        out[f"fav_{int(100 * lo)}"] = dict(
            n=int(k.sum()), underdog_actual=float(f("t1B", "t1A")[k].mean()), underdog_expected=float(f("x_t1B", "x_t1A")[k].mean()),
            underdog_z_mean=float(zd.mean()), underdog_z_sd=float(zd.std(ddof=1)),
            favourite_actual=float(f("t1A", "t1B")[k].mean()), favourite_expected=float(f("x_t1A", "x_t1B")[k].mean()),
            favourite_z_mean=float(zf.mean()), favourite_z_sd=float(zf.std(ddof=1)),
            gap_actual=float(gap.mean()), gap_expected=float(xgap.mean()), gap_resid_sd=float((gap - xgap).std(ddof=1)),
            gap_sd_if_independent=float(np.sqrt((x["sd_t1A"] ** 2 + x["sd_t1B"] ** 2)[k].mean())))
    return out


def diag_elo():
    """Elo's own top end before the folds, and its home bonus on the folds (in sample: a description, not a test)."""
    from models.intl.backtest import elo
    p = folds.BASE / "elo_ext.parquet"
    if not p.exists():
        return None
    e = pd.read_parquet(p)
    e = e[e["sA"] != 0.5]
    fav, won = np.maximum(e["elo_A"], 1 - e["elo_A"]), (e["elo_A"] >= 0.5) == (e["sA"] == 1)
    out = {"K": float(e["K"].iloc[0]), "H": float(e["H"].iloc[0]), "bins": {}}
    for era, k in (("2002-18", e["date"] < "2019-01-01"), ("2019-26", e["date"] >= "2019-01-01")):
        out["bins"][era] = {f"{int(100 * lo)}-{int(100 * min(hi, 1))}": dict(n=int((k & (fav >= lo) & (fav < hi)).sum()),
                                                                         said=float(fav[k & (fav >= lo) & (fav < hi)].mean()),
                                                                         won=float(won[k & (fav >= lo) & (fav < hi)].mean()))
                            for lo, hi in ((0.8, 0.9), (0.9, 1.01))}
    m = elo.matches()
    y, has_home = m["sA"].to_numpy(), m["home"].notna().to_numpy()
    win = (m["result"] == "win").to_numpy()
    pre, post = win & (m["date"] >= "2008-01-01").to_numpy() & (m["date"] < "2019-01-01").to_numpy(), win & (m["date"] >= "2019-01-01").to_numpy()
    out["home_bonus"] = {}
    each = {}
    for H in (0, 40, 80, 120, 160):
        ex, _ = elo.run(m, out["K"], H, 0.0, True)
        each[H] = scoring.ll2_each(ex, y)
        out["home_bonus"][H] = dict(ll_2008_18=float(scoring.ll2(ex[pre], y[pre])), ll_2019_26=float(scoring.ll2(ex[post], y[post])),
                                    home_said_2019_26=float(ex[post & has_home].mean()), home_won_2019_26=float(y[post & has_home].mean()))
    # paired intervals, each bonus minus the 120 in use (still in sample: the bonus is not fitted on earlier data)
    out["home_bonus_vs_120"] = {H: dict(d_2008_18=diff(each[H][pre], each[120][pre]), d_2019_26=diff(each[H][post], each[120][post]))
                                for H in each if H != 120}
    w = m[win & has_home]
    out["home_win_share"] = {lab: dict(n=int(k.sum()), won=float(w["sA"][k].mean())) for lab, k in
                             (("2002-12", w["date"] < "2013"), ("2013-18", (w["date"] >= "2013") & (w["date"] < "2019")),
                              ("2019-22", (w["date"] >= "2019") & (w["date"] < "2023")), ("2023-26", w["date"] >= "2023"))}
    return out


def diag_market(d):
    """The closing price (median over sources, two-way) on the decided Tests where a forecaster's favourite had 80%."""
    f = ROOT / "data" / "markets" / "test" / "prices.csv.gz"
    if not f.exists():
        return None
    p = pd.read_csv(f)
    p = p[p["state"] == "close"].copy()
    p["two"] = p["p_team1_two_way"].fillna(p["p_team1_half"])
    c = p.groupby(["match_id", "team1"])["two"].median().reset_index()
    x = d[d["dec"]].merge(c, on="match_id")
    x["market"] = np.where(x["team1"] == x["A"], x["two"], 1 - x["two"])
    y, out = x["y"].to_numpy(), {"priced_decided": int(len(x))}
    for name, col in (("model", "model"), ("blend", "blend"), ("elo_frozen", "elo_cut"), ("market", "market")):
        out[name] = top_bin(x[col].to_numpy(), y, 0.8)
    k = np.maximum(x["blend"], 1 - x["blend"]) >= 0.8
    out["tests"] = [dict(date=str(r.date.date()), A=r.A, B=r.B, res=r.res, model=float(r.model), blend=float(r.blend),
                         elo_frozen=float(r.elo_cut), market=float(r.market)) for r in x[k].itertuples()]
    return out


# %% candidates
def three_way(d, t2, pdraw=None, psum=None):
    """Three-way loss per Test when the two sides share (1 - draw) in the two-way proportion t2."""
    pdraw = d["model_pD"].to_numpy() if pdraw is None else pdraw
    s = (d["model_pA"] + d["model_pB"]).to_numpy() if psum is None else psum
    return scoring.ll3_each(s * t2, s * (1 - t2), pdraw, d["res"].to_numpy())


def judge(d, base2, new2, base3, new3, par):
    """The declared comparison and the figures reported beside it. base2/new2: two-way chances over all Tests."""
    k = d["dec"].to_numpy()
    y, fold, series = d["y"].to_numpy()[k], d["fold"].to_numpy()[k], d["series"].to_numpy()[k]
    a, b = topend.ll2_each(new2[k], y), topend.ll2_each(base2[k], y)
    fitted = np.isin(fold, [f for f in ORDER if par[f] is not None and len(topend.earlier(f, ORDER, CUTS, ENDS)) >= 3])
    early = np.isin(fold, list(folds.EARLY))
    r = {"two_way": diff(a, b), "three_way": diff(new3, base3), "two_way_series": diff(a, b, groups=series),
         "two_way_fitted_folds": diff(a[fitted], b[fitted]), "two_way_2019_22": diff(a[early], b[early]),
         "two_way_2023_26": diff(a[~early], b[~early]), "ll2": float(a.mean()), "ll2_base": float(b.mean()),
         "ll3": float(new3.mean()), "ll3_base": float(base3.mean()), "changed": int((np.abs(new2[k] - base2[k]) > 1e-9).sum()),
         "top": top_bin(new2[k], y), "top_base": top_bin(base2[k], y), "p80": top_bin(new2[k], y, 0.8), "p80_base": top_bin(base2[k], y, 0.8),
         "parameter": par}
    r["pass"] = bool(r["two_way"]["hi"] < 0 and not r["three_way"]["lo"] > 0)
    return r


def brief(r):
    return {c: r[c] for c in ("two_way", "three_way", "two_way_series", "ll2", "ll3", "parameter", "pass")}


def dropped_by_gap(d):
    """Decided Tests of earlier folds that the gap keeps out of the next fold's fit."""
    x = d[d["dec"]]
    k = np.zeros(len(x), bool)
    for f in ORDER:
        k |= topend.train_mask(f, x["fold"].to_numpy(), ORDER, CUTS, ENDS) & ~topend.train_mask(
            f, x["fold"].to_numpy(), ORDER, CUTS, ENDS, x["date"].to_numpy(), GAP)
    return [dict(date=str(r.date.date()), A=r.A, B=r.B, fold=r.fold) for r in x[k].itertuples()]


def transform_candidate(d, col, fn, grid, gap=GAP, first_run=True):
    """Candidates 1 and 2 on one forecaster's two-way chance. gap=None: the rule as first run (no gap)."""
    k = d["dec"].to_numpy()
    base2 = d[col].to_numpy()
    start = None if gap is None else d["date"].to_numpy()[k]
    adj, par = topend.walk_forward(fn, grid, 1.0, base2[k], d["y"].to_numpy()[k], d["fold"].to_numpy()[k], ORDER, CUTS, ENDS,
                                   start, gap)
    new2 = base2.copy()
    for f in ORDER:   # undecided Tests of a fold get the same parameter (for the three-way score)
        m = (d["fold"] == f).to_numpy()
        new2[m] = fn(base2[m], par[f])
    assert np.allclose(new2[k], adj)
    out = judge(d, base2, new2, three_way(d, base2), three_way(d, new2), par)
    # hindsight: the best single value on all sixteen folds (in sample, not a result)
    y = d["y"].to_numpy()[k]
    loss = [float(topend.ll2_each(fn(base2[k], g), y).mean()) for g in grid]
    out["in_sample"] = dict(best=grid[int(np.argmin(loss))], ll2=min(loss))
    if gap is not None and first_run:
        out["as_first_run"] = brief(transform_candidate(d, col, fn, grid, gap=None))
    return out


PCOLS = ["p_A", "p_B", "p_draw"]


def shock_sims(d):
    """{k: per-Test simulation rows in the order of d}. From the cache when it holds all three simulations (the
    chances are then also written to SHOCK_CSV); otherwise the chances alone from SHOCK_CSV; otherwise None."""
    S = {1.0: sims("lofo16"), 2.0: sims("te_k2"), 4.0: sims("te_k4")}
    if all(v is not None for v in S.values()):
        cols = {}
        for kk, s in S.items():
            m = d[["match_id"]].merge(s, on="match_id", how="left")
            assert m["p_A"].notna().all(), f"k={kk}: a Test has no simulation"
            cols[kk] = m
        pd.concat([c[["match_id"] + PCOLS].assign(k=kk) for kk, c in cols.items()])[["match_id", "k"] + PCOLS].to_csv(SHOCK_CSV, index=False)
        return cols
    if not SHOCK_CSV.exists():
        return None
    t = pd.read_csv(SHOCK_CSV)
    cols = {float(kk): d[["match_id"]].merge(g, on="match_id", how="left") for kk, g in t.groupby("k")}
    assert all(c["p_A"].notna().all() for c in cols.values())
    return cols


def shock_candidate(d, gap=GAP, cols=None):
    """Candidate 3: simulations with the match and side shock variances times k; k per fold from earlier folds."""
    cols = shock_sims(d) if cols is None else cols
    if cols is None:
        return None
    if not np.allclose(scoring.two_way(cols[1.0]["p_A"], cols[1.0]["p_B"]), d["model"], atol=2e-4):
        raise RuntimeError("the cached lofo16 simulations are not the ones in forecasts_ext.csv")
    k = d["dec"].to_numpy()
    y, fold = d["y"].to_numpy()[k], d["fold"].to_numpy()[k]
    M = {kk: scoring.two_way(c["p_A"], c["p_B"]) for kk, c in cols.items()}
    _, par = topend.walk_forward_pick({kk: v[k] for kk, v in M.items()}, y, fold, ORDER, CUTS, ENDS,
                                      start=None if gap is None else d["date"].to_numpy()[k], gap=gap)
    pick = d["fold"].map(par).to_numpy()
    take = lambda c: np.select([pick == kk for kk in cols], [np.asarray(cols[kk][c], float) for kk in cols])
    m2 = np.select([pick == kk for kk in cols], [M[kk] for kk in cols])
    pd_, ps = take("p_draw"), take("p_A") + take("p_B")
    blend = lambda m: expit(0.5 * logit(m) + 0.5 * logit(d["elo_cut"].to_numpy()))
    out = {"grid": sorted(cols), "blend": judge(d, d["blend"].to_numpy(), blend(m2), three_way(d, d["blend"].to_numpy()), three_way(d, blend(m2), pd_, ps), par),
           "model": judge(d, d["model"].to_numpy(), m2, three_way(d, d["model"].to_numpy()), three_way(d, m2, pd_, ps), par), "fixed": {}}
    if gap is None:
        return out
    first = shock_candidate(d, gap=None, cols=cols)
    out["blend"]["as_first_run"], out["model"]["as_first_run"] = brief(first["blend"]), brief(first["model"])
    dr = (d["res"] == "draw").to_numpy()
    each = {}
    for kk, c in cols.items():   # each k on every fold: what the shocks do (not a declared comparison)
        b2 = blend(M[kk])
        each[kk] = (topend.ll2_each(M[kk][k], y), topend.ll2_each(b2[k], y), three_way(d, b2, c["p_draw"].to_numpy(), (c["p_A"] + c["p_B"]).to_numpy()))
        r = dict(model_ll2=float(each[kk][0].mean()), blend_ll2=float(each[kk][1].mean()), blend_ll3=float(each[kk][2].mean()),
                 model_top=top_bin(M[kk][k], y), blend_top=top_bin(b2[k], y), fav_said=float(np.maximum(M[kk][k], 1 - M[kk][k]).mean()),
                 draw_said=float(c["p_draw"].mean()), draw_was=float(dr.mean()))
        if kk != 1.0:   # paired intervals against the published simulation (k = 1)
            r.update(model_ll2_vs_k1=diff(each[kk][0], each[1.0][0]), blend_ll2_vs_k1=diff(each[kk][1], each[1.0][1]),
                     blend_ll3_vs_k1=diff(each[kk][2], each[1.0][2]))
        if "x_overs" in c:   # first-innings ranges and overs need the cache
            t = scoring.totals_table(c)
            r.update(t1_in90=t.get("in_90"), t1_in50=t.get("in_50"), t1_bias=t.get("bias"), overs_sim=float(c["x_overs"].mean()),
                     overs_act=float(c["overs"].mean()))
        out["fixed"][kk] = r
    return out


# %% run
def main():
    d = load()
    out = {"matches": int(len(d)), "decided": int(d["dec"].sum()), "first": str(d["date"].min().date()), "last": str(d["date"].max().date()),
           "diagnosis": diagnosis(d)}
    s = sims("lofo16")
    if s is not None:
        out["diagnosis"]["first_innings"] = diag_totals(d, s)
        out["diagnosis"]["elo"] = diag_elo()
    out["diagnosis"]["market"] = diag_market(d)
    out["cap"] = {c: transform_candidate(d, c, topend.cap, topend.CAP_GRID) for c in ("blend", "model")}
    out["shrink"] = {c: transform_candidate(d, c, topend.shrink, topend.SHRINK_GRID) for c in ("blend", "model")}
    out["gap_days"] = GAP.days
    out["dropped_by_gap"] = dropped_by_gap(d)
    out["shock"] = shock_candidate(d)
    p = Path(__file__).with_suffix(".json")
    p.write_text(json.dumps(rnd(out), indent=1))
    f = lambda r: f"{r['diff']:+.4f} [{r['lo']:+.4f}, {r['hi']:+.4f}]"
    for name in ("cap", "shrink", "shock"):
        if not out[name]:
            print(name, "not run")
            continue
        for c in ("blend", "model"):
            r = out[name][c]
            print(f"{name:6s} {c:5s} two-way {f(r['two_way'])} three-way {f(r['three_way'])} series {f(r['two_way_series'])} "
                  f"changed {r['changed']} pass {r['pass']}")
            w = r["as_first_run"]
            print(f"        without the gap: two-way {f(w['two_way'])} three-way {f(w['three_way'])} pass {w['pass']}")
            print("        parameter by fold:", " ".join(f"{v:g}" for v in w["parameter"].values()))
            print("        parameter by fold:", " ".join(f"{v:g}" for v in r["parameter"].values()))
    print("wrote", p.name)


if __name__ == "__main__":
    main()
