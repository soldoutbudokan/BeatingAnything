"""Simulate every held-out Test in a fold's window with ratings frozen at the cut-off.

Each match gets the real XIs (batting order as they appeared), each bowler's real share of the overs by ball-age
phase, the home side as A, and role priors for players the fold has no rating for. Two runs per match: pre-toss
(half the sims each way) and toss-known (the real side batting first).

    python -m models.intl.backtest sim <variant> [fold ...] [--name NAME] [--n 3000] [--cli PATH]

A simulator variant is a function edit(sim_params, fold) that changes the parameters in place (or returns new
ones) and/or another sim_cli.js; its results are saved as sim_<name>.parquet next to the fold's fit.
A per-match hook job_edit(job, row, fold) (--job-edit) may change each job's opts (team offsets, home scale) in
place or return a new job; row is the match's facts (a dict, with "variant"). Both runs of a match get the call.
"""
# %% imports
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl import config
from models.intl.backtest import folds
from models.intl.team import share_plan

CLI = config.ROOT / "models" / "intl" / "sim_cli.js"
SLOT = ["open", "open", "top", "top", "middle", "middle", "middle", "lower", "lower", "tail", "tail"]
QS = (5, 25, 50, 75, 95)


# %% runner
def run_jobs(params_path, jobs, cli=CLI, procs=3):
    """Run jobs through a sim_cli.js under node, split over processes. Returns {id: result}."""
    if not jobs:
        return {}
    procs = max(1, min(procs, len(jobs)))
    with tempfile.TemporaryDirectory() as td:
        running = []
        for k in range(procs):
            jp, op = Path(td) / f"jobs{k}.json", Path(td) / f"out{k}.json"
            jp.write_text(json.dumps({"params": str(params_path), "jobs": jobs[k::procs]}))
            running.append((subprocess.Popen(["nice", "node", str(cli), str(jp), str(op)]), op))
        out = {}
        for pr, op in running:
            if pr.wait() != 0:
                raise RuntimeError(f"{cli} failed")
            for r in json.loads(op.read_text())["results"]:
                out[r["id"]] = r
    return out


# %% jobs
def held_out(lo, hi, proc=None):
    """Live processed matches in [lo, hi), full-length only, and their deliveries."""
    proc = Path(proc or folds.LIVE / "test")
    m = pd.read_parquet(proc / "matches.parquet")
    m = m[(m["date"] >= lo) & (m["date"] < hi) & (~m["reduced"])].sort_values("date")
    f = pd.read_parquet(proc / "frame.parquet", columns=["match_id", "date", "inn", "bat_team", "bowl_team", "batter", "bowler",
                                                         "bat_pos", "phase", "legal"])
    return m, f[f["match_id"].isin(m["match_id"])], pd.read_parquet(proc / "styles.parquet")


def build_jobs(sp, m, f, styles, fold, n=3000):
    """Simulation jobs (pre-toss and toss-known) and one row of facts per match."""
    spin = styles["bowl_group"].eq("spin").to_dict()
    order_of = {k: g.sort_values(["inn", "bat_pos"])["batter"].tolist()
                for k, g in f.drop_duplicates(["match_id", "bat_team", "batter"]).groupby(["match_id", "bat_team"], observed=True)}
    lg = f[f["legal"]]
    use = lg.groupby(["match_id", "bowl_team", "bowler", "phase"], observed=True).size().rename("b").reset_index()
    use = use.merge(lg.groupby(["match_id", "bowl_team", "phase"], observed=True).size().rename("tb").reset_index(),
                    on=["match_id", "bowl_team", "phase"])
    allb = lg.groupby(["match_id", "bowl_team", "bowler"], observed=True).size().rename("b").reset_index()
    allb = allb.merge(lg.groupby(["match_id", "bowl_team"], observed=True).size().rename("tb").reset_index(), on=["match_id", "bowl_team"])
    share_all = {(a, str(b), c): x / y for a, b, c, x, y in zip(allb["match_id"], allb["bowl_team"], allb["bowler"], allb["b"], allb["tb"])}
    jobs, rows = [], []
    for r in m.itertuples():
        inns, players = json.loads(r.innings), json.loads(r.players)
        if len(inns) < 2 or any(len(players.get(t, [])) < 11 for t in (r.team1, r.team2)):
            continue
        a, b = (r.team2, r.team1) if r.team2 == r.country else (r.team1, r.team2)   # home side is A
        spec, unk = {}, 0
        for t in (a, b):
            seen = order_of.get((r.match_id, t), [])
            order = (seen + [p for p in players[t] if p not in seen])[:11]
            u = use[(use["match_id"] == r.match_id) & (use["bowl_team"].astype(str) == t)]
            q = {}
            for bw, g in u.groupby("bowler"):
                v = [0.0, 0.0, 0.0]
                for ph, bb, tb in zip(g["phase"], g["b"], g["tb"]):
                    v[int(ph)] = bb / tb
                if bw in order:
                    q[bw] = v
            if len(q) < 2:
                spec = None
                break
            roles = {}
            for k, p in enumerate(order):
                if p not in sp["batters"] or (p in q and p not in sp["bowlers"]):
                    sh = share_all.get((r.match_id, t, p), 0.0)
                    grp = "spin" if spin.get(p, False) else "pace"
                    roles[p] = {"bat": SLOT[k], "bowl": f"{grp}_{'front' if sh >= 0.17 else ('reg' if sh >= 0.07 else 'part')}"}
                    unk += 1
            spec[t] = {"name": t, "order": order, "plan": share_plan(q), "roles": roles}
        if not spec:
            continue
        home = "A" if a == r.country else None
        first = inns[0]["team"]
        opts = {"venue": r.venue if r.venue in sp["venues"] else None, "country": r.country if r.country in sp["env"] else "_default",
                "home": home, "batFirst": None}
        jobs.append({"id": str(r.match_id), "A": spec[a], "B": spec[b], "n": n, "seed": 17 + len(jobs), "opts": opts})
        jobs.append({"id": str(r.match_id) + "|toss", "A": spec[a], "B": spec[b], "n": n, "seed": 9017 + len(jobs),
                     "opts": dict(opts, batFirst="A" if first == a else "B")})
        res = "draw" if r.result == "draw" else ("tie" if r.result == "tie" else ("A" if r.winner == a else "B"))
        rows.append({"match_id": str(r.match_id), "date": r.date, "A": a, "B": b, "country": r.country, "venue": r.venue, "home": home,
                     "first": "A" if first == a else "B", "res": res, "unrated": unk, "fold": fold,
                     "t1A": next((x["runs"] for x in inns if x["team"] == a), np.nan),
                     "t1B": next((x["runs"] for x in inns if x["team"] == b), np.nan),
                     "runs": sum(x["runs"] for x in inns), "overs": r.m_legal / 6.0})
    return jobs, pd.DataFrame(rows)


