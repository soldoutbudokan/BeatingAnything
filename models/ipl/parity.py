"""JS-vs-Python simulator parity: same params and lineups, independent RNG streams; compare within MC error. And `fit_gap`: whether the
simulator prices a ball as the fit with sized priors does."""
# %% imports
import json
import subprocess
import time

import numpy as np
import pandas as pd

from models.ipl.config import CLASSES, EXPORT, PROC, REF, ROOT
from models.ipl.sim import Params, bowling_schedule, ground, sim_innings, sim_match, summarize

N = 20000
CLOSE = 0.03                    # log-odds: the parameter file rounds each of some twenty terms to three decimals


# %% the simulator against the fit
def ball_frame(M, BAT, BOWL, cov, balls, order, venue, season, home, styles):
    """The balls sim_innings logged, with every column the design reads. Each man goes in with what the parameter file took him for."""
    from models.ipl.prep import BF_EDGES, RRR_EDGES, bucket
    f = pd.concat([pd.DataFrame(b) for b in balls], ignore_index=True)
    ids = np.asarray(order, object)
    f["batter"], f["non_striker"] = ids[f["batter"]], ids[f.pop("partner")]
    f["phase"], left = np.select([f["over"] < 6, f["over"] < 15], [0, 1], 2), np.maximum(120 - f["legal_before"], 1)
    f["rrr"] = (f["target"] - f["score_before"]) * 6 / left
    f["rrr_b"] = np.where(f["inn"] == 2, bucket(f["rrr"].fillna(8).to_numpy(), RRR_EDGES), -1)
    f["bf_b"] = bucket(f["bf_before"].to_numpy(), BF_EDGES)
    f["comp"], f["comp_season"], f["venue"], f["date"] = season.split("|")[0], M.seen(season), venue, pd.Timestamp(M.day(season))
    bat = lambda v, who="batter": np.asarray(v)[f[who].map(M.bat_pos).to_numpy()]
    bowl = lambda v: np.asarray(v)[f["bowler"].map(M.bowl_pos).to_numpy()]
    f["role_bat_row"], f["role_ns_row"], f["age_bat_b"] = bat(BAT["role_i"]), bat(BAT["role_i"], "non_striker"), bat(BAT["age_bucket_proj"])
    f["role_bowl_row"], f["age_bowl_b"] = bowl(BOWL["role_i"]), bowl(BOWL["age_bucket_proj"])
    f["exp_bat_row"], f["exp_bowl_row"] = f["batter"].map(cov["exp_bat"]).astype(int), f["bowler"].map(cov["exp_bowl"]).astype(int)
    f["bat_hand"] = np.where(bat(BAT["lhb"]), "L", "R")
    f["bowl_subtype"], f["bowl_spin"] = f["bowler"].map(styles["bowl_subtype"]).fillna("pace_U"), bowl(BOWL["spin"])
    f["bat_home"], f["bowl_home"] = home == "bat", home == "bowl"
    return f


def fit_gap(M, BAT, BOWL, cov, styles, raw, sides, venue, season, n=40, seed=0):
    """How far the simulator's log-odds lie from the fit's, swings left out, on every ball of n simulated matches of the two `sides` ({"order",
    "plan"}, men whose ratings have not faded): the deliveries, with the widest gap of any outcome as `gap`. M: Model(path, given=True), whose
    BAT, BOWL and cov wrote the parameters `raw`."""
    from models.ipl.fit import build_design
    P, rng, out = Params({**raw, "swings": None}), np.random.default_rng(seed), []
    env, eph, V, target = P.env[season], P.env_phase.get(season), ground(P, venue, season), None
    for inn, (bat, bowl) in enumerate((sides, sides[::-1]), 1):
        log, home = [], "bat" if inn == 1 else "bowl"
        res = sim_innings(P, rng, n, bat["order"], bowling_schedule(bowl["plan"]), V, env, inn, target, env_ph=eph, home=home, log=log)
        target = res["score"] + 1
        f, p = ball_frame(M, BAT, BOWL, cov, [b for b, _ in log], bat["order"], venue, season, home, styles), np.concatenate([p for _, p in log])
        _, X = build_design(f, cov, *M.idx, opts=M.m["opts"])
        eta, k = np.asarray(X @ M.W), CLASSES.index("wicket")
        both = np.stack([np.log(np.maximum(p, 1e-300)), eta])
        both -= both[:, :, [REF]]
        both[:, f["free_hit"].to_numpy(bool), k] = 0.0                       # nobody is bowled off a free hit: the simulator leaves that out itself
        out.append(f.assign(gap=np.abs(both[0] - both[1]).max(1)))
    return pd.concat(out, ignore_index=True)


