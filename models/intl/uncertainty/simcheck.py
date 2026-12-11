"""Bit-identity checks for docs/models/cricket/sim.js: a tiny synthetic parameter set (Test and ODI) that needs
none of the gitignored data, a node runner, and a digest of the simulator's full raw output.

    python -m models.intl.uncertainty.simcheck [path/to/sim_cli.js]     digests of the synthetic fixtures
    python -m models.intl.uncertainty.simcheck compare OLD_CLI [NEW_CLI]  real fixtures (baseline fold h2023a and the
                                                                        published ODI parameters) under two simulators

The digests in GOLDEN were made with sim.js as it was before stream 6 (commit a46787c). With the new options
absent, the simulator must reproduce them exactly.
"""
# %% imports
import hashlib
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CLI = ROOT / "models" / "intl" / "sim_cli.js"
NC = 11
# typical logits against the dot ball: wide, no-ball, byes, wicket, run-out, r0, r1, r2, r3, r4, r6
BASE_T = [-4.6, -5.2, -4.4, -3.9, -7.0, 0.0, -1.4, -3.1, -5.2, -2.5, -5.6]
BASE_O = [-3.6, -5.4, -4.6, -3.6, -5.6, 0.0, -0.3, -2.0, -4.6, -1.6, -3.3]


# %% synthetic parameters (deterministic, no RNG)
def _v(seed, scale=0.05, base=None):
    """An 11-vector of small deterministic values (plus a base vector)."""
    return [round((base[c] if base else 0.0) + scale * math.sin(1.7 * seed + 0.9 * c + 0.3), 6) for c in range(NC)]


def _flat(n_vec, seed, scale=0.05):
    out = []
    for k in range(n_vec):
        out.extend(_v(seed + 0.37 * k, scale))
    return out


