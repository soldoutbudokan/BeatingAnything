"""The new T20 design (models/ipl/design.py) against the published one on the IPL seasons 2019 to 2026, once, by the rules declared in
reports/cricket-sized-declaration-2026-12-28.md (part E).

    python -m models.ipl.confirm balls         every held-out IPL delivery: log loss, new minus old, by match (E-a)
    python -m models.ipl.confirm matches       every held-out match, new minus old: what can stop the new design (E-b)
    python -m models.ipl.confirm context       what else was declared to be read, and decides nothing
    ... --out DIR       somewhere else (a rehearsal)            ... --again REASON      a second run, which is refused without a reason

Both designs are fitted on what was bowled before each season and forecast its matches from earlier matches only, with equally many simulations:

    python -m models.ipl.walkforward fit 2019 ... 2026;          python -m models.ipl.walkforward repaired 2019 ... 2026        the published design
    python -m models.ipl.walkforward sized fit|forecast 2019 ... 2026                                                            the new one

The old design's forecasts are those of its process as repaired on 22 December, without the season's corrections, which the new design does not have
either; the old design with them is read as context. Written to data/backtest/ipl/: sized_balls.csv, sized_matches.csv and sized.json.
"""
# %% imports
import argparse
import json
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl.backtest import scoring
from models.intl.config import file_stamp
from models.ipl import walkforward as wf
from models.ipl.config import PROC

SEASONS = tuple(range(2019, 2027))
FILES = {"old": ("", "_plan"), "new": ("_t20", "_t20")}       # a design's name in walkforward.py, and the end of its forecasts' file


# %% what a result may be made from
def fresh(seasons=SEASONS, forecasts=True):
    """Refuse fits that are not of the design as it now stands, simulator parameters of another fit, and forecasts from other parameters."""
    for tag, (name, end) in FILES.items():
        with wf.design(name):
            for y in seasons:
                fit = pickle.loads(wf.model_path(y).read_bytes())
                if fit.get("stamp") != wf.stamp():
                    raise RuntimeError(f"{tag} {y}: fitted with other settings or sizes than the design now has")
                if pd.Timestamp(fit["ref_date"]) >= wf.cutoff(wf.ipl_matches(), y):
                    raise RuntimeError(f"{tag} {y}: the fit has seen the season")
                now = file_stamp(wf.params_path(y))
                info = json.loads(wf.info_path(y).read_text())
                if (info["stamp"], info["params"]) != (wf.stamp(), now):
                    raise RuntimeError(f"{tag} {y}: the simulator's parameters are not this fit's")
                if forecasts and set(pd.read_parquet(PROC / f"process_{y}{end}.parquet")["made_from"]) != {now}:
                    raise RuntimeError(f"{tag} {y}: the forecasts were made from other parameters")


# %% deliveries
def change(d, n, draws=10000, seed=0):
    """Sum of d over sum of n with a 95% interval, matches drawn again with replacement."""
    d, n = np.asarray(d, float), np.asarray(n, float)
    k = np.random.default_rng(seed).integers(0, len(d), (draws, len(d)))
    lo, hi = np.percentile(d[k].sum(1) / n[k].sum(1), [2.5, 97.5])
    return dict(diff=float(d.sum() / n.sum()), lo=float(lo), hi=float(hi), matches=len(d))


def balls(out, seasons=SEASONS):
    fresh(seasons, forecasts=False)
    d = pd.concat([wf.balls(y).assign(season=y) for y in seasons], ignore_index=True)
    d.to_csv(out / "sized_balls.csv", index=False, float_format="%.5f")
    n = d["balls"].sum()
    return {"balls": int(n), "log_loss_old": d["published"].sum() / n, "log_loss_new": d["sized"].sum() / n,
            "new_minus_old": change(d["sized"] - d["published"], d["balls"]),
            "seasons": {str(y): (g["sized"].sum() - g["published"].sum()) / g["balls"].sum() for y, g in d.groupby("season")}}


# %% matches
def rows(seasons=SEASONS, more=None):
    """One row a match and state: both designs' chance for team1, the loss of the range each quotes for the first innings once the toss is known, and
    the result. more: other forecasts to put beside them, {name: end of the file}. A match that one of them lacks is an error."""
    keys, out = ["match_id", "state"], None
    for tag, end in {**{t: e for t, (_, e) in FILES.items()}, **(more or {})}.items():
        d = pd.concat([pd.read_parquet(PROC / f"process_{y}{end}.parquet") for y in seasons], ignore_index=True)
        d = d.assign(match_id=d["match_id"].astype(str), loss=scoring.innings_loss(d.rename(columns={"t1_actual": "t1"}), [""]))
        x = d[[*keys, "p_team1", "t1_mean", "sims", "loss"]].rename(columns=lambda c: c if c in keys else f"{tag}_{c}")
        if out is None:
            out = d[[*keys, "date", "year", "team1", "team2", "venue", "team1_won", "team1_bat_first", "t1_actual"]]
        n = len(out)
        out = out.merge(x, on=keys, validate="one_to_one")
        if not len(out) == n == len(x):
            raise RuntimeError(f"{tag}: not the same matches as the others")
    if (out["old_sims"] != out["new_sims"]).any():
        raise RuntimeError("the two designs were not simulated equally often")
    return out.sort_values(["date", *keys]).reset_index(drop=True)