def published_gap(raw, teams):
    """The widest gap in fit_gap between the published parameters and the published fit, for the first two sides of men the fit has met; None for
    a fit without sized priors, whose simulator has corrections of its own."""
    from models.ipl.ratings import Model, folded_players, last_played
    M = Model(given=True)
    if not M.sized:
        return None
    cov, styles = pd.read_parquet(PROC / "covariates.parquet"), pd.read_parquet(PROC / "styles.parquet")
    f = pd.read_parquet(PROC / "frame.parquet", columns=["batter", "bowler", "date"])
    BAT, BOWL, *_ = folded_players(M, cov, styles, last_top=last_played(f))
    known = [t for t in teams.values() if all(p in M.bat_pos for p in t["order"]) and all(b["id"] in M.bowl_pos for b in t["plan"])][:2]
    return float(fit_gap(M, BAT, BOWL, cov, styles, raw, known, known[0]["home_venue"], raw["default_env"])["gap"].max())


def main():
    P = Params.load()
    teams = {t["name"]: t for t in json.loads((EXPORT / "teams.json").read_text())["teams"]}
    gap = published_gap(P.raw, teams)
    names = sorted(teams)
    pairs = [(names[0], names[1]), (names[2], names[3]), (names[4], names[5]), (names[6], names[7]), (names[8], names[9]),
             (names[1], names[6])]
    conds = [None, None, None, None, None, {"pitch": "slow_low", "dew": "heavy"}]
    cases = []
    t_py = []
    py = []
    for k, (a, b) in enumerate(pairs):
        A, B = ({x: teams[t][x] for x in ("name", "order", "plan", "attack") if teams[t].get(x)} for t in (a, b))
        v = teams[a]["home_venue"]
        t = time.time()
        s = summarize(sim_match(P, A, B, v, n=N, seed=k + 1, conditions=conds[k], home="A"), A, B)
        t_py.append((time.time() - t) * 10000 / N)
        cases.append({"A": A, "B": B, "venue": v, "home": "A", "n": N, "conditions": conds[k]})
        py.append(s)
    ref = PROC / "parity_py.json"
    ref.write_text(json.dumps({"cases": cases}))
    out = PROC / "parity_js.json"
    subprocess.run(["node", str(ROOT / "models/ipl/parity.js"), str(ref), str(out)], check=True)
    js = json.loads(out.read_text())
    rows = []
    worst = 0.0
    for c, s_py, s_js in zip(cases, py, js["cases"]):
        def cmp(label, a, b, sd):
            nonlocal worst
            se = sd * np.sqrt(2.0 / N)
            z = (a - b) / se if se > 0 else 0.0
            worst = max(worst, abs(z))
            rows.append({"case": f"{c['A']['name']} v {c['B']['name']}", "metric": label, "py": a, "js": b, "z": z})
        p = s_py["p_win_A"]
        cmp("p_win_A", p, s_js["p_win_A"], np.sqrt(p * (1 - p)))
        for side in ("A", "B"):
            cmp(f"{side} total_mean", s_py[side]["total_mean"], s_js[side]["total_mean"], s_py[side]["total_sd"])
            cmp(f"{side} wkts_mean", s_py[side]["wkts_mean"], s_js[side]["wkts_mean"], 2.0)
            cmp(f"{side} sixes_mean", s_py[side]["sixes_mean"], s_js[side]["sixes_mean"], 3.0)
            cmp(f"{side} pp_mean", s_py[side]["pp_mean"], s_js[side]["pp_mean"], 15.0)
            # per-player runs for the top 4 batters (T20 individual scores are roughly exponential: sd ~ mean)
            for pid in c[side]["order"][:4]:
                a, b = s_py[side]["players"][pid]["runs_mean"], s_js[side]["players"][pid]["runs_mean"]
                cmp(f"{side} {pid} runs_mean", a, b, max(a, 5.0))
            for pl in (c[side].get("attack") or c[side]["plan"])[:3]:
                pid = pl["id"]
                a, b = s_py[side]["players"][pid]["wkts_mean"], s_js[side]["players"][pid]["wkts_mean"]
                cmp(f"{side} {pid} wkts_mean", a, b, 0.9)
    zs = np.array([r["z"] for r in rows])
    res = {"n_sims_each": N, "cases": len(cases), "comparisons": len(rows), "max_abs_z": float(np.abs(zs).max()),
           "share_abs_z_gt_2": float(np.mean(np.abs(zs) > 2)), "mean_abs_z": float(np.mean(np.abs(zs))),
           "py_sec_per_10k": float(np.mean(t_py)), "js_sec_per_10k_node": float(np.median(js["timings"])),
           "rows": rows, "fit_gap": gap, "pass": bool(np.abs(zs).max() < 4.5 and np.mean(np.abs(zs) > 2) < 0.12 and (gap is None or gap < CLOSE))}
    (PROC / "parity.json").write_text(json.dumps(res, indent=1))
    print(f"parity: {len(rows)} comparisons, max|z|={res['max_abs_z']:.2f}, share|z|>2={res['share_abs_z_gt_2']:.3f}, "
          f"py {res['py_sec_per_10k']:.2f}s/10k, js {res['js_sec_per_10k_node']:.2f}s/10k, "
          + (f"widest gap to the fit {gap:.4f}, " if gap is not None else "") + f"pass={res['pass']}")
    return res


if __name__ == "__main__":
    main()
