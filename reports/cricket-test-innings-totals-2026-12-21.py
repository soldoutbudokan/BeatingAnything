"""Test O of reports/cricket-test-innings-totals-declaration-2026-12-21.md: the held-out simulator's chance of a
first-innings total above fixed thresholds, against results and against a ten-year base rate. The models are fitted
before each fold's cut-off; the shock sizes that set the simulated width are leave-one-fold-out (adopted:lofo16),
so later folds help set them. The simulations use the XIs that played. Also runs Test M
(simulator against Kalshi), which has no markets today.

PYTHONPATH=. .venv/bin/python reports/cricket-test-innings-totals-2026-12-21.py
"""
# %% imports
import json

import numpy as np
import pandas as pd

from models.intl.backtest import folds
from models.intl.config import ROOT
from models.intl.market import innings_totals as it

THRESHOLDS = (149.5, 199.5, 249.5, 299.5, 349.5, 399.5, 449.5, 499.5)
YEARS = 10
OUT = ROOT / "reports" / "cricket-test-innings-totals-2026-12-21.json"

# %% forecasts and results
fc = it.walkforward()
fc = fc[fc.actual.notna()].reset_index(drop=True)
q = fc[it.QCOLS].to_numpy(float)
y = fc.actual.to_numpy(float)

# %% base rate: first-innings totals of both sides in the ten years before each fold's cut-off
m = pd.read_parquet(ROOT / "data" / "processed" / "intl" / "test" / "matches.parquet", columns=["match_id", "date", "innings"])
rows = []
for r in m.itertuples():
    seen = set()
    for x in (json.loads(r.innings) if isinstance(r.innings, str) else r.innings):
        if x["team"] not in seen:
            seen.add(x["team"])
            rows.append((pd.Timestamp(r.date), x["runs"]))
hist = pd.DataFrame(rows, columns=["date", "runs"])
base = {}
for f in fc.fold.unique():
    cut = folds.cut_of(f)
    h = hist[(hist.date < cut) & (hist.date >= cut - pd.DateOffset(years=YEARS))].runs.to_numpy(float)
    base[f] = {t: float((h > t).mean()) for t in THRESHOLDS}
    base[f]["n"] = len(h)

# %% threshold scores
long = []
for t in THRESHOLDS:
    long.append(pd.DataFrame({"match_id": fc.match_id, "fold": fc.fold, "threshold": t, "over": (y > t).astype(float),
                              "p_sim": it.p_over(t, q), "p_base": fc.fold.map(lambda f: base[f][t])}))
long = pd.concat(long, ignore_index=True)
res = {"tests": int(fc.match_id.nunique()), "innings": int(len(fc)), "thresholds": list(THRESHOLDS),
       "base_rate_innings": {f: base[f]["n"] for f in base}, "pooled": {}, "by_threshold": [], "by_era": {}}
for name, f in (("brier", it.brier), ("logloss", it.logloss)):
    s, b = f(long.p_sim, long.over), f(long.p_base, long.over)
    res["pooled"][name] = dict(simulator=float(s.mean()), base=float(b.mean()), diff=it.cluster_boot(s - b, long.match_id))
for t, g in long.groupby("threshold"):
    d = it.brier(g.p_sim, g.over) - it.brier(g.p_base, g.over)
    cal = it.cluster_boot((g.p_sim - g.over).to_numpy(), g.match_id)
    res["by_threshold"].append(dict(threshold=t, over_rate=float(g.over.mean()), sim_mean=float(g.p_sim.mean()), base_mean=float(g.p_base.mean()),
                                    sim_minus_actual=cal, brier_sim=float(it.brier(g.p_sim, g.over).mean()),
                                    brier_base=float(it.brier(g.p_base, g.over).mean()), brier_diff=it.cluster_boot(d, g.match_id)))
