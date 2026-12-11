"""Why are simulated Tests too short, and why too few draws? Simulated against actual, innings by innings, on the
held-out folds.

Each held-out Test is simulated toss-known (the real side bats first) with opts.diag, which makes sim.js return one
record per simulated innings and per simulated match. Actual innings come from matches.parquet.

    python -m models.intl.uncertainty.diag run VARIANT NAME [--edit MODULE:FUNC] [--n 1000] [--opts JSON]
    python -m models.intl.uncertainty.diag show VARIANT NAME [NAME ...]

Records are saved as <variant>/<fold>/diag_<name>.parquet (gitignored cache).
"""
# %% imports
import argparse
import importlib
import json
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl.backtest import folds, simulate

INN_COLS = ["inn", "batA", "runs", "wk", "legal", "end", "target", "lead0", "b0"]
ENDS = ["allout", "declared", "target", "time", "overs"]
MATCH_COLS = ["avail", "balls", "res", "fo", "firstA"]


# %% simulate with records
def run_fold(variant, fold, name, edit=None, n=1000, opts=None, per_match=None, force=False, procs=3):
    """Simulate a fold's held-out Tests toss-known with per-innings records. per_match(job, row) -> extra opts."""
    d = folds.fold_dir(variant, fold)
    out = d / f"diag_{name}.parquet"
    if out.exists() and not force:
        return pd.read_parquet(out)
    sp = json.loads((d / "sim_params.json").read_text())
    if edit is not None:
        sp = edit(sp, fold) or sp
    m, f, styles = simulate.held_out(*folds.window(fold))
    jobs, rows = simulate.build_jobs(sp, m, f, styles, fold, n)
    jobs = [j for j in jobs if j["id"].endswith("|toss")]
    for j in jobs:
        j["opts"] = dict(j["opts"], diag=True, **(opts or {}))
        if per_match is not None:
            j["opts"].update(per_match(j, fold) or {})
    with tempfile.TemporaryDirectory() as td:
        pp = Path(td) / "sim_params.json"
        pp.write_text(json.dumps(sp, separators=(",", ":")))
        res = simulate.run_jobs(pp, jobs, simulate.CLI, procs)
    parts = []
    for j in jobs:
        dg = res[j["id"]]["diag"]
        mid = j["id"].split("|")[0]
        mt = pd.DataFrame(dg["match"], columns=MATCH_COLS)
        inn = pd.DataFrame(dg["inn"], columns=INN_COLS)
        inn["fowB"], inn["fowR"] = dg["fowB"], dg["fowR"]
        # match index of each innings record: innings 1 starts a new simulated match
        inn["sim"] = (inn["inn"] == 1).cumsum() - 1
        inn = inn.merge(mt.reset_index().rename(columns={"index": "sim"}), on="sim")
        inn["match_id"] = mid
        parts.append(inn)
    x = pd.concat(parts, ignore_index=True)
    x["fold"] = fold
    x.to_parquet(out, index=False)
    print(f"[{variant}/{fold}] diag {name}: {x['match_id'].nunique()} matches, {len(x)} innings", flush=True)
    return x


def load(variant, name, fold_list=None):
    out = [pd.read_parquet(folds.fold_dir(variant, f) / f"diag_{name}.parquet") for f in fold_list or folds.FOLDS]
    x = pd.concat(out, ignore_index=True)
    first = x.drop_duplicates("match_id")[["match_id", "fold"]]   # a match in two windows keeps the earlier fold
    return x.merge(first, on=["match_id", "fold"])