def collect(rows, res):
    """Add the simulated summaries to the match rows: p_* pre-toss, q_* toss-known, first-innings moments."""
    for suffix, pre in (("", "p"), ("|toss", "q")):
        for k in ("A", "B", "draw"):
            rows[f"{pre}_{k}"] = [res[i + suffix]["summary"][f"p_{k}"] for i in rows["match_id"]]
    for side in ("A", "B"):
        s = [res[i]["summary"][side] for i in rows["match_id"]]
        rows[f"x_t1{side}"] = [x["t1_mean"] for x in s]
        rows[f"sd_t1{side}"] = [x["t1_sd"] for x in s]
        for j, q in enumerate(QS):
            rows[f"q{q:02d}_t1{side}"] = [x["t1_q"][j] for x in s]
    rows["x_runs"] = [res[i]["summary"]["match_runs"] for i in rows["match_id"]]
    rows["x_overs"] = [res[i]["summary"]["overs_mean"] for i in rows["match_id"]]
    return rows


# %% run a fold
def apply_job_edit(jobs, rows, fold, job_edit, variant=None):
    """Call job_edit(job, row, fold) on every job (pre-toss and toss-known runs of a match get the same row)."""
    if job_edit is None:
        return jobs
    by = {r["match_id"]: dict(r, variant=variant) for r in rows.to_dict("records")}
    return [job_edit(j, by[j["id"].split("|")[0]], fold) or j for j in jobs]


def simulate_fold(variant, fold, name="base", edit=None, cli=CLI, n=3000, months=folds.MONTHS, base=None, procs=3, force=False,
                  job_edit=None):
    """Simulate a fold's held-out Tests with the variant's sim parameters (edited by `edit` if given), per-match
    options (job_edit) and the given simulator CLI. Writes and returns <variant>/<fold>/sim_<name>.parquet."""
    d = folds.fold_dir(variant, fold, base)
    out = d / f"sim_{name}.parquet"
    if out.exists() and not force:
        return pd.read_parquet(out)
    sp_path = d / "sim_params.json"
    sp = json.loads(sp_path.read_text())
    if edit is not None:
        sp = edit(sp, fold) or sp
        sp_path = d / f"sim_params_{name}.json"
        sp_path.write_text(json.dumps(sp, separators=(",", ":")))
    lo, hi = folds.window(fold, months)
    m, f, styles = held_out(lo, hi)
    jobs, rows = build_jobs(sp, m, f, styles, fold, n)
    jobs = apply_job_edit(jobs, rows, fold, job_edit, variant)
    rows = collect(rows, run_jobs(sp_path, jobs, Path(cli), procs))
    rows["variant"], rows["sim"] = variant, name
    rows.to_parquet(out, index=False)
    print(f"[{variant}/{fold}] {len(rows)} matches simulated ({name}); unrated player slots {int(rows['unrated'].sum())}", flush=True)
    return rows


def load_sims(variant, name="base", fold_list=None, base=None):
    """Every fold's simulations of a variant, one row per match (a match in two windows keeps the earlier fold)."""
    out = [pd.read_parquet(folds.fold_dir(variant, f, base) / f"sim_{name}.parquet") for f in fold_list or folds.FOLDS]
    return pd.concat(out, ignore_index=True).drop_duplicates("match_id").sort_values("date").reset_index(drop=True)