early = long.fold.isin(folds.EARLY)
for era, k in (("2019-22", long[early]), ("2023-26", long[~early])):
    d = it.brier(k.p_sim, k.over) - it.brier(k.p_base, k.over)
    res["by_era"][era] = dict(tests=int(k.match_id.nunique()), brier_diff=it.cluster_boot(d, k.match_id))

# %% width: normal scores of the totals under the simulator's distribution
pit = np.clip(1 - it.p_over(y, q), 0.001, 0.999)
z = it.probit(pit)
res["width"] = dict(sd_z=it.cluster_boot(z, fc.match_id, stat=np.std), mean_z=it.cluster_boot(z, fc.match_id),
                    in_90=it.cluster_boot(((y >= q[:, 0]) & (y <= q[:, 4])).astype(float), fc.match_id),
                    in_50=it.cluster_boot(((y >= q[:, 1]) & (y <= q[:, 3])).astype(float), fc.match_id),
                    below_q05=float((y < q[:, 0]).mean()), above_q95=float((y > q[:, 4]).mean()),
                    pit_clipped=int(((pit <= 0.001) | (pit >= 0.999)).sum()))
for era, k in (("2019-22", fc.fold.isin(folds.EARLY).to_numpy()), ("2023-26", ~fc.fold.isin(folds.EARLY).to_numpy())):
    res["width"][f"sd_z_{era}"] = it.cluster_boot(z[k], fc.match_id[k], stat=np.std)

# %% width again from the stored mean and SD (not declared: added at review, after the declared figure was seen)
zs = ((y - fc["mean"]) / fc["sd"]).to_numpy(float)
res["width_mean_sd"] = dict(note="not declared; added at review", sd_z=it.cluster_boot(zs, fc.match_id, stat=np.std),
                            bias_runs=it.cluster_boot((fc["mean"] - y).to_numpy(float), fc.match_id))
for era, k in (("2019-22", fc.fold.isin(folds.EARLY).to_numpy()), ("2023-26", ~fc.fold.isin(folds.EARLY).to_numpy())):
    res["width_mean_sd"][f"sd_z_{era}"] = it.cluster_boot(zs[k], fc.match_id[k], stat=np.std)

# %% Test M: the market
res["market"] = it.score()

# %% write
OUT.write_text(json.dumps(res, indent=1))
r3 = lambda d: f"{d['value']:+.4f} [{d['lo']:+.4f}, {d['hi']:+.4f}]"
print(f"{res['tests']} Tests, {res['innings']} first innings")
for name in ("brier", "logloss"):
    p = res["pooled"][name]
    print(f"{name}: simulator {p['simulator']:.4f}, base rate {p['base']:.4f}, diff {r3(p['diff'])}")
for b in res["by_threshold"]:
    print(f"  over {b['threshold']}: happened {b['over_rate']:.3f}, simulator {b['sim_mean']:.3f}, base {b['base_mean']:.3f}, "
          f"sim-actual {r3(b['sim_minus_actual'])}, Brier diff {r3(b['brier_diff'])}")
for era, e in res["by_era"].items():
    print(f"  {era}: {e['tests']} Tests, Brier diff {r3(e['brier_diff'])}")
w = res["width"]
print("SD of normal scores", r3(w["sd_z"]), "mean", r3(w["mean_z"]), "| in 90%", r3(w["in_90"]), "in 50%", r3(w["in_50"]),
      "| below q05", round(w["below_q05"], 3), "above q95", round(w["above_q95"], 3), "| clipped", w["pit_clipped"])
print("  ", {k: r3(v) for k, v in w.items() if k.startswith("sd_z_")})
wm = res["width_mean_sd"]
print("from mean and SD (not declared): SD of (actual - mean) / sd", r3(wm["sd_z"]), "| bias, simulated minus actual, runs", r3(wm["bias_runs"]))
print("  ", {k: r3(v) for k, v in wm.items() if k.startswith("sd_z_")})
print("market:", res["market"])
