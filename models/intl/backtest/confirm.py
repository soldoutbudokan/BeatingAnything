"""The new ball model against the old on the sixteen folds of 2019 to 2026, once, by the rules declared in
reports/cricket-sized-declaration-2026-12-28.md (parts C and D, in place of an amendment of 22 December's declaration that was lost).

    python -m models.intl.backtest.confirm balls test       every held-out delivery: log loss, new minus old, by match (C-a, D-a)
    python -m models.intl.backtest.confirm matches odi      every held-out match, new minus old: what can stop the new model (C-b, D-b)
    python -m models.intl.backtest.confirm context odi      what else was declared to be read, and decides nothing: prices after the toss, totals,
                                                            draws, weights beside Elo, kinds of match, the ODIs with a price
    ... --out DIR       somewhere else (a rehearsal)            ... --again REASON      a second run, which is refused without a reason

The old model's fits are the lab's "base" on the data the new one reads, so both price the same deliveries. Its matches are simulated again
with the batting orders, bowling plans and new men's roles the new one gets, all from earlier matches by one rule (plans.RULE), and in Tests
with swings sized once on 2015 to 2018, as the new one's were:

    python -m models.intl.backtest sim adopted <the sixteen folds> --name same --edit models.intl.uncertainty.sizing:edit_early      Tests
    python -m models.intl.backtest.odi sim <the sixteen folds> --name same                                                           ODIs

Written to data/backtest/<format>/: sized_balls.csv and sized_matches.csv (one row a match), sized_misses.csv (runs and wickets said and made,
by kind of delivery), sized_calibration.json (how often each outcome came against how often it was said, for the page) and sized.json (the
declared results and the context, each with the commit that made it).
"""
# %% imports
import argparse
import json
import pickle
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl import config
from models.intl.backtest import elo as elo_mod
from models.intl.backtest import folds, lab, odi, report, scoring, simulate, variants
from models.intl.config import FORMATS, FULL_MEMBERS
from models.intl.plans import RULE

NEW = {"test": "sized", "odi": "odi_sized"}
OLD = {"test": ("adopted", "same"), "odi": (odi.VARIANT, "same")}      # the old model's matches: (variant, simulation)
KIN = {"test": "size7", "odi": "osize6"}      # the lab's variant with the same terms: whose view of the held-out men is used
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
    """The fold's held-out deliveries as the new model prices them, everything as it stood at the cut-off: (one row each, the chances of every
    outcome, the deliveries themselves, the runs each was expected to bring)."""
    from models.intl.fit import build_design, map_env, predict_eta, probs_from_eta
    m = pickle.loads((folds.fold_dir(NEW[key], fold) / "model.pkl").read_bytes())
    cut, end = folds.window(fold)
    if pd.Timestamp(m["ref_date"]) >= cut:
        raise RuntimeError(f"{fold}: the fit reaches {m['ref_date']}, past the cut-off")
    g = lab.fold_rows(f[f["date"] < end], key, fold)
    seen, test = g[g["date"] < cut], lab.held_out_rows(g, cut, key, KIN[key])
    d, P = lab.held_out(test, map_env(seen, test), m["idx"], FORMATS[key], m["lam"], m["W"], build_design, predict_eta, probs_from_eta, m["blocks"], chances=True)
    worth = seen.groupby("y")["runs_total"].mean().reindex(range(P.shape[1])).fillna(0.0).to_numpy()      # an outcome's runs, extras included
    return d, P, test[["match_id", "inn", "date", "y", "runs_total", "bat_team", "bowl_team"]], P @ worth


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