def synthetic_params(fmt="test"):
    """A complete sim_params dict of the given format with two teams of 11 rated players ("X", "Y")."""
    test = fmt == "test"
    n_inn, n_ovb = (4, 13) if test else (2, 50)
    over_edges = [0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 120, 140] if test else list(range(50))
    base_vec = BASE_T if test else BASE_O
    base = []
    for i in range(n_inn):
        for o in range(n_ovb):
            for w in range(10):
                base.extend(_v(i + 0.1 * o + 0.01 * w, 0.08, base_vec))
    subs = ["pace_R", "OB", "pace_U", "spin_U"]
    p = {"version": 1, "fmt": fmt, "classes": ["wide", "noball", "byes", "wicket", "runout", "r0", "r1", "r2", "r3", "r4", "r6"],
         "ref_class": 5, "n_inn": n_inn, "max_overs": 0 if test else 50, "max_bowler_overs": 0 if test else 10,
         "over_edges": over_edges, "n_ovb": n_ovb, "base": base, "ipw": _flat(n_inn * 3 * 10, 2.0),
         "bf": _flat(3 * 9, 3.0), "bf_edges": [0, 1, 3, 6, 10, 15, 25, 40, 60], "early_bf": 30 if test else 15,
         "sub": {s: _v(4 + k, 0.1) for k, s in enumerate(subs)}, "sub_lhb": {s: _v(5 + k, 0.03) for k, s in enumerate(subs)},
         "sub_phase": {s: [_v(6 + k + 0.2 * ph, 0.05) for ph in range(3)] for k, s in enumerate(subs)},
         "env": {c: {"all": _v(7 + k, 0.1), "spin": _v(8 + k, 0.1), "ph": [_v(9 + k), [0.0] * NC, _v(10 + k)], "season": None}
                 for k, c in enumerate(["X", "Y", "_default"])},
         "venues": {"ground x": {"base": _v(11, 0.05), "late": _v(12, 0.05), "spin": _v(13, 0.05), "country": "X"}},
         "venue_neutral": {"base": [0.0] * NC, "late": [0.0] * NC, "spin": [0.0] * NC, "country": None},
         "batter_priors": {r: _v(14 + k, 0.05) for k, r in enumerate(["open", "top", "middle", "lower", "tail"])},
         "bowler_priors": {r: _v(15 + k, 0.05) for k, r in enumerate(["pace_part", "pace_reg", "pace_front", "spin_part", "spin_reg", "spin_front"])},
         "team_prior": {t: {"bat": _v(16 + k, 0.03), "bowl": _v(17 + k, 0.03)} for k, t in enumerate(["X", "Y"])},
         "extras": {"wide_runs": {"v": [1, 2, 3, 5], "p": [90, 5, 2, 3]}, "nb_bat": {"v": [0, 1, 2, 3, 4, 6], "p": [70, 15, 4, 1, 8, 2]},
                    "bye_runs": {"v": [1, 2, 3, 4], "p": [60, 10, 5, 25]}, "runout_runs": {"v": [0, 1, 2], "p": [60, 30, 10]},
                    "runout_striker": 0.5},
         "shock": {"dir_r": [0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1], "dir_w": [0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0],
                   "L_match": [[0.06, 0.0], [0.02, 0.03]], "L_inn": [[0.13, 0.0], [-0.01, 0.07]]},
         "conditions": {"pitch": {"normal": {}, "flat": {"all": _v(18, 0.05)}}},
         "batters": {}, "bowlers": {}}
    if test:
        p["ha"] = {"edge": _v(19, 0.04), "edge_spin": _v(20, 0.03)}
        p.update({"mo": _flat(10, 21.0), "mo_spin": _flat(10, 22.0), "mo_edges": [0, 20, 40, 80, 120, 160, 200, 250, 300, 350],
                  "pos12": _flat(30, 23.0), "score1_edges": [250, 350, 450, 550], "lead2_edges": [-200, -100, 0, 100],
                  "lead3": _flat(21, 24.0), "lead3_edges": [-100, 0, 100, 200, 300, 400], "need4": _flat(21, 25.0),
                  "need4_edges": [25, 75, 150, 225, 300, 400], "rr4": _flat(24, 26.0), "rr4_edges": [2.0, 3.0, 4.0, 5.0, 6.0],
                  "rem4_edges": [20, 50, 90], "spell": _flat(10, 27.0), "spell_edges": [0, 4, 8, 12, 16], "tail": _flat(3, 28.0),
                  "avail_q": {"_pooled": [300 + 4 * k for k in range(40)], "X": [320 + 3 * k for k in range(40)]},
                  "flow": {"decl": {"1": [-9.0, 0.5, 1.2, -0.3, 0.4, -0.2], "2": [-6.0, 0.4, 0.8, -0.3, 0.3, -0.2],
                                    "3": [-7.0, 0.6, 1.0, -0.2, -0.3, 0.3]},
                           "follow_on": {"min_lead": 200, "coef": [0.5, 0.8, -0.5, 0.4]},
                           "spell_hazard": {"pace": [0.0, 0.05, 0.1, 0.15, 0.2, 0.3, 0.35, 0.4, 0.5], "spin": [0.0, 0.03, 0.06, 0.1, 0.12, 0.15, 0.2]}}})
    else:
        p["ha"] = {"bat_home": _v(19, 0.03), "bowl_home": _v(20, 0.03), "bat_home_spin": _v(21, 0.02), "bowl_home_spin": _v(22, 0.02)}
        p.update({"chase": _flat(3 * 10, 23.0), "chase_w": _flat(3 * 10 * 3, 24.0), "n_rrr": 10,
                  "rrr_edges": [3.5, 4.5, 5.5, 6.0, 6.5, 7.0, 8.0, 9.0, 10.0]})
    for t, k0 in (("X", 0), ("Y", 50)):
        for i in range(11):
            pid = f"{t}{i}"
            p["batters"][pid] = {"b": _v(30 + k0 + i, 0.15), "pp": _v(31 + k0 + i, 0.02), "de": _v(32 + k0 + i, 0.02),
                                 "sp": _v(33 + k0 + i, 0.05), "ea": _v(34 + k0 + i, 0.05), "aw": _v(35 + k0 + i, 0.03),
                                 "hand": "L" if i % 3 == 1 else "R", "tl": int(i >= 8)}
            if i >= 6:
                spin = i in (8, 9)
                p["bowlers"][pid] = {"b": _v(40 + k0 + i, 0.15), "pp": _v(41 + k0 + i, 0.02), "de": _v(42 + k0 + i, 0.02),
                                     "lh": _v(43 + k0 + i, 0.02), "aw": _v(44 + k0 + i, 0.02), "sub": "OB" if spin else "pace_R", "spin": int(spin)}
    return p


