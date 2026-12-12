"""Compare backtest simulations with weather-based overs available against the adopted build (test D1).

    python -m models.intl.weather.simreport adopted:lofo adopted:wx_clim adopted:wx_obs

The first entry is the reference. Two-way and three-way log loss with 95% paired bootstrap intervals over matches,
draw calibration overall, by quarter of the reference's quoted draw chance and by host country, and simulated
against real match length (overs, runs).
"""
# %% imports
import sys

import numpy as np
import pandas as pd

from models.intl.backtest import report, scoring

pd.set_option("display.width", 220)


# %% tables
def losses(d, e):
    res = d["res"].to_numpy()
    k = np.isin(res, ["A", "B"])
    p2 = scoring.two_way(d[f"{e}_A"], d[f"{e}_B"])
    l2 = np.full(len(d), np.nan)
    l2[k] = scoring.ll2_each(p2[k], (res[k] == "A").astype(float))
    l3 = scoring.ll3_each(d[f"{e}_A"].to_numpy(), d[f"{e}_B"].to_numpy(), d[f"{e}_draw"].to_numpy(), res)
    dr = (res == "draw").astype(float)
    pdw = np.clip(d[f"{e}_draw"].to_numpy(), 1e-4, 1 - 1e-4)
    ld = -(dr * np.log(pdw) + (1 - dr) * np.log(1 - pdw))
    return l2, l3, ld, k


def compare(entries, n_boot=10000):
    d = report.frame(entries)
    ref = entries[0]
    L = {e: losses(d, e) for e in entries}
    rows = []
    for e in entries:
        l2, l3, ld, k = L[e]
        r = {"entry": e, "matches": len(d), "decided": int(k.sum()), "ll2": np.nanmean(l2), "ll3": l3.mean(), "draw_ll": ld.mean(),
             "draw_said": 100 * d[f"{e}_draw"].mean(), "draw_was": 100 * (d["res"] == "draw").mean(),
             "overs_sim": d[f"{e}|x_overs"].mean(), "overs_real": d["overs"].mean(), "runs_sim": d[f"{e}|x_runs"].mean(),
             "runs_real": d["runs"].mean()}
        if e != ref:
            for nm, j in (("ll2", 0), ("ll3", 1), ("draw_ll", 2)):
                a, b = L[e][j], L[ref][j]
                m = ~np.isnan(a) & ~np.isnan(b)
                bs = scoring.paired_bootstrap(a[m], b[m], n=n_boot)
                r[f"d_{nm}"] = f"{bs['diff']:+.4f} [{bs['lo']:+.4f}, {bs['hi']:+.4f}]"
        rows.append(r)
    return d, pd.DataFrame(rows)


def draw_calibration(d, entries):
    ref = entries[0]
    q = pd.qcut(d[f"{ref}_draw"].rank(method="first"), 4, labels=["Q1", "Q2", "Q3", "Q4"])
    out = []
    for e in entries:
        x = d.assign(q=q, p=d[f"{e}_draw"], y=(d["res"] == "draw").astype(float))
        t = x.groupby("q", observed=True).agg(n=("y", "size"), said=("p", "mean"), was=("y", "mean"))
        t["entry"] = e
        out.append(t.reset_index())
    return pd.concat(out).pivot_table(index="q", columns="entry", values=["said", "was"]).mul(100).round(1)


def by_country(d, entries):
    out = []
    for e in entries:
        x = d.assign(p=d[f"{e}_draw"], y=(d["res"] == "draw").astype(float), ov=d[f"{e}|x_overs"])
        t = x.groupby("country").agg(n=("y", "size"), said=("p", "mean"), was=("y", "mean"), overs_sim=("ov", "mean"),
                                     overs_real=("overs", "mean"))
        t["entry"] = e
        out.append(t.reset_index())
    t = pd.concat(out)
    w = t.pivot_table(index="country", columns="entry", values=["said", "overs_sim"])
    w[("was", "")] = t.groupby("country")["was"].first()
    w[("n", "")] = t.groupby("country")["n"].first()
    w[("overs_real", "")] = t.groupby("country")["overs_real"].first()
    return w.round(3)


def main(entries):
    d, t = compare(entries)
    print(f"{len(d)} held-out Tests, {int(np.isin(d['res'], ['A', 'B']).sum())} decided, pre-toss; differences against {entries[0]}")
    print(t.round(4).to_string(index=False))
    print("\nDraws by quarter of the reference's quoted draw chance (%):")
    print(draw_calibration(d, entries).to_string())
    print("\nBy host country (draw chance said / was, simulated overs):")
    print(by_country(d, entries).to_string())
    return d, t


if __name__ == "__main__":
    main(sys.argv[1:])
