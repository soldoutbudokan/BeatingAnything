"""Does the simulator price a delivery as the fit does? Real sides play simulated matches with the men's own numbers set to nothing; every
delivery's match state is then rebuilt from the raw counts, put through the fit's own design (models/intl/prep.py, models/intl/fit.py),
and the chances of the eleven outcomes compared with those the simulator used. What is left out is each man's own part, a plain sum.

    python -m models.intl.parity odi test       the build in data/processed/intl/<format>
"""
# %% imports
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl import prep
from models.intl.config import CLASSES, FORMATS, K, REF, REM4_EDGES, RR4_EDGES
from models.intl.fit import build_design, predict_eta, probs_from_eta
from models.intl.ratings import BAT_BLOCKS, BOWL_BLOCKS, Model

CLI = Path(__file__).with_name("sim_cli.js")
CLOSE = 0.03      # log-odds: the parameter file rounds each of some fifteen terms to three decimals
SHARED = {"sub", "sub_lhb", "sub_ph", "tail", "pair", "farm", "venue_spin", "comp_spin", "cs_spin", "gs_spin", "mo_spin", "spell"}   # rows of a man's kind, not his own


# %% the matches
def sides(f, sp, matches, seed=0):
    """Jobs: the line-ups, bowling, ground and host of `matches` recent matches of frame f, as far as the parameters know the men."""
    rng, out = np.random.default_rng(seed), []
    ids = f["match_id"].astype(str)
    last = ids.drop_duplicates().tolist()[-6 * matches:]
    for mid in rng.permutation(last)[:matches]:
        d = f[ids == mid]
        teams = d["bat_team"].astype(str).drop_duplicates().tolist()
        if len(teams) < 2:
            continue
        job = {"id": mid, "opts": {"venue": v if (v := str(d["venue"].iloc[0])) in sp["venues"] else None, "country": str(d["country"].iloc[0]), "batFirst": "A", "night": bool(d["night"].iloc[0]),
                                    "toss": ("bat", "field")[len(out) % 2]}}
        for side, t in zip("AB", teams):
            bat, bowl = d[d["bat_team"].astype(str) == t], d[d["bowl_team"].astype(str) == t]
            order = [p for p in bat.groupby("batter")["bat_pos"].min().sort_values().index if p in sp["batters"]]
            order += [p for p in bowl["bowler"].drop_duplicates() if p in sp["batters"] and p not in order]
            order += [p for p in sp["batters"] if p not in order][:max(0, 11 - len(order))]
            use = bowl[bowl["bowler"].isin(set(sp["bowlers"]))].groupby(["bowler", "phase"]).size().unstack(fill_value=0).reindex(columns=[0, 1, 2], fill_value=0)
            use = use.loc[use.sum(axis=1).sort_values(ascending=False).index[:7]]
            use = use if len(use) >= 5 else pd.DataFrame(1, index=list(sp["bowlers"])[:6], columns=[0, 1, 2])
            names = ("nb", "mid", "old") if sp["fmt"] == "test" else ("pp", "mid", "death")
            job[side] = {"name": t, "order": order[:11], "plan": [{"id": p, **{n: int(np.ceil(v / 6)) for n, v in zip(names, r)}} for p, r in zip(use.index, use.to_numpy())]}
        job["opts"]["home"] = "A" if teams[0] == job["opts"]["country"] else "B" if teams[1] == job["opts"]["country"] else None
        out.append(job)
    return out


def bare(sp):
    """The parameters with every man at nothing and no chance of a day of his own: the match state, the setting and his kind are left."""
    z = [0.0] * K
    sp = {**sp, "swings": None, "shock": {**sp["shock"], **{k: [[0.0, 0.0], [0.0, 0.0]] for k in sp["shock"] if k.startswith("L_")}}}
    sp["batters"] = {p: {**{k: z for k in ("b", "pp", "de", "sp", "ea", "aw")}, **{k: v[k] for k in ("hand", "tl", "ro") if k in v}} for p, v in sp["batters"].items()}
    sp["bowlers"] = {p: {**{k: z for k in ("b", "pp", "de", "lh", "aw")}, "sub": v["sub"], "spin": v["spin"]} for p, v in sp["bowlers"].items()}
    return sp