# %% actual innings
def actual(match_ids):
    """One row per actual innings of the held-out matches, coded like the simulated records."""
    m = pd.read_parquet(folds.LIVE / "test" / "matches.parquet")
    m = m[m["match_id"].astype(str).isin(set(match_ids))]
    rows = []
    for r in m.itertuples():
        inns = json.loads(r.innings)
        agg, first = {}, inns[0]["team"]
        res = "draw" if r.result == "draw" else ("tie" if r.result == "tie" else r.winner)
        fo = any(x.get("follow_on") for x in inns)
        for k, x in enumerate(inns):
            t = x["team"]
            other = r.team2 if t == r.team1 else r.team1
            lead0 = agg.get(t, 0) - agg.get(other, 0)
            target = (agg.get(other, 0) - agg.get(t, 0) + 1) if x["inn"] == 4 else -1
            last = k == len(inns) - 1
            out = x["wkts"] + x.get("absent", 0) >= 10
            end = ("target" if (x["inn"] == 4 and res == t) else "allout" if out else "declared" if x["declared"]
                   else "time" if (last and res == "draw") else "allout" if last else "declared")
            rows.append({"match_id": str(r.match_id), "inn": x["inn"], "team": t, "first": first, "runs": x["runs"], "wk": x["wkts"],
                         "legal": x["legal"], "end": end, "target": target, "lead0": lead0, "res": res, "fo": fo,
                         "m_balls": r.m_legal, "date": r.date, "country": r.country})
            agg[t] = agg.get(t, 0) + x["runs"]
    return pd.DataFrame(rows)


# %% comparisons
def by_innings(sim, act):
    """Per innings number: share of matches reaching it, mean runs, balls, wickets, end shares. Simulated means are
    averaged per match first, so every match counts once, as in the actual column."""
    nm = sim["match_id"].nunique()
    nsim = sim.groupby("match_id")["sim"].nunique()
    rows = []
    for k in (1, 2, 3, 4):
        s, a = sim[sim["inn"] == k], act[act["inn"] == k]
        reach = (s.groupby("match_id").size() / nsim).reindex(nsim.index, fill_value=0).mean()
        row = {"inn": k, "reach_sim": reach, "reach_act": a["match_id"].nunique() / nm}
        for c in ("runs", "legal", "wk"):
            row[f"{c}_sim"] = s.groupby("match_id")[c].mean().mean()
            row[f"{c}_act"] = a[c].mean()
        for e in ("allout", "declared", "target", "time"):
            row[f"{e}_sim"] = s.groupby("match_id")["end"].apply(lambda v: np.mean(v == ENDS.index(e))).mean()
            row[f"{e}_act"] = np.mean(a["end"] == e)
        rows.append(row)
    t = pd.DataFrame(rows)
    t["legal_sim"] /= 6
    t["legal_act"] /= 6
    return t.rename(columns={"legal_sim": "overs_sim", "legal_act": "overs_act"})


def match_level(sim, act):
    s = sim.drop_duplicates(["match_id", "sim"])
    a = act.drop_duplicates("match_id")
    return pd.DataFrame([
        {"what": "overs", "sim": s.groupby("match_id")["balls"].mean().mean() / 6, "act": a["m_balls"].mean() / 6},
        {"what": "runs", "sim": sim.groupby(["match_id"]).apply(lambda g: g["runs"].sum() / g["sim"].nunique()).mean(),
         "act": act.groupby("match_id")["runs"].sum().mean()},
        {"what": "draw %", "sim": 100 * s.groupby("match_id")["res"].apply(lambda v: np.mean(v == 2)).mean(), "act": 100 * np.mean(a["res"] == "draw")},
        {"what": "follow-on %", "sim": 100 * s.groupby("match_id")["fo"].mean().mean(), "act": 100 * a["fo"].mean()},
        {"what": "overs available (sim draw)", "sim": s.groupby("match_id")["avail"].mean().mean(), "act": np.nan},
    ])


