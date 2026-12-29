"""How good are the line-ups a forecast uses before a squad or an XI is announced?

balance  the usual XI against the one with the balance of spin and pace of the part of the world (models/intl/team.py `balanced`), and the last
         eleven of a side that has just played, by whether it changed the part of the world: names right, and how far the number of regular spinners is from the number who bowled
names    every side's matches since 2010: how many of the eleven who played each rule names, given only team sheets up to
         the day before, by days since the side's last match
priced   a fold's held-out matches simulated with the line-ups each rule would have given `ahead` days before the start

Rules: "region" (until December 2026: the last XI in the same part of the world, up to 24 months old, else the last XI),
"last" (the last XI) and "expected" (models/intl/team.py: the last XI when the side has just played, else its usual XI).

    python -m models.intl.backtest.lineups names odi test
    python -m models.intl.backtest.lineups balance odi test
    python -m models.intl.backtest.lineups priced odi early 30 120
"""
# %% imports
import json
import sys

import numpy as np
import pandas as pd

from models.intl import config, orders, team, workload
from models.intl.backtest import folds, odi, simulate
from models.intl.config import FORMATS, REGION
from models.intl.team import FRESH_DAYS, REGION_MONTHS, usual_xi

RULES = ("region", "last", "expected")
OUT = config.ROOT / "data" / "backtest" / "lineups"
GAPS = [-1, 7, 15, 30, 60, 120, 9999]


# %% team sheets and rules
def sheets(m, t):
    """Side t's matches with a full team sheet, oldest first: columns match_id, date, region, xi."""
    x = m[(m["team1"] == t) | (m["team2"] == t)]
    x = pd.DataFrame({"match_id": x["match_id"].astype(str), "date": x["date"], "region": x["country"].map(REGION).fillna("other"),
                      "xi": [json.loads(p).get(t, [])[:11] for p in x["players"]]})
    return x[x["xi"].map(len) == 11].reset_index(drop=True)


def pick(rule, past, region, date, known, key, bowlers=()):
    """The eleven a rule gives for a match on `date` in `region` from the sheets `past`, all up to the day `known`."""
    last = past.iloc[-1]
    if rule == "region":
        r = past[(past["region"] == region) & (past["date"] >= known - pd.DateOffset(months=REGION_MONTHS))]
        row = r.iloc[-1] if len(r) else last
        return list(row["xi"])
    if rule == "last" or (date - last["date"]).days <= FRESH_DAYS[key]:
        return list(last["xi"])
    return usual_xi(list(past["xi"]), bowlers, team.BOWLS[key][1] if bowlers else 0)


# %% names
def names(key, since="2010-01-01"):
    """One row per side and match since `since`: names right out of eleven under each rule, and the days since the side's
    last match."""
    m = pd.read_parquet(FORMATS[key].proc / "matches.parquet").sort_values(["date", "match_id"]).reset_index(drop=True)
    rows = []
    for t in sorted(set(m["team1"]) | set(m["team2"])):
        x = sheets(m, t)
        for i in range(5, len(x)):
            r = x.iloc[i]
            if r["date"] < pd.Timestamp(since):
                continue
            past = x.iloc[:i]
            rows.append(dict(side=t, match_id=r["match_id"], date=r["date"], gap=(r["date"] - past["date"].iloc[-1]).days,
                             **{k: len(set(r["xi"]) & set(pick(k, past, r["region"], r["date"], r["date"], key))) for k in RULES}))
    return pd.DataFrame(rows)


def names_table(d):
    """Mean names right by era and gap, and the new rule minus the old with its standard error."""
    d = d.assign(era=np.where(d["date"] < "2019-01-01", "2010-18", "2019-26"), days=pd.cut(d["gap"], GAPS), d_=d["expected"] - d["region"])
    out = []
    for (era, days), g in [*d.groupby(["era", "days"], observed=True), *(((e, "all"), g) for e, g in d.groupby("era"))]:
        out.append(dict(era=era, days=str(days), n=len(g), **{k: g[k].mean() for k in RULES}, diff=g["d_"].mean(), se=g["d_"].std() / len(g) ** 0.5))
    return pd.DataFrame(out).sort_values(["era", "days"], key=lambda s: s if s.name == "era" else s.map(lambda v: 1e9 if v == "all" else float(v.split(",")[0][1:])))


