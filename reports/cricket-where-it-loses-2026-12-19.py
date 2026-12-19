"""Where the cricket match-winner forecasts lose: log-loss cost of each gap, from committed aggregate tables only.

python reports/cricket-where-it-loses-2026-12-19.py      (writes reports/cricket-where-it-loses-2026-12-19.json)

Measure and ranking are fixed in reports/cricket-where-it-loses-declaration-2026-12-19.md. Reads
models/intl/static/walkforward_test.json, docs/models/ipl/data/diagnostics.json and the IPL tables in
docs/models/ipl/data/method.md (numbers copied below are checked against that file's text).
"""
# %% imports
import json
import math
from pathlib import Path

from scipy.stats import chi2

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports" / "cricket-where-it-loses-2026-12-19.json"


# %% measure


def kl(w, p):
    """KL(w || p) for a binary event, nats."""
    t = 0.0
    if w > 0:
        t += w * math.log(w / p)
    if w < 1:
        t += (1 - w) * math.log((1 - w) / (1 - p))
    return t


def groups_cost(rows):
    """rows: (n, said, won). Total cost n x KL in nats, noise expectation 0.5 per group, G-test p-value."""
    rows = [(n, p, w) for n, p, w in rows if n > 0]
    cost = sum(n * kl(w, p) for n, p, w in rows)
    noise = 0.5 * len(rows)
    return dict(groups=len(rows), n=sum(r[0] for r in rows), cost=cost, noise=noise, excess=cost - noise,
                p_value=float(chi2.sf(2 * cost, len(rows))),
                per_group=[dict(n=n, said=p, won=w, cost=n * kl(w, p)) for n, p, w in rows])


# %% Tests

wf = json.loads((ROOT / "models/intl/static/walkforward_test.json").read_text())
o, mk = wf["outcomes"], wf["market"]
N_TEST = o["decided"]   # two-way scored Tests
table = {r["forecaster"]: r for r in o["table"]}
model, elo = table["Model as published (walk-forward)"], table["Elo (results only)"]

test = {}
test["favourite size (model)"] = groups_cost([(r["n"], r["said"], r["won"]) for r in o["favourites"]])
test["favourite size (Elo, for reference)"] = groups_cost([(r["n_elo"], r["said_elo"], r["won_elo"]) for r in o["favourites"]])
h = o["home"]
test["home side (three-way home win)"] = groups_cost([(h["n"], h["said"], h["won"])])
test["draws by quarter (draw / no draw)"] = groups_cost([(r["n"], r["said"], r["was"]) for r in o["draws"] if r["group"] != "all"])
gain = model["ll2"] - model["ll2_scaled_lofo"]
test["overall confidence (out-of-fold temperature)"] = dict(n=N_TEST, cost=gain * N_TEST, per_match=gain, scale=model["scale"],
                                                            note="held-out saving from tempering the log-odds")
pe = next(r for r in o["paired"] if r["b"] == "Elo (results only)" and r["kind"] == "two-way")
test["ranking of sides (gap to Elo)"] = dict(n=N_TEST, cost=pe["diff"] * N_TEST, per_match=pe["diff"], lo=pe["lo"], hi=pe["hi"])
acc = {(r["state"], r["kind"], r["forecaster"]): r for r in mk["accuracy"]}
for st in ("close", "h24"):
    for kind in ("two", "three"):
        r = acc[(st, kind, "adopted:lofo")]
        test[f"market consensus, {st}, {kind}-way"] = dict(n=r["n"], cost=r["minus_market"] * r["n"], per_match=r["minus_market"],
                                                           lo=r["lo"], hi=r["hi"])
cal = {(r["state"], r["forecaster"]): r for r in mk["calibration"]}
for st in ("close", "h24"):
    cm, cq = cal[(st, "adopted:lofo")], cal[(st, "market")]
    test[f"draws at the market's matches, {st} (model)"] = groups_cost([(int(cm["draw_n"]), cm["draw_said"], cm["draw_was"])])
    test[f"draws at the market's matches, {st} (market)"] = groups_cost([(int(cq["draw_n"]), cq["draw_said"], cq["draw_was"])])
    test[f"calibration slope, {st}"] = dict(model=cm["slope"], model_se=cm["slope_se"], market=cq["slope"], market_se=cq["slope_se"],
                                             n=cm["n"])
test_unranked = {"first innings": o["first_innings"], "first innings, build before December": o["first_innings_before"],
                 "match length": o["length"]}


# %% IPL

