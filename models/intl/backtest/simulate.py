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
from models.intl import plans as bowling_plans
from models.intl.backtest import folds
from models.intl.config import TYPES6
from models.intl.prep import night_matches
from models.intl.team import share_plan

CLI = config.ROOT / "models" / "intl" / "sim_cli.js"
QS = (5, 25, 50, 75, 95)
FRONT, REGULAR = 0.17, 0.07     # share of the side's overs that makes an unrated man a front-line or a regular bowler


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


class Before:
    """Each bowler's usual share of his side's overs on the morning of a Test, by the live build's rule (models/intl/plans.py):
    team.usual_share, with the spin factors of the part of the world fitted on matches before the fold's cut-off."""

    def __init__(self, cut=None, proc=None, table=None):
        d = bowling_plans.table(proc) if table is None else table
        f = bowling_plans.spin_factors(d, cut) if cut is not None else None
        w = bowling_plans.weights(d, f)
        self.known = {}
        for m, t, p, u in zip(d["match_id"], d["side"], d["player"], w):
            if u.sum() > 0:
                self.known.setdefault((m, t), {})[p] = u.tolist()

    def shares(self, match_id, side, order):
        """{id: [new ball, middle, old ball]} for the men of `order` expected to bowl."""
        q = self.known.get((match_id, side), {})
        return {p: q[p] for p in order if p in q}


class Slots:
    """Each man's usual place in the batting order on the morning of a match, by the live build's rule (models/intl/team.py): his mean place over
    his last ten first innings for the side. A man who has yet to bat has the place the match gave him, as a team sheet would show it."""

    def __init__(self, f, last=10):
        x = f.drop_duplicates(["match_id", "bat_team", "batter"])
        x = x[x["inn"] == x.groupby(["match_id", "bat_team"], observed=True)["inn"].transform("min")]
        x = x.sort_values(["date", "match_id"], kind="stable")
        p = x.groupby(["bat_team", "batter"], observed=True, sort=False)["bat_pos"]
        self.past = {}
        for (t, b), g in x.assign(m=p.transform(lambda s: s.shift().rolling(last, min_periods=1).mean())).groupby(["bat_team", "batter"], observed=True, sort=False):
            self.past[str(t), b] = g["date"].to_numpy(), g["m"].to_numpy(), float(g["bat_pos"].tail(last).mean())

    def place(self, side, man, date):
        """Before `date`; None if he has not batted in a first innings by then."""
        if (side, man) not in self.past:
            return None
        d, m, now = self.past[side, man]
        i = int(np.searchsorted(d, np.datetime64(date)))           # his first innings from that day on
        v = m[i] if i < len(d) else now
        return None if np.isnan(v) else float(v)

    def order(self, side, date, seen):
        """seen: the eleven in the order the match had them."""
        place = {p: self.place(side, p, date) for p in seen}
        key = {p: (k + 1.0 if place[p] is None else place[p], k) for k, p in enumerate(seen)}
        return sorted(seen, key=lambda p: key[p])


def slots(key, proc=None):
    """The usual places of every man of a format."""
    return Slots(pd.read_parquet(Path(proc or folds.LIVE / key) / "frame.parquet", columns=["match_id", "date", "inn", "bat_team", "batter", "bat_pos"]))


def facts(styles, own=None):
    """What a man without a rating takes with him into the simulator: his batting hand, his bowling type, and what his age and his
    records in other cricket are worth (own: the fold's newcomers.json), as far as each is known."""
    known = {"hand": styles["bat_hand"].dropna().to_dict(), "sub": {p: x for p, x in styles["bowl_subtype"].items() if x in TYPES6}, "own": own or {}}
    return lambda p: {a: q[p] for a, q in known.items() if p in q}


def newcomers(d):
    """The men in the fold's newcomers.json, or nothing for a fold built before 22 December 2026."""
    p = Path(d) / "newcomers.json"
    return json.loads(p.read_text())["men"] if p.exists() else {}