def balls(key, fl=ORDER, out=OUT):
    one_design(key, fl)
    f, rows, old, new, parts, cuts = lab.frame(key), [], [], [], [], []
    for fold in fl:
        a, P, r, total = deliveries(key, fold, f)
        parts.append((P.astype(np.float32), r, total))
        cuts.append({"from": str(folds.cut_of(fold).date()), "to": str(r["date"].max().date()), "balls": len(r), "matches": int(r["match_id"].nunique())})
        b = pd.read_parquet(folds.fold_dir(f"lab_{key}_base", fold) / "balls.parquet")
        if not (a["match_id"].to_numpy() == b["match_id"].to_numpy()).all() or not (a["runs"].to_numpy() == b["runs"].to_numpy()).all():
            raise RuntimeError(f"{fold}: the two models were not scored on the same deliveries")
        old.append(b), new.append(a)
        rows.append(pd.DataFrame(dict(fold=fold, match_id=a["match_id"], date=a["date"], balls=1, old=b["loss"].to_numpy(), new=a["loss"]))
                    .groupby(["fold", "date", "match_id"], as_index=False).sum())
    d = pd.concat(rows, ignore_index=True)
    d.to_csv(out / key / "sized_balls.csv", index=False, float_format="%.5f")
    misses(pd.concat(old, ignore_index=True), pd.concat(new, ignore_index=True)).to_csv(out / key / "sized_misses.csv", index=False, float_format="%.4f")
    c = scoring.calibration(np.concatenate([p for p, _, _ in parts]).astype(float), pd.concat([r for _, r, _ in parts], ignore_index=True),
                            np.concatenate([t for _, _, t in parts]), cuts)
    (out / key / "sized_calibration.json").write_text(json.dumps(c, indent=1))
    return {"log_loss_old": d["old"].sum() / d["balls"].sum(), "log_loss_new": d["new"].sum() / d["balls"].sum(), "balls": int(d["balls"].sum()),
         "new_minus_old": ratio(d["new"] - d["old"], d["balls"]),
         "folds": {k: g["new"].sum() / g["balls"].sum() - g["old"].sum() / g["balls"].sum() for k, g in d.groupby("fold", sort=False)}}


# %% matches
def one_design(key, fl):
    """Refuse fits that are not of the design as it now stands: its settings and its file of sizes."""
    now = variants.fingerprint(variants.get(NEW[key])) if key == "test" else odi.fingerprint(NEW[key])
    for fold in fl:
        if json.loads((folds.fold_dir(NEW[key], fold) / "meta.json").read_text())["fingerprint"] != now:
            raise RuntimeError(f"{NEW[key]}/{fold} was fitted with other settings or sizes than the design now has")


def same_footing(key, fl):
    """Refuse to compare runs that got their line-ups by different rules, or in which a match is priced by one model only."""
    load = (lambda v, s: simulate.load_sims(v, s, fl)) if key == "test" else (lambda v, s: odi.load_sims(fl, v, s))
    new, old = load(NEW[key], "base"), load(*OLD[key])
    rules = {tuple(r) for d in (new, old) for r in d.reindex(columns=["plans", "rule"]).drop_duplicates().itertuples(index=False)}
    if len(rules) != 1 or set(rules) != {("before", RULE)}:
        raise RuntimeError(f"the two models got their orders and plans by {sorted(map(str, rules))}, not all by {RULE} from earlier matches")
    if set(new["match_id"]) != set(old["match_id"]):
        raise RuntimeError(f"{len(set(new['match_id']) ^ set(old['match_id']))} matches are priced by one of the two models only")
    return new, old


def fresh(key, fl):
    """Refuse simulations made from other parameters than their fold now holds."""
    for variant, name in ((NEW[key], "base"), OLD[key]):
        for fold in fl:
            d = folds.fold_dir(variant, fold)
            if "made_from" not in simulate.saved(d / f"sim_{name}.parquet", d / "sim_params.json"):
                raise RuntimeError(f"{variant}/{fold}: nobody wrote down which parameters sim_{name} was made from")