dg = json.loads((ROOT / "docs/models/ipl/data/diagnostics.json").read_text())
method = (ROOT / "docs/models/ipl/data/method.md").read_text()
oos, rep = dg["oos"], dg["replay"]
N_IPL26 = oos["match"]["n_matches"]
rel = oos["match"]["wp_reliability"]
ipl = {}
ipl["calibration curve, P(bat first wins), 2026 held out"] = groups_cost(list(zip(rel["n"], rel["pred"], rel["obs"])))
ch = {r["metric"]: r for r in oos["rows"]}["Chasing side win rate"]
ipl["chasing, 2026 held out"] = groups_cost([(N_IPL26, ch["sim_mean"], ch["actual_mean"])])
chr_ = {r["metric"]: r for r in rep["rows"]}["Chasing side win rate"]
ipl["chasing, 2025-26 in-sample replay"] = groups_cost([(rep["match"]["n_matches"], chr_["sim_mean"], chr_["actual_mean"])])

# process backtest, method.md section 11 (IPL 2024-26, 210 matches)
for s in ("| pre_news | 0.7022 | +0.0090 +/- 0.0104 | 52.4% | 80.5% |", "| post_toss | 0.6929 | -0.0002 +/- 0.0133 | 55.7% | 100% |",
          "| hindsight | 0.6928 | -0.0001 +/- 0.0069 vs post_toss | | |"):
    assert s in method, s
d = 0.7022 - 0.6929
ipl["lineups and toss unknown (pre_news minus post_toss)"] = dict(n=210, cost=d * 210, per_match=d,
                                                                   note="bundles projected XIs (80.5% right) and the toss; no SE committed")
ipl["batting order and bowling plan projected (post_toss minus hindsight)"] = dict(n=210, cost=0.0001 * 210, per_match=0.0001, se=0.0069)

# market, method.md section 11 second run (IPL 2026)
MKT = [("pre_news", "Kalshi", 70, -0.0067, 0.0188), ("pre_news", "Betfair", 70, -0.0091, 0.0180),
       ("post_toss", "Kalshi", 70, -0.0250, 0.0207), ("post_toss", "Betfair", 70, -0.0135, 0.0187)]
for st, src, n, dd, se in MKT:
    assert f"| {st} | {src} | {n} |" in method and f"{dd:+.4f} +/- {se:.4f}" in method, (st, src)
    ipl[f"market {src}, {st}, 2026"] = dict(n=n, cost=dd * n, per_match=dd, se=se)
mo = oos["match"]
ipl_unranked = {"first innings, 2026 held out": dict(bias=mo["t1_bias_model"], rmse=mo["t1_rmse_model"],
                                                     rmse_overall_mean=mo["t1_rmse_overall_mean"], rmse_venue_mean=mo["t1_rmse_venue_mean"],
                                                     coverage=mo["t1_quantile_coverage"]),
                "totals and powerplays, 2026 held out": {r["metric"]: dict(sim=r["sim_mean"], actual=r["actual_mean"], sim_sd=r["sim_sd"],
                                                                           actual_sd=r["actual_sd"]) for r in oos["rows"]},
                "bat-first winning margin, 2026 held out": dict(sim=oos["margin"]["sim"]["bat1_win_runs"]["mean"],
                                                                actual=oos["margin"]["actual"]["bat1_win_runs"]["mean"],
                                                                actual_n=oos["margin"]["actual"]["bat1_win_runs"]["n"]),
                "bat-first winning margin, 2022-26 replay": dict(sim=rep["margin"]["sim"]["bat1_win_runs"]["mean"],
                                                                 actual=rep["margin"]["actual"]["bat1_win_runs"]["mean"]),
                "win probability, 2026 held out": dict(logloss=mo["wp_logloss"], coin=mo["wp_logloss_coinflip"],
                                                       base_rate=mo["wp_logloss_base_rate"], minus_base_se=mo["wp_logloss_minus_base_rate_se"])}


# %% write and print

out = dict(written="2026-12-19", declaration="reports/cricket-where-it-loses-declaration-2026-12-19.md",
           test=dict(decided=N_TEST, gaps=test, unranked=test_unranked), ipl=dict(matches_2026=N_IPL26, gaps=ipl, unranked=ipl_unranked))
OUT.write_text(json.dumps(out, indent=1) + "\n")
for fmt, gaps in (("Tests", test), ("IPL", ipl)):
    print(f"\n== {fmt}")
    for k, v in gaps.items():
        if "cost" in v:
            ex = v.get("excess", v["cost"])
            extra = f"p={v['p_value']:.3f} noise={v['noise']:.2f}" if "p_value" in v else \
                f"[{v.get('lo', float('nan')):+.3f}, {v.get('hi', float('nan')):+.3f}] se={v.get('se', float('nan')):.4f}"
            print(f"{k:70s} n={v['n']:4d} cost={v['cost']:+7.3f} excess={ex:+7.3f} {extra}")
        else:
            print(f"{k:70s} {v}")