# %% the balance of spin and pace
def balance(key, since="2008-01-01"):
    """One row per side and match. fresh: it had just played, and the last eleven is the one the balance starts from; else its usual one."""
    P = FORMATS[key].proc
    m = pd.read_parquet(P / "matches.parquet").sort_values(["date", "match_id"]).reset_index(drop=True)
    f = pd.read_parquet(P / "frame.parquet", columns=["match_id", "bowler", "bowl_team", "legal"])
    spin = pd.read_parquet(P / "styles.parquet")["bowl_group"].eq("spin").to_dict()
    spins, floor, need = (lambda p: spin.get(p, False)), team.SPINNER[key], team.BOWLS[key][1]
    n = f[f["legal"]].groupby(["match_id", "bowl_team", "bowler"], observed=True).size()
    share = {(str(i), str(t), p): v for (i, t, p), v in (n / n.groupby(level=[0, 1]).transform("sum")).items()}
    spun, rows = team.sheets_spun(m, team.spinners(f, spins, key)), []
    for t in sorted(set(m["team1"]) | set(m["team2"])):
        x = sheets(m, t)
        for i in range(10, len(x)):
            r, past = x.iloc[i], x.iloc[max(0, i - team.USUAL_MATCHES):i]
            if r["date"] < pd.Timestamp(since):
                continue
            fresh = (r["date"] - past["date"].iloc[-1]).days <= FRESH_DAYS[key]
            did = {}
            for q in past.itertuples():
                for p in q.xi:
                    did.setdefault(p, []).append(share.get((q.match_id, t, p), 0.0))
            bowl, w = {p for p, v in did.items() if np.mean(v) >= floor}, team.picked(list(past["xi"]))
            usual = list(past["xi"].iloc[-1]) if fresh else team.most_picked(w, bowl, need)      # what it is expected to pick without the balance
            new = team.balanced(usual, w, bowl, spins, team.spin_wanted(spun, t, r["region"], r["date"]), key)
            real = sum(spins(p) and share.get((r["match_id"], t, p), 0) >= floor for p in r["xi"])
            off = lambda xi: abs(sum(spins(p) and p in bowl for p in xi) - real)
            rows.append(dict(side=t, match_id=r["match_id"], date=r["date"], fresh=fresh, moved=past["region"].iloc[-1] != r["region"], names_usual=len(set(usual) & set(r["xi"])),
                             names_balanced=len(set(new) & set(r["xi"])), spin_usual=off(usual), spin_balanced=off(new)))
    return pd.DataFrame(rows)


def balance_table(d):
    """Means by era, all and where the side had come from another part of the world, and the change with its standard error."""
    d, out = d.assign(era=np.where(d["date"] < "2019-01-01", "2008-18", "2019-26")), []
    for era, g in d.groupby("era"):
        rest, just = g[~g["fresh"]], g[g["fresh"]]
        for which, q in (("all", rest), ("moved", rest[rest["moved"]]), ("just played, moved", just[just["moved"]]), ("just played, stayed", just[~just["moved"]])):
            row = dict(era=era, which=which, n=len(q))
            for k in ("names", "spin"):
                c = q[f"{k}_balanced"] - q[f"{k}_usual"]
                row.update({f"{k}_usual": q[f"{k}_usual"].mean(), f"{k}_balanced": q[f"{k}_balanced"].mean(), f"{k}_diff": c.mean(), f"{k}_se": c.sem()})
            out.append(row)
    return pd.DataFrame(out)


# %% priced
def side_spec(key, t, xi, slots, date, usage, sp, spin):
    """A side for the simulator from a predicted eleven, or None without enough bowlers. usage: what the side's own men usually bowl; anyone
    else bowls what his record in all cricket points to."""
    order = slots.order(t, date, xi)
    q = {p: usage.get(p) or workload.expected(workload.on_record().work(p, date, key), k + 1, spin.get(p, False), key) for k, p in enumerate(order)}
    plan = odi.usual_overs_plan(q, "captain" not in sp) if key == "odi" else team.plan_of(FORMATS[key], q)
    if len(plan) < 2:
        return None
    return {"name": t, "order": order, "plan": plan, "roles": simulate.new_men(sp, order, {x["id"] for x in plan}, spin, lambda p: {})}


def fold_paths(key, fold):
    """(formats pointed at the fold, its simulator parameters) of the walk-forward build each format publishes."""
    if key == "odi":
        return odi.formats(odi.VARIANT, fold), folds.fold_dir(odi.VARIANT, fold) / "sim_params.json"
    # the leave-one-fold-out match and pitch sizes the scored Test forecasts use
    return folds.fold_formats("adopted", fold), folds.fold_dir("adopted", fold) / "sim_params_lofo16.json"


