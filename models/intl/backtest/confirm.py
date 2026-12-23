"""The new ball model against the old on the sixteen folds of 2019 to 2026, once, by the rules declared on 22 December 2026
(reports/cricket-fresh-eyes-declaration-2026-12-22.md, parts C and D).

    python -m models.intl.backtest.confirm balls test       every held-out delivery: log loss, new minus old, by match (C-a, D-a)
    python -m models.intl.backtest.confirm matches odi      every held-out match: two-way log loss, new minus old (C-b, D-b)

The old model's fits are the lab's "base" on the data the new one reads, so both price the same deliveries. Written to
data/backtest/<format>/: sized_balls.csv and sized_matches.csv (one row a match), sized_misses.csv (runs and wickets said and made, by
kind of delivery) and sized.json (the declared results).
"""
# %% imports
import json
import pickle
import sys

import numpy as np
import pandas as pd

from models.intl import config
from models.intl.backtest import folds, lab, odi, report, scoring
from models.intl.config import FORMATS, FULL_MEMBERS

NEW = {"test": "sized", "odi": "odi_sized"}
KIN = {"test": "size3mark", "odi": "osize2mark"}      # the lab's variant with the same terms: whose view of the held-out men is used
OUT = config.ROOT / "data" / "backtest"
ORDER = sorted(folds.CUTS, key=folds.CUTS.get)


# %% deliveries
def ratio(d, n, draws=10000, seed=0):
    """Sum of d over sum of n with a 95% interval, matches drawn again with replacement."""
    d, n = np.asarray(d, float), np.asarray(n, float)
    k = np.random.default_rng(seed).integers(0, len(d), (draws, len(d)))
    lo, hi = np.percentile(d[k].sum(1) / n[k].sum(1), [2.5, 97.5])
    return dict(diff=float(d.sum() / n.sum()), lo=float(lo), hi=float(hi), matches=len(d))


def deliveries(key, fold, f):
    """The fold's held-out deliveries as the new model prices them, everything as it stood at the cut-off."""
    from models.intl.fit import build_design, map_env, predict_eta, probs_from_eta
    m = pickle.loads((folds.fold_dir(NEW[key], fold) / "model.pkl").read_bytes())
    cut, end = folds.window(fold)
    if pd.Timestamp(m["ref_date"]) >= cut:
        raise RuntimeError(f"{fold}: the fit reaches {m['ref_date']}, past the cut-off")
    g = lab.fold_rows(f[f["date"] < end], key, fold)
    test = lab.held_out_rows(g, cut, key, KIN[key])
    return lab.held_out(test, map_env(g[g["date"] < cut], test), m["idx"], FORMATS[key], m["lam"], m["W"], build_design, predict_eta, probs_from_eta, m["blocks"])


KINDS = {"all": lambda d: np.ones(len(d), bool), "a newcomer bowls": lambda d: d["exp_bowl_row"].eq(0), "a newcomer bats": lambda d: d["exp_bat_row"].eq(0),
         "openers": lambda d: d["bat_pos"].le(2), "number eight": lambda d: d["bat_pos"].eq(8), "nine to eleven": lambda d: d["bat_pos"].ge(9),
         "spin": lambda d: d["bowl_spin"].astype(bool), "pace": lambda d: ~d["bowl_spin"].astype(bool), "the batting side is at home": lambda d: d["bat_home"].astype(bool),
         "the bowling side is at home": lambda d: d["bowl_home"].astype(bool), "day-night match": lambda d: d["night"].astype(bool),
         "two full members": lambda d: d["bat"].isin(FULL_MEMBERS) & d["bowl"].isin(FULL_MEMBERS), "an associate plays": lambda d: ~(d["bat"].isin(FULL_MEMBERS) & d["bowl"].isin(FULL_MEMBERS))}


def misses(old, new):
    """Runs off the bat and wickets per 100 deliveries, said minus made, old and new, with the standard error between matches."""
    rows = []
    for name, pick in KINDS.items():
        q = pick(new).to_numpy() if hasattr(pick(new), "to_numpy") else pick(new)
        if q.sum() < 1000:
            continue
        r = {"deliveries of": name, "balls": int(q.sum())}
        for tag, d in (("old", old), ("new", new)):
            for x, y in (("x_runs", "runs"), ("x_wkts", "wkts")):
                e = (d[x] - d[y])[q]
                s, n = e.groupby(d["match_id"][q]).sum(), e.groupby(d["match_id"][q]).size()
                m = s.sum() / n.sum()
                r[f"{y}_{tag}"], r[f"{y}_se"] = 100 * m, 100 * np.sqrt(((s - m * n) ** 2).sum()) / n.sum()
        rows.append(r)
    return pd.DataFrame(rows)