def rows(key, fl=ORDER):
    """One row a match for both models (new, old): side A's chance if the match is decided, before and after the toss (_toss) and as published
    (_published: half Elo on the log-odds, in every Test and in ODIs with an associate); in Tests the chance of a draw and the three-way loss;
    and what the range quoted for the first innings lost (_innings, runs). y is 1 if A won, 0 if B did, a half for a tied ODI, else missing."""
    one_design(key, fl)
    fresh(key, fl)
    sims = same_footing(key, fl)
    if key == "test":
        names = {"new": f"{NEW[key]}:base", "old": ":".join(OLD[key])}
        elo = elo_mod.load(folds.BASE / "elo_ext.parquet", ORDER)
        d, q = (report.frame(list(names.values()), fl, toss=t, elo=elo) for t in (False, True))
        q, res = q.set_index("match_id").loc[d["match_id"]], d["res"].to_numpy()
        y, half = np.select([res == "A", res == "B"], [1.0, 0.0], np.nan), np.ones(len(d), bool)
    else:
        d = odi.frame(fl, NEW[key], "base", also=[("old", *OLD[key])]).rename(columns={"f_pre": "f_pre_new", "f_toss": "f_toss_new"})
        y, half = d["y"].to_numpy(float), ~(d["A"].isin(FULL_MEMBERS) & d["B"].isin(FULL_MEMBERS)).to_numpy()
    out = d[["fold", "date", "match_id", "A", "B", "home", "first", "res"]].assign(y=y, elo=d["elo_cut_A"])
    for k, t in enumerate(("new", "old")):
        if key == "test":
            a, b, x = (d[f"{names[t]}_{s}"].to_numpy(float) for s in ("A", "B", "draw"))
            out[t], out[f"{t}_toss"], out[f"{t}_draw"] = scoring.two_way(a, b), scoring.two_way(q[f"{names[t]}_A"], q[f"{names[t]}_B"]), x
            out[f"{t}_three"], out[f"{t}_innings"] = scoring.ll3_each(a, b, x, res), scoring.innings_loss(one(d, names[t]))
        else:
            s = sims[k].set_index("match_id").loc[d["match_id"]].reset_index()
            out[t], out[f"{t}_toss"] = d[f"f_pre_{t}"].to_numpy(float), d[f"f_toss_{t}"].to_numpy(float)
            out[f"{t}_innings"] = scoring.innings_loss(s.assign(t1=s["t1"].where(s["t1_full"].astype(bool))), [""])
        out[f"{t}_published"] = np.where(half, odi.blend(out[t], out["elo"]), out[t])
    return out


def change(new, old):
    """Two models' losses of the same matches, and the difference with its 95% interval. A match without the loss is left out."""
    k = ~(np.isnan(new) | np.isnan(old))
    return {"matches": int(k.sum()), "old": float(old[k].mean()), "new": float(new[k].mean()),
            "new_minus_old": {a: b for a, b in scoring.paired_bootstrap(new[k], old[k]).items() if a != "p_a_better"}}


def matches(key, fl=ORDER, out=OUT):
    """What can stop the new model, each a measure of the simulator alone: the two-way loss of decided matches, in Tests the three-way loss of all
    of them, and the loss of the range quoted for the first innings. A measure stops it if its 95% interval lies wholly above zero. The
    prices as published come after them and stop nothing."""
    d = rows(key, fl)
    d.to_csv(out / key / "sized_matches.csv", index=False, float_format="%.5f")
    y = d["y"].to_numpy()
    two = lambda c: np.where(np.isnan(y), np.nan, scoring.ll2_each(d[c], np.nan_to_num(y)))
    r = {"two_way": change(two("new"), two("old"))}
    if key == "test":
        r["three_way"] = change(d["new_three"].to_numpy(), d["old_three"].to_numpy())
    r["first_innings"] = change(d["new_innings"].to_numpy(), d["old_innings"].to_numpy())
    return {**r, "stopped_by": [k for k, v in r.items() if v["new_minus_old"]["lo"] > 0], "published": change(two("new_published"), two("old_published")),
            "elo": float(np.nanmean(two("elo")))}