def synthetic_team(name, fmt="test", unrated=False):
    """Eleven players (the last one unrated, with roles, if asked), five bowlers."""
    order = [f"{name}{i}" for i in range(11)]
    roles = {}
    if unrated:
        order[10] = f"{name}new"
        roles[order[10]] = {"bat": "tail", "bowl": "pace_front"}
    bowl = order[6:11]
    if fmt == "test":
        plan = [{"id": b, "nb": [0.35, 0.3, 0.05, 0.05, 0.25][k], "mid": 0.2, "old": [0.15, 0.15, 0.3, 0.3, 0.1][k]} for k, b in enumerate(bowl)]
    else:
        plan = [{"id": b, "pp": [4, 3, 1, 0, 2][k], "mid": [4, 5, 6, 8, 7][k], "death": [2, 2, 3, 2, 1][k]} for k, b in enumerate(bowl)]
    return {"name": name, "order": order, "plan": plan, "roles": roles}


def fixtures(fmt="test"):
    """Three synthetic jobs: home side, neutral with a set toss, and a venue with conditions and an unrated player."""
    A, B = synthetic_team("X", fmt), synthetic_team("Y", fmt)
    Bu = synthetic_team("Y", fmt, unrated=True)
    return [{"id": "home", "A": A, "B": B, "n": 300, "seed": 5, "opts": {"country": "X", "home": "A", "batFirst": None}},
            {"id": "neutral", "A": A, "B": Bu, "n": 300, "seed": 11, "opts": {"country": "_default", "home": None, "batFirst": "B"}},
            {"id": "venue", "A": B, "B": A, "n": 300, "seed": 23,
             "opts": {"venue": "ground x", "home": "B", "batFirst": None, "conditions": {"pitch": "flat"}}}]


# %% runner and digest
HISTS = ["match.total", "match.overs", "match.day", "match.lead1", "A.t1", "B.t1", "A.t2", "B.t2", "A.w1", "B.w1", "res.x", "first.x"]


def run_cli(params, jobs, cli=CLI, hists=None):
    """Run jobs through a sim_cli.js; params is a dict or a path. Returns {id: result} (None if node is missing)."""
    if shutil.which("node") is None:
        return None
    with tempfile.TemporaryDirectory() as td:
        pp = Path(td) / "params.json"
        if isinstance(params, dict):
            pp.write_text(json.dumps(params))
        else:
            pp = Path(params)
        hs = HISTS if hists is None else hists
        if hs:
            jobs = [dict(j, hists=hs) for j in jobs]
        jp, op = Path(td) / "jobs.json", Path(td) / "out.json"
        jp.write_text(json.dumps({"params": str(pp), "jobs": jobs}))
        subprocess.run(["node", str(cli), str(jp), str(op)], check=True)
        return {r["id"]: r for r in json.loads(op.read_text())["results"]}


