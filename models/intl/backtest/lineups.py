"""How good are the line-ups a forecast uses before a squad or an XI is announced?

names    every side's matches since 2010: how many of the eleven who played each rule names, given only team sheets up to
         the day before, by days since the side's last match
priced   a fold's held-out matches simulated with the line-ups each rule would have given `ahead` days before the start

Rules: "region" (until December 2026: the last XI in the same part of the world, up to 24 months old, else the last XI),
"last" (the last XI) and "expected" (models/intl/team.py: the last XI when the side has just played, else its usual XI).

    python -m models.intl.backtest.lineups names odi test
    python -m models.intl.backtest.lineups priced odi early 30 120
"""
# %% imports
import json
import sys

import numpy as np
import pandas as pd

from models.intl import config, team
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
    """(eleven ids, match ids they rest on) a rule gives for a match on `date` in `region` from the sheets `past`, all up
    to the day `known`."""
    last = past.iloc[-1]
    if rule == "region":
        r = past[(past["region"] == region) & (past["date"] >= known - pd.DateOffset(months=REGION_MONTHS))]
        row = r.iloc[-1] if len(r) else last
        return list(row["xi"]), [row["match_id"]]
    if rule == "last" or (date - last["date"]).days <= FRESH_DAYS[key]:
        return list(last["xi"]), [last["match_id"]]
    return usual_xi(list(past["xi"]), bowlers, team.BOWLS[key][1] if bowlers else 0), list(past["match_id"][-3:])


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
                             **{k: len(set(r["xi"]) & set(pick(k, past, r["region"], r["date"], r["date"], key)[0])) for k in RULES}))
    return pd.DataFrame(rows)


def names_table(d):
    """Mean names right by era and gap, and the new rule minus the old with its standard error."""
    d = d.assign(era=np.where(d["date"] < "2019-01-01", "2010-18", "2019-26"), days=pd.cut(d["gap"], GAPS), d_=d["expected"] - d["region"])
    out = []
    for (era, days), g in [*d.groupby(["era", "days"], observed=True), *(((e, "all"), g) for e, g in d.groupby("era"))]:
        out.append(dict(era=era, days=str(days), n=len(g), **{k: g[k].mean() for k in RULES}, diff=g["d_"].mean(), se=g["d_"].std() / len(g) ** 0.5))
    return pd.DataFrame(out).sort_values(["era", "days"], key=lambda s: s if s.name == "era" else s.map(lambda v: 1e9 if v == "all" else float(v.split(",")[0][1:])))


# %% priced
def usual_order(first, xi, t, date):
    """Batting order: mean place over each man's last ten innings for the side before `date`; a man yet to bat goes late."""
    x = first[(first["bat_team"] == t) & (first["date"] < date) & first["batter"].isin(xi)]
    pos = x.groupby("batter")["bat_pos"].apply(lambda s: s.tail(10).mean())
    return sorted(xi, key=lambda p: pos.get(p, 10.5))


def side_spec(key, t, xi, first, date, usage, bowled, sp, spin):
    """A side for the simulator from a predicted eleven, or None without enough bowlers."""
    order = usual_order(first, xi, t, date)
    if key == "odi":
        plan = odi.projected_plan(order, usage, bowled)
        size = {x["id"]: x["pp"] + x["mid"] + x["death"] for x in plan}
        front, reg = 7, 3
    else:
        q = {p: usage[p] for p in order if usage.get(p) and sum(usage[p]) > 0}
        q.update({p: [0.2, 0.2, 0.2] for p in order if p in bowled and p not in q})
        plan = team.share_plan(q) if len(q) >= 3 else []
        size = {p: sum(v) / 3 for p, v in q.items()}
        front, reg = 0.17, 0.07
    if not plan:
        return None
    roles = {}
    for k, p in enumerate(order):
        if p not in sp["batters"] or (p in size and p not in sp["bowlers"]):
            o = size.get(p, 0)
            roles[p] = {"bat": config.BAT_SLOT_ROLE[k], "bowl": f"{'spin' if spin.get(p, False) else 'pace'}_{'front' if o >= front else 'reg' if o >= reg else 'part'}"}
    return {"name": t, "order": order, "plan": plan, "roles": roles}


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
    f = pd.read_parquet(proc / "frame.parquet", columns=["match_id", "date", "inn", "bat_team", "batter", "bowler", "bat_pos", "legal"])
    first = f.drop_duplicates(["match_id", "inn", "batter"]).assign(bat_team=lambda x: x["bat_team"].astype(str))
    bowled = {str(k): set(g) for k, g in f[f["legal"]].drop_duplicates(["match_id", "bowler"]).groupby("match_id")["bowler"]}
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
                xi, src = pick(rule, past, REGION.get(r.country, "other"), r.date, known, key, {p for p, u in use.items() if sum(u) >= floor})
                z = side_spec(key, t, xi, first, r.date, use, set().union(*(bowled.get(i, set()) for i in src)), sp, spin)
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
    key, which, days = args[0], args[1], [int(x) for x in args[2:] or ("30",)]
    fl = {"early": list(folds.EARLY), "late": folds.STANDARD, "all": list(folds.CUTS)}.get(which, [which])
    for ahead in days:
        d = pd.concat([price_fold(key, f, ahead) for f in fl], ignore_index=True)
        d.round(5).to_csv(OUT / f"priced_{key}_{which}_{ahead}.csv", index=False)
        print(json.dumps(compare(d), default=float))


if __name__ == "__main__":
    main(sys.argv[1:])