# %% the simulator's deliveries as a frame
def frame(key, jobs, results, sp, M, overs):
    """(deliveries with every column the design reads, the simulator's chances for each)."""
    rows = []
    for job, r in zip(jobs, results):
        log = np.asarray(r["diag"]["balls"], float)
        starts = np.concatenate([[True], (np.diff(log[:, 0]) != 0) | (np.diff(log[:, 1]) < 0)])      # a new innings, or a new match
        inn = np.cumsum(starts) - 1
        sim = np.cumsum(starts & (log[:, 0] == 1)) - 1
        side = np.asarray([x[1] for x in r["diag"]["inn"]])[inn]                       # 1: A bats
        b = pd.DataFrame(log[:, :9], columns=["inn", "over", "stk", "nst", "bowl", "legal_before", "c", "runs_bat", "runs_total"]).astype(int)
        b["match_id"] = [f"{job['id']}#{s}" for s in sim]
        order = {1: job["A"]["order"], 0: job["B"]["order"]}
        plan = {1: list(dict.fromkeys(x["id"] for x in job["B"]["plan"])), 0: list(dict.fromkeys(x["id"] for x in job["A"]["plan"]))}
        b["batter"] = [order[s][i] for s, i in zip(side, b["stk"])]
        b["non_striker"] = [order[s][i] for s, i in zip(side, b["nst"])]
        b["bowler"] = [plan[s][i] for s, i in zip(side, b["bowl"])]
        b["bat_team"] = np.where(side == 1, job["A"]["name"], job["B"]["name"])
        b["bowl_team"] = np.where(side == 1, job["B"]["name"], job["A"]["name"])
        b["country"], b["venue"], b["night"] = job["opts"]["country"], job["opts"]["venue"] or "", job["opts"]["night"]     # "": a ground the parameters leave out
        b["chose"] = {"bat": 1, "field": 0}.get(job["opts"].get("toss"), -1)
        for i, p in enumerate(CLASSES):
            b["p_" + p] = log[:, 9 + i]
        rows.append(b)
    b = pd.concat(rows, ignore_index=True)
    b["cls"] = np.asarray(CLASSES)[b["c"]]
    b["legal"] = ~b["cls"].isin(["wide", "noball"])
    out = pd.Series(np.concatenate([np.asarray(r["diag"]["balls"], float)[:, 9 + len(CLASSES)] for r in results]) > 0, b.index).astype(int)     # off a wide too
    before = lambda v, by: v.groupby([b[c] for c in by]).cumsum() - v
    side = ["match_id", "inn"]
    b["wkts_before"], b["score_before"] = before(out, side), before(b["runs_total"], side)
    b["bf_before"] = before((b["cls"] != "wide").astype(int), [*side, "batter"])
    b["brun_before"] = before(b["runs_bat"], [*side, "batter"])
    b["bowl_legal_before"] = before(b["legal"].astype(int), [*side, "bowler"])
    b["m_legal_before"] = before(b["legal"].astype(int), ["match_id"])
    done = b.groupby([*side, "bat_team"], sort=False)["runs_total"].sum().reset_index()
    lead0 = {(r.match_id, r.inn): sum((1 if x.bat_team == r.bat_team else -1) * x.runs_total for x in g.itertuples() if x.inn < r.inn)
             for _, g in done.groupby("match_id") for r in g.itertuples()}
    lead0 = pd.Series([lead0[k] for k in zip(b["match_id"], b["inn"])], index=b.index)
    b["lead_before"] = lead0 + b["score_before"]
    b["target"] = np.where(b["inn"] == (2 if key == "odi" else 4), 1.0 - lead0, np.nan)
    b["year"], b["date"] = M.idx["years"][-1], pd.Timestamp("2030-01-01")
    for c, v in prep.match_state(b, key).items():
        b[c] = v
    if key == "odi":
        b["free_hit"] = prep.free_hits(b)
        b["pp_type"] = 0
    else:
        b["rem_ov"] = rem = np.maximum(overs - b["m_legal_before"] / 6.0, 1.0)
        rr = ((b["target"] - b["score_before"]) / rem).fillna(0)
        b["rr4_b"] = np.where(b["inn"] == 4, prep.bucket(rr, RR4_EDGES) * 4 + prep.bucket(rem, REM4_EDGES), -1)
    b["bat_home"], b["bowl_home"] = b["bat_team"] == b["country"], b["bowl_team"] == b["country"]
    b["comp_season"] = b["country"].map({c: M.env(c)["season"] for c in b["country"].unique()}).astype(str)
    b["bat_hand"] = b["batter"].map({p: v["hand"] for p, v in sp["batters"].items()})
    b["bowl_subtype"] = b["bowler"].map({p: v["sub"] for p, v in sp["bowlers"].items()})
    b["bowl_spin"] = b["bowler"].map({p: bool(v["spin"]) for p, v in sp["bowlers"].items()})
    b["role_bat_row"] = b["batter"].map({p: v.get("ro", 5 if v["tl"] else 0) for p, v in sp["batters"].items()})
    for c, v in prep.crease(b).items():
        b[c] = v
    b["role_ns_row"] = b["non_striker"].map({p: v.get("ro", 5 if v["tl"] else 0) for p, v in sp["batters"].items()})    # as the simulator has it
    for c in ("role_bowl_row", "exp_bat_row", "exp_bowl_row", "age_bat_b", "age_bowl_b", "xb_b", "xw_b"):
        b[c] = 0
    for c in ("xb_a", "xb_o", "xw_a", "xw_o", *(f"{s}_{src}_{x}" for s in "bw" for src in ("FC", "LA", "T20", "ODI", "TEST") for x in "nao")):
        b[c] = 0.0
    return b, b[["p_" + c for c in CLASSES]].to_numpy()