def fourth(sim, act, bands=(0, 150, 250, 350, 450, 10000)):
    """Fourth innings by target band: share won by the chasing side, drawn, lost; overs batted."""
    rows = []
    s4, a4 = sim[sim["inn"] == 4].copy(), act[act["inn"] == 4].copy()
    for df in (s4, a4):
        df["band"] = pd.cut(df["target"], bands, right=False)
    s4["o"] = np.where(s4["end"] == 2, "won", np.where(s4["end"] == 3, "draw", "lost"))
    a4["o"] = np.where(a4["end"] == "target", "won", np.where(a4["end"] == "time", "draw", "lost"))
    for b in s4["band"].cat.categories:
        s, a = s4[s4["band"] == b], a4[a4["band"] == b]
        w = 1 / s.groupby("match_id")["sim"].transform("size")   # each match's simulated fourth innings weigh as one
        rows.append({"target": str(b), "n_act": len(a), "share_sim": float(w.sum() / s4["match_id"].nunique()) if len(s) else 0.0,
                     **{f"{o}_sim": float((w * (s["o"] == o)).sum() / w.sum()) if len(s) else np.nan for o in ("won", "draw", "lost")},
                     **{f"{o}_act": float(np.mean(a["o"] == o)) if len(a) else np.nan for o in ("won", "draw", "lost")},
                     "overs_sim": float((w * s["legal"]).sum() / w.sum() / 6) if len(s) else np.nan,
                     "overs_act": a["legal"].mean() / 6 if len(a) else np.nan})
    return pd.DataFrame(rows)


def partnerships(sim, variant="baseline", fold_list=None):
    """Per wickets fallen (0-9) and innings group: balls, runs and wickets per ball, simulated against actual
    (actual from the held-out resid rows, which are in delivery order)."""
    rows = []
    # simulated: expand each innings into its partnerships
    W = 1.0 / sim.groupby("match_id")["sim"].transform("nunique").to_numpy()   # each match weighs one
    acc = {}
    for inn, wk, legal, runs, fb, fr, w in zip(sim["inn"], sim["wk"], sim["legal"], sim["runs"], sim["fowB"], sim["fowR"], W):
        g = 0 if inn <= 2 else 1
        pb, pr = 0, 0
        for j in range(wk + 1):
            if j < wk:
                b, r, out = fb[j] - pb, fr[j] - pr, 1
                pb, pr = fb[j], fr[j]
            else:
                b, r, out = legal - pb, runs - pr, 0
            if j > 9:
                break
            a = acc.setdefault((g, j), [0.0, 0.0, 0.0, 0.0])
            a[0] += w * b; a[1] += w * r; a[2] += w * out; a[3] += w
    from models.intl.backtest import folds as F
    r = pd.concat([pd.read_parquet(F.fold_dir(variant, f) / "resid.parquet", columns=["match_id", "inn", "legal", "runs_total", "w", "xw", "xr"])
                   for f in fold_list or F.FOLDS])
    r = r[r["match_id"].astype(str).isin(set(sim["match_id"]))]
    r["j"] = (r.groupby(["match_id", "inn"], sort=False)["w"].cumsum() - r["w"]).clip(upper=9).astype(int)
    r["g"] = (r["inn"] > 2).astype(int)
    act = r.groupby(["g", "j"]).agg(balls=("legal", "sum"), runs=("runs_total", "sum"), w=("w", "sum"), xw=("xw", "sum"), xr=("xr", "sum"))
    nm = sim["match_id"].nunique()
    for (g, j), a in sorted(acc.items()):
        x = act.loc[(g, j)] if (g, j) in act.index else None
        rows.append({"inns": "1-2" if g == 0 else "3-4", "wk_down": j, "balls_sim": a[0] / nm, "balls_act": x["balls"] / nm if x is not None else np.nan,
                     "bpw_sim": a[0] / max(a[2], 1e-9), "bpw_act": x["balls"] / max(x["w"], 1e-9) if x is not None else np.nan,
                     "bpw_model": x["balls"] / max(x["xw"], 1e-9) if x is not None else np.nan,
                     "rpo_sim": 6 * a[1] / max(a[0], 1e-9), "rpo_act": 6 * x["runs"] / x["balls"] if x is not None else np.nan,
                     "rpo_model": 6 * x["xr"] / x["balls"] if x is not None else np.nan})
    return pd.DataFrame(rows)


def show(variant, names):
    for nm in names:
        sim = load(variant, nm)
        act = actual(sim["match_id"].unique())
        print(f"\n===== {variant}:{nm}  ({sim['match_id'].nunique()} matches)")
        print(match_level(sim, act).round(2).to_string(index=False))
        print(by_innings(sim, act).round(3).to_string(index=False))
        print(fourth(sim, act).round(3).to_string(index=False))
        if "fowB" in sim:
            print(partnerships(sim, variant).round(2).to_string(index=False))