def build_jobs(sp, m, f, styles, fold, n=3000, before=None, own=None, slots=None):
    """Simulation jobs (pre-toss and toss-known) and one row of facts per match. before (Before): plans and the roles of
    unrated bowlers from earlier matches; None: from the overs of the match itself. slots (Slots): batting orders from earlier matches; None: the
    match's own. own: the fold's newcomers.json."""
    spin = styles["bowl_group"].eq("spin").to_dict()
    known = facts(styles, own)
    night = night_matches(m)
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
            order = slots.order(t, r.date, order) if slots else order
            q = {}
            if before is not None:
                q = before.shares(r.match_id, t, order)
            else:
                u = use[(use["match_id"] == r.match_id) & (use["bowl_team"].astype(str) == t)]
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
                    sh = share_all.get((r.match_id, t, p), 0.0) if before is None else sum(q.get(p, [0.0])) / 3
                    grp = "spin" if spin.get(p, False) else "pace"
                    roles[p] = {"bat": config.BAT_SLOT_ROLE[k], "bowl": f"{grp}_{'front' if sh >= FRONT else ('reg' if sh >= REGULAR else 'part')}",
                                **known(p)}
                    unk += 1
            spec[t] = {"name": t, "order": order, "plan": share_plan(q), "roles": roles}
        if not spec:
            continue
        home = "A" if a == r.country else None
        first = inns[0]["team"]
        opts = {"venue": r.venue if r.venue in sp["venues"] else None, "country": r.country if r.country in sp["env"] else "_default",
                "home": home, "batFirst": None, "night": str(r.match_id) in night}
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
                  job_edit=None, plans="before", params=None):
    """Simulate a fold's held-out Tests with the variant's sim parameters (edited by `edit` if given), per-match
    options (job_edit) and the given simulator CLI. plans: "before" (bowling plans and batting orders from earlier matches) or
    "real" (the match's own). params: start from the saved sim_params_<params>.json instead of the fold's own. Writes and returns
    <variant>/<fold>/sim_<name>.parquet."""
    if plans not in ("before", "real"):
        raise ValueError(f"unknown plans: {plans}")
    d = folds.fold_dir(variant, fold, base)
    out = d / f"sim_{name}.parquet"
    if out.exists() and not force:
        return pd.read_parquet(out)
    sp_path = d / (f"sim_params_{params}.json" if params else "sim_params.json")
    sp = json.loads(sp_path.read_text())
    if edit is not None:
        sp = edit(sp, fold) or sp
        sp_path = d / f"sim_params_{name}.json"
        sp_path.write_text(json.dumps(sp, separators=(",", ":")))
    lo, hi = folds.window(fold, months)
    m, f, styles = held_out(lo, hi)
    known = (Before(folds.cut_of(fold)), newcomers(d), slots("test")) if plans == "before" else (None, newcomers(d))
    jobs, rows = build_jobs(sp, m, f, styles, fold, n, *known)
    jobs = apply_job_edit(jobs, rows, fold, job_edit, variant)
    rows = collect(rows, run_jobs(sp_path, jobs, Path(cli), procs))
    rows["variant"], rows["sim"], rows["plans"] = variant, name, plans
    rows.to_parquet(out, index=False)
    print(f"[{variant}/{fold}] {len(rows)} matches simulated ({name}); unrated player slots {int(rows['unrated'].sum())}", flush=True)
    return rows


def load_sims(variant, name="base", fold_list=None, base=None):
    """Every fold's simulations of a variant, one row per match (a match in two windows keeps the earlier fold)."""
    out = [pd.read_parquet(folds.fold_dir(variant, f, base) / f"sim_{name}.parquet") for f in fold_list or folds.FOLDS]
    return pd.concat(out, ignore_index=True).drop_duplicates("match_id").sort_values("date").reset_index(drop=True)