# %% the comparison
def check(key, matches=16, n=4, seed=0, overs=420):
    """Every simulated delivery with the widest gap in log-odds between the simulator's chances of its outcomes and the fit's."""
    fmt = FORMATS[key]
    sp = bare(json.loads((fmt.export / "sim_params.json").read_text()))
    M = Model(key, given=True)
    f = pd.read_parquet(fmt.proc / "frame.parquet", columns=["match_id", "bat_team", "bowl_team", "batter", "bowler", "bat_pos", "phase", "venue", "country", "night"])
    jobs = sides(f, sp, matches, seed)
    with tempfile.TemporaryDirectory() as tmp:
        p, o, q = (Path(tmp) / x for x in ("params.json", "out.json", "jobs.json"))
        p.write_text(json.dumps(sp))
        q.write_text(json.dumps({"params": str(p), "jobs": [{**j, "n": n, "opts": {**j["opts"], "diag": "balls", **({"overs": overs} if key == "test" else {})}} for j in jobs]}))
        subprocess.run(["node", str(CLI), str(q), str(o)], check=True)
        results = json.loads(o.read_text())["results"]
    b, P = frame(key, jobs, results, sp, M, overs)
    W = M.W.copy()
    own = [x for x in M.blocks if (x in BAT_BLOCKS or x in BOWL_BLOCKS or x in M.block_names("bat") + M.block_names("bowl")) and x not in SHARED]
    W[M.cols(own)] = 0.0
    D, X = build_design(b, M.idx, fmt, M.lam)
    if {k: v[:2] for k, v in D.blocks.items()} != {k: v[:2] for k, v in M.blocks.items()}:
        raise SystemExit(f"{key}: the saved fit is from an older design; refit first")
    Q = probs_from_eta(predict_eta(X, np.delete(W, REF, axis=1)))
    if key == "odi":
        Q[b["free_hit"].to_numpy(), CLASSES.index("wicket")] = 0.0            # not out on a free hit, whatever the fit says
        Q = Q / Q.sum(1, keepdims=True)
    b["gap"] = np.abs(np.log(np.maximum(P, 1e-12)) - np.log(np.maximum(Q, 1e-12))).max(1)
    if key == "test":     # the simulator looks at the age of the pitch once an over: a bucket that turns within an over turns after it
        first = b.groupby(["match_id", "inn", "over"])["mo_b"].transform("first")
        b = b[b["mo_b"] == first].reset_index(drop=True)
    gap = b["gap"].to_numpy()
    worst = b.loc[b["gap"].idxmax()]
    print(f"{key}: {len(b):,} simulated deliveries of {b['match_id'].nunique()} matches; widest gap {gap.max():.4f}, average {gap.mean():.4f}"
          + ("" if gap.max() < CLOSE else f"; worst at {worst.drop(labels=['p_' + c for c in CLASSES]).to_dict()}"))
    return b


def main(key):
    """A step of the build: stops it if any delivery is further off than rounding explains, and leaves parity.json beside the fit."""
    gap = check(key)["gap"]
    if gap.max() >= CLOSE:
        raise SystemExit(f"{key}: the simulator and the fit disagree")
    (FORMATS[key].proc / "parity.json").write_text(json.dumps({"deliveries": len(gap), "widest": round(float(gap.max()), 5), "average": round(float(gap.mean()), 5)}))


if __name__ == "__main__":
    for k in (sys.argv[1:] or ["odi", "test"]):
        main(k)
