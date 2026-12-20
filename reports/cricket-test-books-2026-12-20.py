"""Numbers for reports/cricket-test-books-2026-12-20.md: the walk-forward on the published eight folds and on
sixteen, the Elo blend, and the per-match forecast table.

    python reports/cricket-test-books-2026-12-20.py std                      (the eight published folds)
    BACKTEST_FOLDS=ext python reports/cricket-test-books-2026-12-20.py ext   (sixteen folds, Elo tuned before 2019)

Reads the backtest cache (data/processed/intl/backtest/, rebuilt by the commands in the report). Writes
reports/cricket-test-books-2026-12-20.<set>.json and data/backtest/test/forecasts_<set>.csv.
"""
# %% imports
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl.backtest import folds, report, scoring

ROOT = Path(__file__).resolve().parents[1]
SETS = {"std": dict(model="adopted:lofo", blend="adopted:lofo_elo", fit="adopted:lofo_elofit", live="adopted:lofo_elo_live"),
        "ext": dict(model="adopted:lofo16", blend="adopted:lofo16_elo", fit="adopted:lofo16_elofit", live="adopted:lofo16_elo_live")}
N_BOOT = 10000


# %% helpers
def rnd(x, d=4):
    if isinstance(x, dict):
        return {k: rnd(v, d) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [rnd(v, d) for v in x]
    if isinstance(x, (float, np.floating)):
        return None if not np.isfinite(x) else round(float(x), d)
    if isinstance(x, (np.integer, np.bool_)):
        return x.item()
    return x


def diff(a, b):
    """Mean of a - b with a 95% bootstrap interval over matches (negative: a is better)."""
    r = scoring.paired_bootstrap(a, b, n=N_BOOT)
    return dict(diff=r["diff"], lo=r["lo"], hi=r["hi"], n=int(len(a)))


def losses(d, fc, names):
    """Per-match two-way (decided only) and three-way losses of the named forecasters."""
    res = d["res"].to_numpy()
    k = np.isin(res, ["A", "B"])
    y = (res[k] == "A").astype(float)
    two = {n: scoring.ll2_each(fc[n][0][k], y) for n in names}
    three = {n: scoring.ll3_each(*fc[n][1], res) for n in names if fc[n][1] is not None}
    return k, two, three


def group_masks(d):
    early = d["fold"].isin(list(folds.EARLY)).to_numpy()
    out = {"all": np.ones(len(d), bool)}
    if early.any():
        out.update(early=early, late=~early)
    return out


# %% tables
def tables(which):
    e = SETS[which]
    entries = [e["model"], e["blend"], e["fit"], e["live"]]
    d = report.frame(entries)
    fc = report.forecasters(d, entries)
    names = entries + ["Elo", "Elo frozen at cut-off", "coin"]
    k, two, three = losses(d, fc, names)
    res = d["res"].to_numpy()
    out = dict(set=which, folds=folds.FOLDS, matches=int(len(d)), decided=int(k.sum()), first=str(d["date"].min().date()),
               last=str(d["date"].max().date()), entries=e)
    out["table"] = json.loads(report.table(d, fc, n_boot=N_BOOT).to_json(orient="records"))
    pairs = [("blend", "model"), ("blend", "Elo frozen at cut-off"), ("blend", "Elo"), ("model", "Elo"), ("model", "Elo frozen at cut-off"),
             ("fit", "model"), ("fit", "blend"), ("live", "model"), ("live", "Elo")]
    name = lambda x: e.get(x, x)
    out["two_way"], out["three_way"], out["by_group"] = {}, {}, {}
    for g, m in group_masks(d).items():
        mk = m[k]
        row = dict(matches=int(m.sum()), decided=int(mk.sum()), ll2={n: float(two[n][mk].mean()) for n in names},
                   ll3={n: float(three[n][m].mean()) for n in three},
                   draw_said=float(d.loc[m, f"{e['model']}_draw"].mean()), draw_was=float(np.mean(res[m] == "draw")))
        home = m & (d["home"].to_numpy() == "A")
        row.update(home_n=int(home.sum()), home_said=float(d.loc[home, f"{e['model']}_A"].mean()), home_won=float(np.mean(res[home] == "A")))
        out["by_group"][g] = row
        out["two_way"][g] = {f"{a} - {b}": diff(two[name(a)][mk], two[name(b)][mk]) for a, b in pairs}
        out["three_way"][g] = {f"{a} - {b}": diff(three[name(a)][m], three[name(b)][m]) for a, b in pairs
                               if name(a) in three and name(b) in three}
    # the window of the one published Betfair figure (197 Tests, July 2021 to 24 November 2026, closing line 0.860)
    w = ((d["date"] >= "2021-07-01") & (d["date"] <= "2026-11-24")).to_numpy()
    out["window_2021_07_to_2026_11"] = dict(matches=int(w.sum()), ll3={n: float(three[n][w].mean()) for n in three} if w.any() else {})
    y = (res[k] == "A").astype(float)
    g = d["fold"].to_numpy()[k]
    out["calibration"] = {lab: json.loads(scoring.calibration_table(fc[n][0][k], y).to_json(orient="records"))
                          for lab, n in (("model", e["model"]), ("blend", e["blend"]), ("Elo frozen", "Elo frozen at cut-off"))}
    st = scoring.stack([fc[e["model"]][0][k], fc["Elo frozen at cut-off"][0][k]], y, g)
    out["stack"] = dict(coef=st["coef"].tolist(), se=st["se"].tolist(), in_sample=st["ll"], lofo=float(np.nanmean(st["lofo"])))
    by_fold = []
    for f in folds.FOLDS:
        m = (d["fold"] == f).to_numpy()
        mk = m[k]
        by_fold.append(dict(fold=f, matches=int(m.sum()), decided=int(mk.sum()), draws=int((res[m] == "draw").sum()),
                            **{lab: float(two[n][mk].mean()) if mk.any() else None
                               for lab, n in (("model", e["model"]), ("blend", e["blend"]), ("elo", "Elo"), ("elo_cut", "Elo frozen at cut-off"))}))
    out["by_fold"] = by_fold
    return d, out


# %% per-match table
def forecast_table(d, which):
    e = SETS[which]
    cols = ["match_id", "date", "fold", "A", "B", "home", "res"]
    t = d[cols].copy()
    t["date"] = t["date"].dt.date
    for lab, n in (("model", e["model"]), ("blend", e["blend"])):
        for o in ("A", "B", "draw"):
            t[f"{lab}_p{'D' if o == 'draw' else o}"] = d[f"{n}_{o}"].round(5)
    t["elo"], t["elo_cut"] = d["elo_A"].round(5), d["elo_cut_A"].round(5)
    return t


# %% run
if __name__ == "__main__":
    which = sys.argv[1]
    if folds.EXT != (which == "ext"):
        raise SystemExit("run 'ext' with BACKTEST_FOLDS=ext and 'std' without it")
    d, out = tables(which)
    (ROOT / "reports" / f"cricket-test-books-2026-12-20.{which}.json").write_text(json.dumps(rnd(out), indent=1))
    p = ROOT / "data" / "backtest" / "test"
    p.mkdir(parents=True, exist_ok=True)
    forecast_table(d, which).to_csv(p / f"forecasts_{which}.csv", index=False)
    pd.set_option("display.width", 250)
    print(pd.DataFrame(out["table"]).round(3).to_string(index=False))
    for g, v in out["two_way"].items():
        print(f"\n{g}: {out['by_group'][g]['matches']} Tests, {out['by_group'][g]['decided']} decided; two-way log-loss differences")
        for kk, r in v.items():
            print(f"  {kk:38s} {r['diff']:+.4f} [{r['lo']:+.4f}, {r['hi']:+.4f}]")