# %% context: read after the two rules, and part of neither
def one(d, entry):
    """A Test frame with one entry's totals under plain names."""
    return d.rename(columns={c: c.split("|", 1)[1] for c in d.columns if c.startswith(f"{entry}|")})


def beside(cols, y, fold):
    """Weights on the log-odds of several forecasts of the same matches, with standard errors, and the loss with the weights of the other folds."""
    s = scoring.stack(list(cols.values()), y, fold)
    return {**{k: [float(b), float(e)] for k, b, e in zip(cols, s["coef"], s["se"])}, "log_loss_other_folds": float(s["lofo"].mean())}


def after_toss(d):
    """The loss once the toss is known, and how often the side batting first was said to win and did (of the decided; a tie counts half)."""
    k = d["y"].notna().to_numpy()
    y, first = d["y"].to_numpy()[k], (d["first"] == "A").to_numpy()[k]
    r = change(*(scoring.ll2_each(d[f"{t}_toss"].to_numpy()[k], y) for t in ("new", "old")))
    for t in ("new", "old"):
        p = d[f"{t}_toss"].to_numpy()[k]
        r[f"batting_first_said_{t}"] = float(np.where(first, p, 1 - p).mean())
    return {**r, "batting_first_won": float(np.where(first, y, 1 - y).mean())}


def context_test(fl=ORDER):
    s, names = rows("test", fl), {"new": f"{NEW['test']}:base", "old": ":".join(OLD["test"])}
    d = report.frame(list(names.values()), fl, elo=elo_mod.load(folds.BASE / "elo_ext.parquet", ORDER)).set_index("match_id").loc[s["match_id"]].reset_index()
    res, home, r = d["res"].to_numpy(), (d["home"] == "A").to_numpy(), {"matches": len(d), "after_the_toss": after_toss(s)}
    k = np.isin(res, ["A", "B"])
    y, g = (res[k] == "A").astype(float), d["fold"].to_numpy()[k]
    for tag, e in names.items():
        a, p, length = d[f"{e}_A"].to_numpy(float), s[tag].to_numpy()[k], one(d, e)
        r[tag] = {"draws": {"said": float(s[f"{tag}_draw"].mean()), "were": float((res == "draw").mean())},
                  "home": {"said": float(a[home].mean()), "won": float((res[home] == "A").mean()), "matches": int(home.sum())},
                  "favourites": scoring.calibration_table(p, y).to_dict(orient="records"), "slope": beside({"model": p}, y, g)["model"],
                  "beside_elo": beside({"model": p, "elo": s["elo"].to_numpy()[k]}, y, g),
                  "first_innings": scoring.totals_table(length), "overs": {"said": float(length["x_overs"].mean()), "were": float(d["overs"].mean())}}
    return r


