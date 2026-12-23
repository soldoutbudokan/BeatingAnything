"""Comparison table for model variants against Elo and a coin, on every held-out Test of the folds.

    python -m models.intl.backtest report baseline [other_variant other_variant:simname ...] [--market PATH] [--detail]

An entry is "variant" (simulation "base") or "variant:simname". Only matches every entry simulated are scored.
"""
# %% imports
import numpy as np
import pandas as pd

from models.intl.backtest import elo as elo_mod
from models.intl.backtest import folds, market, scoring, simulate

pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 40)


# %% frame
def parse(entry):
    v, _, s = entry.partition(":")
    return v, s or "base"


def frame(entries, fold_list=None, base=None, toss=False, market_path=None, elo=None):
    """One row per held-out match: facts, each entry's p_A/p_B/p_draw as <entry>_A/_B/_draw, Elo, market. elo: the benchmark's table, if not the
    one of the folds in use."""
    pre = "q" if toss else "p"
    d = None
    for e in entries:
        v, s = parse(e)
        x = simulate.load_sims(v, s, fold_list, base)
        x = x.rename(columns={f"{pre}_A": f"{e}_A", f"{pre}_B": f"{e}_B", f"{pre}_draw": f"{e}_draw"})
        x = x.rename(columns={c: f"{e}|{c}" for c in x.columns if c.startswith(("x_", "sd_t1", "q0", "q2", "q5", "q7", "q9"))})
        keep = [c for c in x.columns if c.startswith(e)]
        d = x.drop(columns=[c for c in x.columns if c.startswith(("p_", "q_"))]) if d is None else d.merge(x[["match_id"] + keep], on="match_id")
    el = elo_mod.load() if elo is None else elo
    el = el.assign(match_id=el["match_id"].astype(str))
    d = d.merge(el[["match_id", "elo_A", "elo_cut_A"]], on="match_id", how="left")
    if d["elo_A"].isna().any():
        raise RuntimeError("a held-out match has no Elo forecast")
    if d["elo_cut_A"].isna().any():
        raise RuntimeError(f"{int(d['elo_cut_A'].isna().sum())} held-out matches have no Elo frozen at their fold's cut-off: this table was built for other folds")
    if market_path:
        d = d.merge(market.wide(market.load(market_path), d), on="match_id", how="left")
    return d.sort_values("date").reset_index(drop=True)


def forecasters(d, entries):
    """name -> (two-way P(A wins | decided), three-way (pa, pb, pdraw) or None)."""
    out = {e: (scoring.two_way(d[f"{e}_A"], d[f"{e}_B"]), (d[f"{e}_A"].to_numpy(), d[f"{e}_B"].to_numpy(), d[f"{e}_draw"].to_numpy()))
           for e in entries}
    out["Elo"] = (d["elo_A"].to_numpy(), None)
    out["Elo frozen at cut-off"] = (d["elo_cut_A"].to_numpy(), None)
    for s in market.sources(d):
        a, b = d[f"mkt_{s}_A"].to_numpy(), d[f"mkt_{s}_B"].to_numpy()
        dr = d.get(f"mkt_{s}_draw")
        out[f"market {s}"] = (scoring.two_way(a, b), (a, b, dr.to_numpy()) if dr is not None else None)
    out["coin"] = (np.full(len(d), 0.5), None)
    return out


# %% table
def table(d, fc, ref="Elo", n_boot=10000):
    res = d["res"].to_numpy()
    k = np.isin(res, ["A", "B"])
    y = (res[k] == "A").astype(float)
    g = d["fold"].to_numpy()[k]
    home = d["home"].to_numpy() == "A"
    ref_loss = scoring.ll2_each(fc[ref][0][k], y)
    rows = []
    for name, (p2, p3) in fc.items():
        p = p2[k]
        ok = ~np.isnan(p)
        if not ok.any():
            continue
        r = dict(forecaster=name, matches=int((~np.isnan(p2)).sum()), decided=int(ok.sum()), ll2=scoring.ll2(p[ok], y[ok]),
                 brier=scoring.brier2(p[ok], y[ok]))
        if name != "coin":
            r["fav_said"], r["fav_won"] = (100 * v for v in scoring.favourite(p[ok], y[ok]))
            r["scale"], _ = scoring.temper(p[ok], y[ok])
            lofo, _ = scoring.temper_lofo(p[ok], y[ok], g[ok])
            r["ll2_scaled_lofo"] = float(lofo.mean()) if not np.isnan(lofo).any() else np.nan
        pa, pb, pdr = p3 if p3 is not None else (None, None, None)
        m3 = (~np.isnan(pa) & ~np.isnan(pdr)) if p3 is not None else np.zeros(len(res), bool)
        if m3.any():
            r["ll3"] = float(scoring.ll3_each(pa[m3], pb[m3], pdr[m3], res[m3]).mean())
            r["brier3"] = scoring.brier3(pa[m3], pb[m3], pdr[m3], res[m3])
            h = home & m3
            if h.any():
                r["home_said"], r["home_won"] = 100 * np.mean(pa[h]), 100 * np.mean(res[h] == "A")
            r["draw_said"], r["draw_was"] = 100 * np.mean(pdr[m3]), 100 * np.mean(res[m3] == "draw")
        if name != ref and ok.all():
            b = scoring.paired_bootstrap(scoring.ll2_each(p, y), ref_loss, n=n_boot)
            r[f"vs_{ref}"] = f"{b['diff']:+.3f} [{b['lo']:+.3f}, {b['hi']:+.3f}]"
        rows.append(r)
    cols = ["forecaster", "matches", "decided", "ll2", "ll2_scaled_lofo", "scale", "brier", "ll3", "brier3", "fav_said", "fav_won",
            "home_said", "home_won", "draw_said", "draw_was", f"vs_{ref}"]
    t = pd.DataFrame(rows)
    return t[[c for c in cols if c in t]]