def price_fold(key, fold, ahead, rules=("region", "expected"), n=2000, procs=3):
    """One row per held-out match: the result and P(home or first side) under each rule's line-ups `ahead` days out. The
    same random numbers for every rule."""
    fm, sp_path = fold_paths(key, fold)
    sp = json.loads(sp_path.read_text())
    with folds.using(fm):
        usage = {t: {s["id"]: s["usage"] for s in d["squad"] if s["usage"]} for t, d in team.build(key).items()}
    proc = folds.LIVE / key
    m = pd.read_parquet(proc / "matches.parquet").sort_values(["date", "match_id"]).reset_index(drop=True)
    slots = orders.slots(key)
    spin = pd.read_parquet(proc / "styles.parquet")["bowl_group"].eq("spin").to_dict()
    lo, hi = folds.window(fold)
    floor = team.BOWLS[key][0] * (3 if key == "test" else 1)
    S, jobs, rows = {}, [], []
    for r in m[(m["date"] >= lo) & (m["date"] < hi)].itertuples():
        if r.result in ("no result",) or not (r.winner or r.result in ("tie", "draw")):
            continue
        a, b = (r.team2, r.team1) if r.team2 == r.country else (r.team1, r.team2)
        known, specs, right = r.date - pd.Timedelta(days=ahead), {}, {}
        for rule in rules:
            sd = {}
            for t in (a, b):
                x = S.setdefault(t, sheets(m, t))
                past = x[x["date"] <= known]
                if len(past) < 5:
                    break
                use = usage.get(t, {})
                xi = pick(rule, past, REGION.get(r.country, "other"), r.date, known, key, {p for p, u in use.items() if sum(u) >= floor})
                z = side_spec(key, t, xi, slots, known + pd.Timedelta(days=1), use, sp, spin)
                if z is None:
                    break
                sd[t] = z
                right[rule] = right.get(rule, 0) + len(set(xi) & set(json.loads(r.players)[t][:11]))
            if len(sd) < 2:
                break
            specs[rule] = sd
        if len(specs) < len(rules):
            continue
        opts = {"venue": r.venue if r.venue in sp["venues"] else None, "country": r.country if r.country in sp["env"] else "_default",
                "home": "A" if a == r.country else None, "batFirst": None}
        for rule, sd in specs.items():
            jobs.append({"id": f"{r.match_id}|{rule}", "A": sd[a], "B": sd[b], "n": n, "seed": 17 + len(rows), "opts": opts})
        rows.append({"match_id": str(r.match_id), "date": r.date, "fold": fold, "ahead": ahead, "A": a, "B": b,
                     "y": 0.5 if r.result in ("tie", "draw") else float(r.winner == a), "res": r.result or "win", **{f"names_{k}": v / 2 for k, v in right.items()}})
    res = simulate.run_jobs(sp_path, jobs, procs=procs) if jobs else {}
    for x in rows:
        for rule in rules:
            s = res[f"{x['match_id']}|{rule}"]["summary"]
            x[f"p_{rule}"] = (s["p_A"] + 0.5 * s["p_tie"]) / (1 - s["p_draw"]) if key == "test" else s["p_A"] + 0.5 * s["p_tie"]
    print(f"{key}/{fold} {ahead} days out: {len(rows)} matches", flush=True)
    return pd.DataFrame(rows)


def compare(d, old="region", new="expected"):
    """Log loss of each rule on decided matches and new minus old with a 95% interval, all and where the line-ups differ."""
    d = d[d["y"] != 0.5]
    a, b = odi.ll_each(d[f"p_{old}"].to_numpy(), d["y"].to_numpy()), odi.ll_each(d[f"p_{new}"].to_numpy(), d["y"].to_numpy())
    r = odi.diff_row(f"{new} minus {old}", b, a)
    return dict(r, n=len(d), loss_old=float(a.mean()), loss_new=float(b.mean()), names_old=float(d[f"names_{old}"].mean()), names_new=float(d[f"names_{new}"].mean()))


# %% run
def main(argv):
    what, args = argv[0], argv[1:]
    OUT.mkdir(parents=True, exist_ok=True)
    if what == "names":
        for key in args or ("odi", "test"):
            t = names_table(names(key))
            t.round(4).to_csv(OUT / f"names_{key}.csv", index=False)
            print(key, "\n" + t.round(2).to_string(index=False))
        return
    if what == "balance":
        for key in args or ("odi", "test"):
            t = balance_table(balance(key))
            t.round(4).to_csv(OUT / f"balance_{key}.csv", index=False)
            print(key, "\n" + t.round(3).to_string(index=False))
        return
    key, which, days = args[0], args[1], [int(x) for x in args[2:] or ("30",)]
    fl = {"early": list(folds.EARLY), "late": folds.STANDARD, "all": list(folds.CUTS)}.get(which, [which])
    for ahead in days:
        d = pd.concat([price_fold(key, f, ahead) for f in fl], ignore_index=True)
        d.round(5).to_csv(OUT / f"priced_{key}_{which}_{ahead}.csv", index=False)
        print(json.dumps(compare(d), default=float))


if __name__ == "__main__":
    main(sys.argv[1:])