def balls(key, fl=ORDER):
    f, rows, old, new = lab.frame(key), [], [], []
    for fold in fl:
        a = deliveries(key, fold, f)
        b = pd.read_parquet(folds.fold_dir(f"lab_{key}_base", fold) / "balls.parquet")
        if not (a["match_id"].to_numpy() == b["match_id"].to_numpy()).all() or not (a["runs"].to_numpy() == b["runs"].to_numpy()).all():
            raise RuntimeError(f"{fold}: the two models were not scored on the same deliveries")
        old.append(b), new.append(a)
        rows.append(pd.DataFrame(dict(fold=fold, match_id=a["match_id"], date=a["date"], balls=1, old=b["loss"].to_numpy(), new=a["loss"]))
                    .groupby(["fold", "date", "match_id"], as_index=False).sum())
    d = pd.concat(rows, ignore_index=True)
    out = OUT / key
    d.to_csv(out / "sized_balls.csv", index=False, float_format="%.5f")
    misses(pd.concat(old, ignore_index=True), pd.concat(new, ignore_index=True)).to_csv(out / "sized_misses.csv", index=False, float_format="%.4f")
    r = {"log_loss_old": d["old"].sum() / d["balls"].sum(), "log_loss_new": d["new"].sum() / d["balls"].sum(), "balls": int(d["balls"].sum()),
         "new_minus_old": ratio(d["new"] - d["old"], d["balls"]),
         "folds": {k: g["new"].sum() / g["balls"].sum() - g["old"].sum() / g["balls"].sum() for k, g in d.groupby("fold", sort=False)}}
    return keep(key, "balls", r)


# %% matches
def matches(key, fl=ORDER):
    """Two-way log loss, new minus old, of the simulator alone and as published (half Elo on the log-odds: every Test, and ODIs with an associate)."""
    if key == "test":
        d = report.frame([f"{NEW[key]}:base", "adopted:pre16"], fl)
        d = d[d["res"].isin(["A", "B"])]
        d = d.assign(y=(d["res"] == "A").astype(float), new=scoring.two_way(d[f"{NEW[key]}:base_A"], d[f"{NEW[key]}:base_B"]),
                     old=scoring.two_way(d["adopted:pre16_A"], d["adopted:pre16_B"]))
        half = np.ones(len(d), bool)
    else:
        elo = pd.concat([pd.read_parquet(folds.BASE / x) for x in ("elo_odi_2019_2022.parquet", "elo_odi.parquet")]).drop_duplicates("match_id")
        d = odi.frame(fl, NEW[key], "base", elo=elo, also=[("old", odi.VARIANT, "proj")])
        d = d.dropna(subset=["f_pre_old"]).rename(columns={"f_pre": "new", "f_pre_old": "old"})
        half = ~(d["A"].isin(FULL_MEMBERS) & d["B"].isin(FULL_MEMBERS)).to_numpy()
    y, r = d["y"].to_numpy(), {"matches": len(d)}
    for tag in ("old", "new"):
        p = d[tag].to_numpy(float)
        d[tag + "_published"] = np.where(half, odi.blend(p, d["elo_cut_A"].to_numpy(float)), p)
    for what, suffix in (("simulator", ""), ("published", "_published")):
        a, b = (scoring.ll2_each(d[t + suffix].to_numpy(float), y) for t in ("new", "old"))
        r[what] = {"old": float(b.mean()), "new": float(a.mean()), "new_minus_old": {k: v for k, v in scoring.paired_bootstrap(a, b).items() if k != "p_a_better"}}
    r["elo"] = float(scoring.ll2_each(d["elo_cut_A"].to_numpy(float), y).mean())
    cols = ["fold", "date", "match_id", "A", "B", "res", "y", "old", "new", "elo_cut_A", "old_published", "new_published"]
    d[cols].to_csv(OUT / key / "sized_matches.csv", index=False, float_format="%.5f")
    return keep(key, "matches", r)


def keep(key, part, r):
    p = OUT / key / "sized.json"
    s = json.loads(p.read_text()) if p.exists() else {}
    p.write_text(json.dumps({**s, part: r}, indent=1) + "\n")
    print(json.dumps(r, indent=1))
    return r


if __name__ == "__main__":
    {"balls": balls, "matches": matches}[sys.argv[1]](sys.argv[2])