def detail(d, entry):
    """Calibration, stacking against Elo, first-innings totals, by-team and per-ball checks for one entry."""
    res = d["res"].to_numpy()
    k = np.isin(res, ["A", "B"])
    y = (res[k] == "A").astype(float)
    g = d["fold"].to_numpy()[k]
    p = scoring.two_way(d[f"{entry}_A"], d[f"{entry}_B"])[k]
    e = d["elo_A"].to_numpy()[k]
    print(f"\n== {entry}: favourites by quoted chance (model | Elo)")
    print(scoring.calibration_table(p, y).merge(scoring.calibration_table(e, y), on="bin", suffixes=("", "_elo")).round(3).to_string(index=False))
    print(f"\n== {entry}: stacking with Elo on log-odds, scored leave one fold out")
    for name, cols, const in (("model", [p], False), ("Elo", [e], False), ("model + Elo", [p, e], False), ("const + model + Elo", [p, e], True)):
        s = scoring.stack(cols, y, g, const)
        print(f"  {name:20s} coef {np.round(s['coef'], 2)} se {np.round(s['se'], 2)}  in-sample {s['ll']:.4f}  leave-fold-out {s['lofo'].mean():.4f}")
    t = d.rename(columns={c: c.split("|", 1)[1] for c in d.columns if c.startswith(f"{entry}|")})
    print(f"\n== {entry}: first-innings totals (forecast minus actual)")
    print({a: round(b, 3) for a, b in scoring.totals_table(t).items()})
    print(f"\n== {entry}: by team (three-way win chance)")
    bt = scoring.by_team(d, d[f"{entry}_A"], d[f"{entry}_B"])
    print(bt.round(2).to_string(index=False))
    v, _ = parse(entry)
    rows = []
    for f in folds.FOLDS:
        p_ = folds.fold_dir(v, f) / "resid.parquet"
        if p_.exists():
            r = pd.read_parquet(p_, columns=["ll", "xr", "runs_total", "xw", "w"])
            rows.append(dict(fold=f, balls=len(r), ball_ll=r["ll"].mean(), runs_exp_act=r.xr.sum() / r.runs_total.sum(), wkts_exp_act=r.xw.sum() / r.w.sum()))
    if rows:
        b = pd.DataFrame(rows)
        print(f"\n== {v}: per-ball held-out log loss by fold (sanity check); all balls {np.average(b.ball_ll, weights=b.balls):.5f}")
        print(b.round(5).to_string(index=False))


def main(entries, fold_list=None, market_path=None, show_detail=False, toss=False):
    d = frame(entries, fold_list, toss=toss, market_path=market_path)
    fc = forecasters(d, entries)
    k = np.isin(d["res"], ["A", "B"])
    print(f"{len(d)} held-out Tests ({d['date'].min().date()} to {d['date'].max().date()}), {int(k.sum())} decided; "
          f"{'toss known' if toss else 'pre-toss'} simulations; ll2 = two-way log loss, vs_Elo = mean ll2 difference [95% paired bootstrap]")
    print(table(d, fc).round(3).to_string(index=False))
    srcs = market.sources(d)
    for s in srcs:
        m = d[f"mkt_{s}_A"].notna().to_numpy()
        if m.sum() >= 5:
            print(f"\n-- on the {int(m.sum())} matches with a {s} price")
            sub = d[m].reset_index(drop=True)
            print(table(sub, forecasters(sub, entries), ref=f"market {s}").round(3).to_string(index=False))
    if show_detail:
        for e in entries:
            detail(d, e)
    return d