def context_odi(fl=ORDER):
    s = rows("odi", fl)
    d = odi.frame(fl, NEW["odi"], "base", prices=pd.read_csv(odi.PRICES, dtype={"match_id": str}), also=[("old", *OLD["odi"])])
    d = d.rename(columns={"f_pre": "f_pre_new"})
    y, full = d["y"].to_numpy(), d["A"].isin(FULL_MEMBERS).astype(int) + d["B"].isin(FULL_MEMBERS).astype(int)
    loss = {t: odi.ll_each(d[f"f_pre_{t}"], y) for t in ("new", "old")}
    loss["elo"] = odi.ll_each(d["elo_cut_A"], y)
    r = {"matches": len(d), "after_the_toss": after_toss(s), "kinds": []}
    for name, q in (("two full members", full == 2), ("one full member", full == 1), ("two associates", full == 0)):
        q = q.to_numpy()
        r["kinds"].append({"matches of": name, "n": int(q.sum()), **{t: float(v[q].mean()) for t, v in loss.items()},
                           "new_minus_old": {k: v for k, v in scoring.paired_bootstrap(loss["new"][q], loss["old"][q]).items() if k != "p_a_better"}})
    dec = y != 0.5
    for tag, v, nm in (("new", NEW["odi"], "base"), ("old", *OLD["odi"])):
        sims = odi.load_sims(fl, v, nm)
        sims = sims[sims["match_id"].isin(set(d["match_id"]))]
        both = sims["A"].isin(FULL_MEMBERS) & sims["B"].isin(FULL_MEMBERS)
        p, g = d[f"f_pre_{tag}"].to_numpy(float), d["fold"].to_numpy()
        r[tag] = {"first_innings": odi.totals(sims), "first_innings_full_members": odi.totals(sims[both]),
                  "favourites": scoring.calibration_table(p[dec], y[dec]).to_dict(orient="records"),
                  "slope": beside({"model": p[dec]}, y[dec], g[dec])["model"],
                  "beside_elo": beside({"model": p[dec], "elo": d["elo_cut_A"].to_numpy(float)[dec]}, y[dec], g[dec]),
                  "home": {"said": float(p[d["home"].eq("A")].mean()), "won": float(y[d["home"].eq("A")].mean()), "matches": int(d["home"].eq("A").sum())}}
    r["priced"] = []
    for st in odi.STATES:
        if f"mkt_{st}" not in d:
            continue
        q = d[f"mkt_{st}"].notna().to_numpy()
        m = odi.ll_each(d[f"mkt_{st}"][q], y[q])
        for tag in ("new", "old"):
            r["priced"].append({"price": st, "forecast": tag, "n": int(q.sum()), "market": float(m.mean()), "loss": float(loss[tag][q].mean()),
                                "minus_market": {k: v for k, v in scoring.paired_bootstrap(loss[tag][q], m).items() if k != "p_a_better"}})
    return r


def context(key, fl=ORDER, out=OUT):
    return {"test": context_test, "odi": context_odi}[key](fl)


# %% once
def made():
    """Which code made a result: when, the commit, and what had changed in the tracked files since."""
    git = lambda *a: subprocess.run(["git", *a], cwd=config.ROOT, capture_output=True, text=True).stdout.strip()
    return {"at": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d %H:%M UTC"), "commit": git("rev-parse", "HEAD"),
            "changed_since": git("status", "--porcelain", "--untracked-files=no").splitlines()}


def once(key, part, out=OUT, again=None, fl=ORDER, run=None):
    """Run a part (or `run`, of another model's confirmation) and keep its result. A part that has been run is refused; with a reason it runs again, and the first result stays on file."""
    p = Path(out) / key / "sized.json"
    s = json.loads(p.read_text()) if p.exists() else {}
    if part in s and not again:
        raise SystemExit(f"{part} {key} was run at {s[part]['made']['at']}: the comparison is made once (--again REASON to repeat it)")
    p.parent.mkdir(parents=True, exist_ok=True)
    r = {**(run or {"balls": balls, "matches": matches, "context": context}[part])(key, fl, Path(out)), "made": made()}
    if part in s:
        s.setdefault("earlier", []).append({"part": part, "run_again_because": again, **s[part]})
    p.write_text(json.dumps({**s, part: r}, indent=1) + "\n")
    print(json.dumps(r, indent=1))
    return r


if __name__ == "__main__":
    ap = argparse.ArgumentParser(prog="python -m models.intl.backtest.confirm")
    ap.add_argument("part", choices=["balls", "matches", "context"])
    ap.add_argument("key", choices=["test", "odi"])
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--again")
    ap.add_argument("--folds", help="some of the folds, for a rehearsal (needs --out)")
    a = ap.parse_args()
    if a.folds and Path(a.out) == OUT:
        ap.error("--folds is for a rehearsal: give --out as well")
    once(a.key, a.part, a.out, a.again, a.folds.split(",") if a.folds else ORDER)
