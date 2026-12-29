"""Simulate every held-out Test in a fold's window with ratings frozen at the cut-off.

Each match gets the real XIs (batting order as they appeared), the home side as A, and role priors for players the
fold has no rating for. Two runs per match: pre-toss (half the sims each way) and toss-known (the real side batting
first). Bowling plans come from each side's earlier Tests, by the live build's rule (Before). Until 22 December 2026
they were each bowler's real share of the overs in the match itself, which no forecast can know and which the result
shapes; --plans real still gives that, to reproduce the reports written before then.

    python -m models.intl.backtest sim <variant> [fold ...] [--name NAME] [--n 3000] [--cli PATH] [--plans before|real]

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
from models.intl import workload
from models.intl.backtest import folds
from models.intl.config import FORMATS, TYPES6
from models.intl.orders import eleven, order_seen, slots
from models.intl.plans import FIRST, RULE, Before
from models.intl.prep import night_matches
from models.intl.team import plan_of

CLI = config.ROOT / "models" / "intl" / "sim_cli.js"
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


def facts(styles, own=None):
    """What a man without a rating takes with him into the simulator: his batting hand, his bowling type, and what his age and his
    records in other cricket are worth (own: the fold's newcomers.json), as far as each is known."""
    known = {"hand": styles["bat_hand"].dropna().to_dict(), "sub": {p: x for p, x in styles["bowl_subtype"].items() if x in TYPES6}, "own": own or {}}
    return lambda p: {a: q[p] for a, q in known.items() if p in q}


def newcomers(d):
    """The men in the fold's newcomers.json, or nothing for a fold built before 22 December 2026."""
    p = Path(d) / "newcomers.json"
    return json.loads(p.read_text())["men"] if p.exists() else {}


def new_men(sp, order, bowls, spin, known):
    """{man: what the simulator needs of one without a rating}: his roles by where he bats, as the fit has a newcomer's, and the facts known of him."""
    return {p: {"bat": config.BAT_SLOT_ROLE[k], "bowl": workload.new_role(k + 1, spin.get(p, False)), **known(p)}
            for k, p in enumerate(order) if p not in sp["batters"] or (p in bowls and p not in sp["bowlers"])}


def with_named(m, named):
    """Matches with the elevens of `named` ({(match, side): eleven}) as their team sheets."""
    if named is None:
        return m
    sheet = lambda r: json.dumps({t: named.get((str(r.match_id), t), xi) for t, xi in json.loads(r.players).items()})
    return m.assign(players=[sheet(r) for r in m.itertuples()])


def build_jobs(sp, m, f, styles, fold, n=3000, before=None, own=None, slots=None):
    """Simulation jobs (pre-toss and toss-known) and one row of facts per match. before (plans.Before): bowling plans from earlier matches;
    None: from the overs of the match itself. slots (orders.Slots): batting orders from earlier matches; None: the match's own. own: the
    fold's newcomers.json."""
    spin = styles["bowl_group"].eq("spin").to_dict()
    known = facts(styles, own)
    night = night_matches(m)
    seen, got = order_seen(f), workload.bowled(f, "test") if before is None else {}
    jobs, rows = [], []
    for r in m.itertuples():
        inns = json.loads(r.innings)
        if len(inns) < 2 or any(len(eleven(r, t)) < 11 for t in (r.team1, r.team2)):
            continue
        a, b = (r.team2, r.team1) if r.team2 == r.country else (r.team1, r.team2)   # home side is A
        spec, unk = {}, 0
        for t in (a, b):
            xi, here = eleven(r, t), seen.get((str(r.match_id), t), [])
            order = slots.order(t, r.date, xi) if slots else [p for p in here if p in xi] + [p for p in xi if p not in here]
            q = before.shares(r.match_id, t, order) if before is not None else {p: v for p, v in got.get((str(r.match_id), t), {}).items() if p in xi}
            plan = plan_of(FORMATS["test"], q)
            if len(plan) < 2:
                spec = None
                break
            roles = new_men(sp, order, {x["id"] for x in plan}, spin, known)
            unk += len(roles)
            spec[t] = {"name": t, "order": order, "plan": plan, "roles": roles, **({} if slots else {"kept": True})}
        if not spec:
            continue
        home = "A" if a == r.country else None
        first = inns[0]["team"]
        opts = {"venue": r.venue if r.venue in sp["venues"] else None, "country": r.country if r.country in sp["env"] else "_default",
                "home": home, "batFirst": None, "night": str(r.match_id) in night}
        jobs.append({"id": str(r.match_id), "A": spec[a], "B": spec[b], "n": n, "seed": 17 + len(jobs), "opts": opts})
        jobs.append({"id": str(r.match_id) + "|toss", "A": spec[a], "B": spec[b], "n": n, "seed": 9017 + len(jobs),
                     "opts": dict(opts, batFirst="A" if first == a else "B", toss=r.toss_decision if r.toss_decision in ("bat", "field") else None)})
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
def saved(out, params):
    """A fold's saved simulations, unless the parameters they were made from have changed since (`made_from`, kept from 23 December 2026 on)."""
    rows = pd.read_parquet(out)
    if "made_from" in rows and params.exists() and set(rows["made_from"]) != {config.file_stamp(params)}:
        raise RuntimeError(f"{out} was made from other parameters than {params.name} now holds: simulate again with --force")
    return rows


def apply_job_edit(jobs, rows, fold, job_edit, variant=None):
    """Call job_edit(job, row, fold) on every job (pre-toss and toss-known runs of a match get the same row)."""
    if job_edit is None:
        return jobs
    by = {r["match_id"]: dict(r, variant=variant) for r in rows.to_dict("records")}
    return [job_edit(j, by[j["id"].split("|")[0]], fold) or j for j in jobs]


def simulate_fold(variant, fold, name="base", edit=None, cli=CLI, n=3000, months=None, base=None, procs=3, force=False,
                  job_edit=None, plans="before", params=None, named=None):
    """Simulate a fold's held-out Tests with the variant's sim parameters (edited by `edit` if given), per-match
    options (job_edit) and the given simulator CLI. plans: "before" (bowling plans and batting orders from earlier matches) or
    "real" (the match's own). params: start from the saved sim_params_<params>.json instead of the fold's own. named: {(match, side): eleven}, elevens in
    place of the ones that played (models/intl/backtest/two_ways.py). Writes and returns
    <variant>/<fold>/sim_<name>.parquet."""
    if plans not in ("before", "real"):
        raise ValueError(f"unknown plans: {plans}")
    d = folds.fold_dir(variant, fold, base)
    out, sp_path = d / f"sim_{name}.parquet", d / (f"sim_params_{params}.json" if params else "sim_params.json")
    if out.exists() and not force:
        return saved(out, sp_path)
    sp, source = json.loads(sp_path.read_text()), config.file_stamp(sp_path)
    if edit is not None:
        sp = edit(sp, fold) or sp
        sp_path = d / f"sim_params_{name}.json"
        sp_path.write_text(json.dumps(sp, separators=(",", ":")))
    lo, hi = folds.window(fold, months)
    m, f, styles = held_out(lo, hi)
    m, asked = with_named(m, named), None if named is None else workload.table("test", FIRST, named=named)
    known = (Before("test", folds.cut_of(fold), d=asked), newcomers(d), slots("test")) if plans == "before" else (None, newcomers(d))
    jobs, rows = build_jobs(sp, m, f, styles, fold, n, *known)
    jobs = apply_job_edit(jobs, rows, fold, job_edit, variant)
    rows = collect(rows, run_jobs(sp_path, jobs, Path(cli), procs))
    rows["variant"], rows["sim"], rows["plans"], rows["rule"], rows["made_from"] = variant, name, plans, RULE, source
    rows.to_parquet(out, index=False)
    print(f"[{variant}/{fold}] {len(rows)} matches simulated ({name}); unrated player slots {int(rows['unrated'].sum())}", flush=True)
    return rows


def load_sims(variant, name="base", fold_list=None, base=None):
    """Every fold's simulations of a variant, one row per match (a match in two windows keeps the earlier fold)."""
    out = [pd.read_parquet(folds.fold_dir(variant, f, base) / f"sim_{name}.parquet") for f in fold_list or folds.FOLDS]
    return pd.concat(out, ignore_index=True).drop_duplicates("match_id").sort_values("date").reset_index(drop=True)