def digest(result):
    """sha256 of a result's summary and raw histograms (order-stable JSON)."""
    r = {k: v for k, v in result.items() if k in ("summary", "hists")}
    return hashlib.sha256(json.dumps(r, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


def digests(fmt="test", cli=CLI, extra_opts=None, params=None):
    jobs = fixtures(fmt)
    if extra_opts:
        jobs = [dict(j, opts=dict(j["opts"], **extra_opts)) for j in jobs]
    out = run_cli(params or synthetic_params(fmt), jobs, cli)
    return None if out is None else {k: digest(v) for k, v in out.items()}


# %% the same check on real parameters (needs the gitignored backtest cache)
def real_jobs(variant="baseline", fold="h2023a", k=3, n=1000):
    """The first k held-out Tests of a backtest fold as simulation jobs (pre-toss and toss-known), and the fold's
    sim_params path."""
    from models.intl.backtest import folds, simulate
    d = folds.fold_dir(variant, fold)
    sp = json.loads((d / "sim_params.json").read_text())
    m, f, styles = simulate.held_out(*folds.window(fold))
    jobs, _ = simulate.build_jobs(sp, m, f, styles, fold, n)
    return d / "sim_params.json", jobs[:2 * k]


def odi_jobs(params_path=ROOT / "docs/models/odi/data/sim_params.json", n=500):
    """Three ODI jobs on the published ODI parameters, with rated players picked from the parameter file."""
    sp = json.loads(Path(params_path).read_text())
    bats = [b for b in sp["batters"] if b in sp["bowlers"]]
    teams = []
    for t in range(2):
        order = bats[11 * t:11 * t + 11]
        plan = [{"id": b, "pp": [4, 3, 1, 0, 2][j], "mid": [4, 5, 6, 8, 7][j], "death": [2, 2, 3, 2, 1][j]} for j, b in enumerate(order[6:])]
        teams.append({"name": list(sp["team_prior"])[2 + t], "order": order, "plan": plan, "roles": {}})
    country = next(c for c in sp["env"] if c != "_default")
    venue = next(iter(sp["venues"]))
    return [{"id": "odi_home", "A": teams[0], "B": teams[1], "n": n, "seed": 3, "opts": {"country": country, "home": "A"}},
            {"id": "odi_neutral", "A": teams[0], "B": teams[1], "n": n, "seed": 4, "opts": {"home": None, "batFirst": "A"}},
            {"id": "odi_venue", "A": teams[1], "B": teams[0], "n": n, "seed": 5,
             "opts": {"venue": venue, "home": "B", "conditions": {"pitch": "green", "dew": "heavy"}}}]


def compare(before_cli, after_cli=CLI, variant="baseline", fold="h2023a", k=3):
    """Digests of real Test fixtures from a fold and three ODI fixtures under two simulator CLIs."""
    pp, jobs = real_jobs(variant, fold, k)
    rows = []
    for params, js in ((pp, jobs), (ROOT / "docs/models/odi/data/sim_params.json", odi_jobs())):
        a, b = run_cli(params, js, before_cli), run_cli(params, js, after_cli)
        for j in js:
            s = b[j["id"]]["summary"]
            rows.append({"id": j["id"], "before": digest(a[j["id"]]), "after": digest(b[j["id"]]), "p_A": round(s["p_A"], 4),
                         "p_draw": round(s["p_draw"], 4), "runs": round(s["match_runs"], 1)})
    return rows


# sim.js before stream 6 (commit a46787c), node v22
GOLDEN = {"test": {"home": "d748c7dfb4c593c7", "neutral": "928fc5f0d56f5bde", "venue": "24db3dadb6a51dd2"},
          "odi": {"home": "6bafc8bf37b4356a", "neutral": "185d7143262c4499", "venue": "e6920155795fc9b6"}}

if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "compare":   # compare BEFORE_CLI [AFTER_CLI]: real fixtures, two simulators
        for r in compare(*sys.argv[2:4]):
            print(r, "identical" if r["before"] == r["after"] else "DIFFERENT")
    else:
        cli = sys.argv[1] if len(sys.argv) > 1 else CLI
        print(json.dumps({f: digests(f, cli) for f in ("test", "odi")}, indent=1))