# %% command line
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "show"])
    ap.add_argument("variant")
    ap.add_argument("names", nargs="+")
    ap.add_argument("--edit")
    ap.add_argument("--n", type=int, default=1000)
    ap.add_argument("--opts")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "show":
        show(a.variant, a.names)
        return
    edit = None
    if a.edit:
        mod, fn = a.edit.split(":")
        edit = getattr(importlib.import_module(mod), fn)
    for f in folds.FOLDS:
        run_fold(a.variant, f, a.names[0], edit, a.n, json.loads(a.opts) if a.opts else None, force=a.force)


if __name__ == "__main__":
    main()


# %% replay: the simulator's ball probabilities on the real held-out balls
REPLAY = Path(__file__).with_name("replay.js")
RCOLS = ["inn", "over", "wkts_before", "bf_before", "m_legal_before", "bowl_legal_before", "score_before", "lead_before", "target",
         "avail", "batter", "bowler"]


def replay(variant, fold, edit=None, script=REPLAY):
    """Per held-out ball: the fitted model's prediction (resid.parquet) and the simulator's own probability for the
    same ball with the real state (replay.js). Balls whose batter or bowler is not in the job's XI or plan are dropped."""
    import subprocess
    d = folds.fold_dir(variant, fold)
    sp = json.loads((d / "sim_params.json").read_text())
    if edit is not None:
        sp = edit(sp, fold) or sp
    lo, hi = folds.window(fold)
    m, f, styles = simulate.held_out(lo, hi)
    jobs, rows = simulate.build_jobs(sp, m, f, styles, fold, 1)
    jobs = {j["id"]: j for j in jobs if not j["id"].endswith("|toss")}
    fr = pd.read_parquet(folds.LIVE / "test" / "frame.parquet")
    fr = fr[(fr["date"] >= lo) & (fr["date"] < hi)].reset_index(drop=True)
    rs = pd.read_parquet(d / "resid.parquet")
    if len(rs) != len(fr) or (rs["match_id"].astype(str).to_numpy() != fr["match_id"].astype(str).to_numpy()).any():
        raise RuntimeError("resid rows do not line up with the frame window")
    fr = pd.concat([fr, rs[["xw", "pdot", "xr", "w"]].rename(columns={"xw": "m_w", "pdot": "m_dot", "xr": "m_xr", "w": "w_act"})], axis=1)
    fr["match_id"], fr["row"] = fr["match_id"].astype(str), np.arange(len(fr))
    fr = fr[fr["match_id"].isin(jobs)].reset_index(drop=True)
    spec = []
    for mid, g in fr.groupby("match_id", sort=False):
        j = jobs[mid]
        batA = (g["bat_team"].astype(str) == j["A"]["name"]).astype(int)
        b = pd.concat([batA, g[RCOLS]], axis=1)
        b["target"] = b["target"].fillna(-1)
        spec.append({"A": j["A"], "B": j["B"], "opts": j["opts"], "balls": b.astype(object).values.tolist()})
    with tempfile.TemporaryDirectory() as td:
        pp, ip, op = Path(td) / "p.json", Path(td) / "in.json", Path(td) / "out.json"
        pp.write_text(json.dumps(sp))
        ip.write_text(json.dumps({"params": str(pp), "matches": spec}, default=float))
        subprocess.run(["node", str(script), str(ip), str(op)], check=True)
        res = json.loads(op.read_text())
        p = np.array(res["p"], dtype=float)
    order = pd.concat([g for _, g in fr.groupby("match_id", sort=False)])
    for k, c in enumerate(["sim_w", "sim_dot", "sim_xr", "ok"]):
        order[c] = p[:, k]
    if "comps" in res:   # debugging scripts may return per-ball term contributions
        order["comps"] = [json.dumps(c) for c in res["comps"]]
    return order[order["ok"] == 1]