def against(new, old):
    """Two forecasts' losses of the same matches and the difference, with its 95% interval."""
    return {"matches": len(new), "old": float(np.mean(old)), "new": float(np.mean(new)),
            "new_minus_old": {a: b for a, b in scoring.paired_bootstrap(np.asarray(new), np.asarray(old)).items() if a != "p_a_better"}}


def matches(out, seasons=SEASONS):
    """What can stop the new design: the loss of the winner before the team news, the same once the toss is known, and the loss of the range quoted for
    the first innings. A measure stops it if its 95% interval lies wholly above zero. A tie, settled by a super over, has no winner here."""
    fresh(seasons)
    d = rows(seasons)
    d.to_csv(out / "sized_matches.csv", index=False, float_format="%.5f")
    r = {}
    for s in wf.STATES:
        q = d[(d["state"] == s) & d["team1_won"].isin([0.0, 1.0])]
        r[s] = against(*(scoring.ll2_each(q[f"{t}_p_team1"], q["team1_won"]) for t in ("new", "old")))
    q = d[(d["state"] == "post_toss") & d["t1_actual"].notna()]
    r["first_innings"] = against(q["new_loss"], q["old_loss"])
    return {**r, "stopped_by": [k for k, v in r.items() if v["new_minus_old"]["lo"] > 0]}


# %% context: read after the two rules, and part of neither
def context(out, seasons=SEASONS):
    fresh(seasons)
    d, m = rows(seasons, {"form": "_form"}), wf.ipl_matches()
    m = m[m["year"] >= wf.ELO_START].reset_index(drop=True)
    cfg = wf.tune_elo(m, min(seasons))
    m = m.assign(elo=wf.elo(m, cfg["K"], cfg["carry"]), match_id=m["match_id"].astype(str))
    d = d.merge(m[["match_id", "elo"]], on="match_id", validate="many_to_one")
    r = {"elo": cfg}
    for s in wf.STATES:
        q = d[(d["state"] == s) & d["team1_won"].isin([0.0, 1.0])]
        y = q["team1_won"].to_numpy()
        loss = {k: scoring.ll2_each(q[c], y) for k, c in (("new", "new_p_team1"), ("old", "old_p_team1"), ("old_with_season_corrections", "form_p_team1"), ("elo", "elo"))}
        r[s] = {"matches": len(q), "coin": float(np.log(2)), **{k: float(v.mean()) for k, v in loss.items()},
                "new_minus": {k: {a: b for a, b in scoring.paired_bootstrap(loss["new"], v).items() if a != "p_a_better"} for k, v in {**loss, "coin": np.full(len(q), np.log(2))}.items() if k != "new"},
                "favourites": scoring.calibration_table(q["new_p_team1"].to_numpy(), y).to_dict(orient="records"),
                "seasons": {str(k): {t: float(scoring.ll2_each(g[f"{t}_p_team1"], g["team1_won"]).mean()) for t in ("new", "old")} for k, g in q.groupby("year")}}
    q = d[(d["state"] == "post_toss") & d["t1_actual"].notna()]
    r["first_innings"] = {t: {"bias": float((q[f"{t}_t1_mean"] - q["t1_actual"]).mean()), "rmse": float(np.sqrt(((q[f"{t}_t1_mean"] - q["t1_actual"]) ** 2).mean()))} for t in ("new", "old", "form")}
    return r


# %% once
def main(argv=None):
    from models.intl.backtest import confirm
    a = argparse.ArgumentParser(prog="python -m models.ipl.confirm")
    a.add_argument("part", choices=["balls", "matches", "context"]), a.add_argument("--again"), a.add_argument("--out", default=str(wf.OUT.parent))
    a.add_argument("--seasons", help="some of the seasons, for a rehearsal (needs --out)")
    a = a.parse_args(argv)
    if a.seasons and Path(a.out) == wf.OUT.parent:
        raise SystemExit("--seasons is for a rehearsal: give --out as well")
    seasons = tuple(int(y) for y in a.seasons.split(",")) if a.seasons else SEASONS
    run = {"balls": balls, "matches": matches, "context": context}[a.part]
    return confirm.once("ipl", a.part, Path(a.out), a.again, seasons, run=lambda key, s, out: run(out / key, s))


if __name__ == "__main__":
    main()
