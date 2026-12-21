"""Numbers for reports/cricket-test-home-edge-2026-12-21.md (declared in cricket-test-home-edge-declaration-2026-12-21.md).

    BACKTEST_FOLDS=ext PYTHONPATH=. python reports/cricket-test-home-edge-2026-12-21.py

Reads the cached sixteen-fold simulations (adopted:lofo16, he_half, he_scale) and writes
reports/cricket-test-home-edge-2026-12-21.json. No fitting of the ball model and no simulation happens here.
"""
# %% imports
import json
import os
from pathlib import Path

os.environ.setdefault("BACKTEST_FOLDS", "ext")

import numpy as np
import pandas as pd

from models.intl.backtest import folds, scoring
from models.intl.backtest import home_edge as he

OUT = Path(__file__).with_suffix(".json")
ENTRY, V = "adopted:lofo16", "adopted"
FL = folds.FOLDS
LATE = folds.STANDARD

# %% data
d = he.load(ENTRY)
bl = he.blend_rows(d)
h = d[d["home"] == "A"]
dec = h[h["res"].isin(["A", "B"])]
res = {"n_tests": len(d), "n_home": len(h), "n_home_decided": len(dec)}


# %% part 1: the gap
def two(x):
    return scoring.two_way(x["p_A"].to_numpy(float), x["p_B"].to_numpy(float))


def measure(x, name):
    hh = x[x["home"] == "A"]
    dd = hh[hh["res"].isin(["A", "B"])]
    y = (dd["res"] == "A").to_numpy(float)
    out = {"three_way": he.gap(hh["p_A"], hh["res"] == "A"), "two_way": he.gap(two(dd), y)}
    s, se = he.fit_shift(scoring.logit(two(dd)), y)
    out["shift"] = {"d": s, "se": se}
    out["by_period_shift"] = {}
    for k, g in dd.groupby("period"):
        s, se = he.fit_shift(scoring.logit(two(g)), (g["res"] == "A").to_numpy(float))
        out["by_period_shift"][k] = {"n": len(g), "d": s, "se": se}
    for by in ("period", "year", "A", "B"):
        out[f"by_{by}"] = he.gap_table(x, by).to_dict("records")
    out["late8"] = he.gap(hh[hh["fold"].isin(LATE)]["p_A"], hh[hh["fold"].isin(LATE)]["res"] == "A")
    out["early8"] = he.gap(hh[~hh["fold"].isin(LATE)]["p_A"], hh[~hh["fold"].isin(LATE)]["res"] == "A")
    res[name] = out
    return out


m = measure(d, "simulator")
measure(bl, "blend")
y_dec = (dec["res"] == "A").to_numpy(float)
res["elo_two_way"] = he.gap(dec["elo_A"], y_dec)
res["elo_cut_two_way"] = he.gap(dec["elo_cut_A"], y_dec)
s, se = he.fit_shift(scoring.logit(dec["elo_cut_A"]), y_dec)
res["elo_cut_shift"] = {"d": s, "se": se}
# draws for home Tests
res["draw"] = he.gap(h["p_draw"], h["res"] == "draw")
res["away"] = he.gap(h["p_B"], h["res"] == "B")
print("simulator", m["three_way"], m["two_way"], m["shift"])

# %% part 2: candidates
shifts = {"shift_all": he.walk_shift(d, FL), "shift_recent": he.walk_shift(d, FL, he.RECENT)}
cands = {k: he.shifted(d, v) for k, v in shifts.items()}
params = dict(shifts)
try:
    half = he.load(f"{V}:he_half").set_index("match_id").loc[d["match_id"]].reset_index()
    plan = json.loads(he.scale_path(V).read_text())["scale"]
    assert plan == he.walk_scale(d, half, FL), "home_edge_scale.json is stale"
    params["scale"] = plan
    cands["scale"] = he.load(f"{V}:he_scale").set_index("match_id").loc[d["match_id"]].reset_index()
    # what half the edge is worth, and how well the interpolation matched the real run
    hk = (d["home"] == "A").to_numpy()
    lo1, loh, los = (scoring.logit(two(x)) for x in (d, half, cands["scale"]))
    sv = d["fold"].map(plan).to_numpy(float)
    res["edge"] = {"mean_logodds_full_minus_half": float((lo1 - loh)[hk].mean()), "sd": float((lo1 - loh)[hk].std()),
                   "half_gap": he.gap(half["p_A"][hk], (half["res"] == "A")[hk]),
                   "interp_minus_real_mean": float((he.interp_lo(lo1, loh, sv) - los)[hk].mean()),
                   "interp_minus_real_sd": float((he.interp_lo(lo1, loh, sv) - los)[hk].std()),
                   "unscaled_folds_identical": bool(all(
                       np.allclose(cands["scale"].loc[(d["fold"] == f).to_numpy(), ["p_A", "p_B", "p_draw"]].to_numpy(),
                                   d.loc[d["fold"] == f, ["p_A", "p_B", "p_draw"]].to_numpy()) for f in FL if plan[f] == 1.0))}
    # the hindsight best: one scale for every fold, fitted on all of them (not a forecast)
    dk = hk & d["res"].isin(["A", "B"]).to_numpy()
    res["edge"]["hindsight_scale"] = he.fit_scale(lo1[dk], loh[dk], (d["res"] == "A").to_numpy(float)[dk])
except FileNotFoundError as e:
    print("scale candidate not run:", e)
res["params"] = params

res["candidates"] = {}
for k, x in cands.items():
    r = he.compare(x, d, pinball=(k == "scale"))
    late = d["fold"].isin(LATE).to_numpy()
    r["late8"] = he.compare(x[late].reset_index(drop=True), d[late].reset_index(drop=True))
    r["early8"] = he.compare(x[~late].reset_index(drop=True), d[~late].reset_index(drop=True))
    r["blend"] = he.compare(he.blend_rows(x), bl)
    (c2, _, _), (r2, _, _) = he.losses(x), he.losses(d)
    r["needed_95"] = he.needed(c2 - r2, 1.96)
    r["needed_80power"] = he.needed(c2 - r2, 2.80)
    r["sd_diff"] = float(np.nanstd(c2 - r2, ddof=1))
    res["candidates"][k] = r
    print(k, "ll2", round(r["ll2"], 4), "d2", [round(v, 4) for v in r["d2"][:3]], "98.3%", [round(v, 4) for v in r["d2_983"][:3]],
          "d3", [round(v, 4) for v in r["d3"][:3]], "gap", round(r["gap"]["gap"], 4), "pass", r["pass"],
          "| blend d2", [round(v, 4) for v in r["blend"]["d2"][:3]])

# the hindsight shift (fitted on all sixteen folds, not a forecast): the most a constant shift could gain
ds = m["shift"]["d"]
hind = he.shifted(d, {f: ds for f in FL})
r = he.compare(hind, d)
(c2, _, _), (r2, _, _) = he.losses(hind), he.losses(d)
res["hindsight_shift"] = {"d": ds, "d2": r["d2"], "d3": r["d3"], "gap": r["gap"], "sd_diff": float(np.nanstd(c2 - r2, ddof=1)),
                          "needed_95": he.needed(c2 - r2, 1.96), "needed_80power": he.needed(c2 - r2, 2.80)}
print("hindsight shift", ds, r["d2"])

# %% Elo's home points (candidates 4 and 5, declared in the amendment; scored on the blend)
from models.intl.backtest import blend, elo

em = elo.matches()
tuned = elo.load()[["K", "H", "decay"]].iloc[0]
live = he.live_by_bonus(em, tuned["K"], tuned["decay"])
fixed = he.elo_with_bonus(em, tuned["K"], tuned["decay"], {f: tuned["H"] for f in FL})
assert np.allclose(d["match_id"].map(fixed), d["elo_cut_A"]), "the tuned bonus does not reproduce the benchmark"
points = {"bonus_all": he.walk_bonus(em, live, FL), "bonus_recent": he.walk_bonus(em, live, FL, he.BONUS_YEARS)}
res["elo_bonus"] = {"tuned": float(tuned["H"]), "points": points}
(b2, b3, _), late = he.losses(bl), d["fold"].isin(LATE).to_numpy()
for k, v in points.items():
    e = d["match_id"].map(he.elo_with_bonus(em, tuned["K"], tuned["decay"], v)).to_numpy(float)
    x = blend.resplit(d, e, 0.5)
    r = he.compare(x, bl)
    c2 = he.losses(x)[0]
    r["d2_99"] = he.diff(c2, b2, level=99.0)
    r["late8"] = he.compare(x[late].reset_index(drop=True), bl[late].reset_index(drop=True))
    r["early8"] = he.compare(x[~late].reset_index(drop=True), bl[~late].reset_index(drop=True))
    r["needed_95"], r["needed_80power"] = he.needed(c2 - b2, 1.96), he.needed(c2 - b2, 2.80)
    kd = ((d["home"] == "A") & d["res"].isin(["A", "B"])).to_numpy()
    al, y = d["res"].isin(["A", "B"]).to_numpy(), (d["res"] == "A").to_numpy(float)
    old, new = scoring.ll2_each(d["elo_cut_A"].to_numpy(float), y), scoring.ll2_each(e, y)
    r["elo_alone"] = {"ll2": float(new[al].mean()), "ref": float(old[al].mean()), "d2": he.diff(new[al], old[al]),
                      "gap_two_way": he.gap(e[kd], y[kd])}
    res["elo_bonus"][k] = r
    print(k, v, "\n  blend d2", [round(q, 4) for q in r["d2"][:3]], "99%", [round(q, 4) for q in r["d2_99"][1:3]], "d3", [round(q, 4) for q in r["d3"][:3]],
          "gap", round(r["gap"]["gap"], 4), "from", round(r["ref_gap"]["gap"], 4), "pass", r["pass"], "| Elo alone d2", [round(q, 4) for q in r["elo_alone"]["d2"][:3]])

# %% how many Tests
g3 = (h["p_A"] - (h["res"] == "A")).to_numpy(float)
g2 = two(dec) - y_dec
res["needed"] = {"gap_three_way": {"mean": float(g3.mean()), "sd": float(g3.std(ddof=1)), "n95": he.needed(g3, 1.96), "n80": he.needed(g3, 2.80)},
                 "gap_two_way": {"mean": float(g2.mean()), "sd": float(g2.std(ddof=1)), "n95": he.needed(g2, 1.96), "n80": he.needed(g2, 2.80)},
                 "tests_per_year": float(len(h) / 8.0), "decided_share": float(len(dec) / len(h))}
for gp in (0.02, 0.03, 0.05):
    res["needed"][f"if_gap_{gp}"] = {"n95": float((1.96 * g3.std(ddof=1) / gp) ** 2), "n80": float((2.80 * g3.std(ddof=1) / gp) ** 2)}
print(res["needed"])

# %% write
OUT.write_text(json.dumps(res, indent=1, default=float))
print("wrote", OUT)
