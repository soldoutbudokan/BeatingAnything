"""IPL walk-forward: a pre-match win chance for every match of a season from a model fitted before the season.

For season Y the ball model is fitted on every T20 delivery dated before the season's first IPL match, with the
adopted settings (static/hyper.json). Player covariates, extras tables and the match shock are rebuilt from those
deliveries too, so the simulator parameters hold nothing from season Y. The lineups come from models/ipl/process.py
at its two information states (pre_news, post_toss). A results-only Elo is carried beside it as the benchmark.

    python -m models.ipl.walkforward fit 2023 2024 2025 2026      (heavy: one fit at a time, each warm-started
                                                                   from the season before)
    python -m models.ipl.walkforward forecast 2023 2024 2025 2026 (simulations; one process per season is fine)
    python -m models.ipl.walkforward table                        (data/backtest/ipl/forecasts.csv, with Elo)

The same three commands with 2015 ... 2022 make the earlier block, eleven a side, in forecasts_2015_2022.csv. The shock
build sizes the match and innings shocks on the other seasons' held-out innings:

    python -m models.ipl.walkforward spread 2015 ... 2026         (how far each season's innings landed from its fold)
    python -m models.ipl.walkforward shock 2015 ... 2026          (forecasts with those sizes; one process per season is fine)
    python -m models.ipl.walkforward shock                        (all twelve seasons into forecasts_shock.csv)

What is and is not walk-forward is set out in reports/cricket-ipl-walkforward-declaration-2026-12-21.md and
reports/cricket-ipl-walkforward-2015-2022-declaration-2026-12-21.md. Scoring against prices is
models/ipl/market/walkforward_score.py.
"""
# %% imports
import json
import os
import pickle
import re
import sys
import time

import numpy as np
import pandas as pd

from models.ipl.config import PROC, ROOT

OUT = ROOT / "data" / "backtest" / "ipl"
FORECASTS = OUT / "forecasts.csv"
STATES = ("pre_news", "post_toss")
MAIN_FROM = 2023            # the first block's seasons; an earlier block has its own table and its own Elo settings
EXTRAS_SEASONS = 3          # extras tables: this many IPL seasons before the forecast season
SHOCK_SEASONS = 4           # match shock: residuals of this many IPL seasons before it
MAXITER = 800
SIMS_LONG = 20000           # simulations a match for the earlier block and both sides of the shock comparison, where
                            # the noise of 4,000 would be as large as the change being measured
HELD_OUT = tuple(range(2015, 2027))   # the seasons whose held-out innings size the shocks: all of them, always
ELO_START, ELO_BASE = 2008, 1500.0
ELO_GRID = dict(K=(8, 12, 16, 20, 24, 32), carry=(0.5, 0.7, 0.85, 1.0))
ELO_TUNE_FROM = 2012        # Elo settings are picked on seasons from here to the one before the first scored season


def model_path(year):
    return PROC / f"model_wf_{year}.pkl"


def params_path(year):
    return PROC / f"sim_params_roll_{year}.json"


# %% cut-offs
def ipl_matches(m=None):
    """IPL rows of matches.parquet with the calendar year and current franchise names, in playing order."""
    from models.ipl.team import canon_team
    m = pd.read_parquet(PROC / "matches.parquet") if m is None else m
    m = m[m["comp"].astype(str) == "IPL"].sort_values(["date", "match_id"]).reset_index(drop=True).copy()
    m["year"] = m["date"].dt.year
    for c in ("team1", "team2", "winner"):
        m[c] = m[c].astype(object).where(m[c].notna(), "").map(lambda s: canon_team(s) if s else "")
    return m


def cutoff(m, year):
    """The date of the season's first IPL match: a fold is fitted on deliveries dated before it."""
    d = m.loc[m["year"] == year, "date"]
    if not len(d):
        raise ValueError(f"no IPL match in {year}")
    return pd.Timestamp(d.min())


def fold_covariates(train, styles, cov_all):
    """Player covariates (role, league mix, experience) from the training deliveries alone. Date of birth is a
    fixed fact and is carried over."""
    from models.ipl.prep import player_covariates
    cov = player_covariates(train, styles)
    if "dob" in cov_all:
        cov["dob"] = cov_all["dob"].reindex(cov.index)
    return cov


# %% fit
def fit_fold(year, f=None, cov_all=None, styles=None, warm=None, maxiter=MAXITER, tol=1e-9, verbose=True):
    """Fit season `year`'s model and save it as model_wf_<year>.pkl (the layout models.ipl.ratings.Model reads).
    warm: coefficients of an earlier fold to start from. The index (players, venues, league-seasons) is the whole
    frame's, as in holdout.py, so every fold has the same shape; a column with no training delivery stays at its
    prior. Returns the coefficient matrix."""
    from models.ipl.final_fit import best_hyper
    from models.ipl.fit import fit_model, indices, load
    if f is None:
        f, cov_all = load()
    if styles is None:
        styles = pd.read_parquet(PROC / "styles.parquet")
    cut = cutoff(ipl_matches(), year)
    idx = indices(f)
    train = f[f["date"] < cut].reset_index(drop=True)
    cov = fold_covariates(train, styles, cov_all)
    H, lam, _ = best_hyper()
    ck = PROC / f"wf_ckpt_{year}.npy"
    if warm is not None and not ck.exists():
        np.save(ck, warm)
    t = time.time()
    fitr, D, _ = fit_model(train, cov, lam, H, train["date"].max(), maxiter=maxiter, idx=idx, tol=tol, checkpoint=ck)
    sd = 1.0 / np.sqrt(fitr.hessian_diag())
    with open(model_path(year), "wb") as fh:
        pickle.dump(dict(W=fitr.W, sd=sd, blocks=D.blocks, p=D.p, half_life=H, lam=lam,
                         ref_date=str(train["date"].max().date()), iters=int(fitr.res.nit), loss=float(fitr.res.fun),
                         n=int(fitr.n), idx=idx, cutoff=str(cut.date()), opts=fitr.opts,
                         secs=round(time.time() - t), fg_calls=int(fitr.nit)), fh)
    cov.to_parquet(PROC / f"covariates_wf_{year}.parquet")
    ck.unlink(missing_ok=True)
    if verbose:
        print(f"fit {year}: cut-off {cut.date()} n={fitr.n:,} iters={fitr.res.nit} {time.time() - t:.0f}s "
              f"loss={fitr.res.fun:.1f} {fitr.res.message}", flush=True)
    return fitr.W


# %% simulator parameters
def scoring_direction(cs, labels, runs):
    """The unit direction in which the season terms move as scoring rises: their slope on runs a ball across seasons.
    cs: season terms (one row per label), labels: "IPL|2008", ..., runs: {year: runs a ball}. Two seasons that scored
    alike cannot set it, as they could when it was the difference between them."""
    r = np.array([runs[y] for y in runs], float)
    E = np.stack([cs[labels.index(f"IPL|{y}")] for y in runs])
    v = (r - r.mean()) @ (E - E.mean(0))
    return v / np.sqrt((v ** 2).sum())


def seen_only(pos, seen):
    """A player index restricted to players with a training delivery, positions unchanged."""
    return {p: i for p, i in pos.items() if p in seen}


def write_params(year, f=None, styles=None):
    """sim_params_roll_<year>.json from the fold model: ratings as of the cut-off, season `year` played in the
    environment fitted for the season before, extras and match shock from the seasons before. The shock's direction is
    fitted on every IPL season before `year` (scoring_direction)."""
    from models.ipl.ratings import (Model, estimate_match_shock, extras_dists, folded_players, last_played,
                                    load_people, write_sim_params)
    M = Model(model_path(year))
    if f is None:
        f = pd.read_parquet(PROC / "frame.parquet")
        f = f[~f["reduced"]].reset_index(drop=True)
    if styles is None:
        styles = pd.read_parquet(PROC / "styles.parquet")
    cut = pd.Timestamp(M.m["cutoff"])
    train = f[f["date"] < cut].reset_index(drop=True)
    cov = pd.read_parquet(PROC / f"covariates_wf_{year}.parquet")
    BAT, BOWL, pb, pw = folded_players(M, cov, styles, last_top=last_played(train), ref_date=cut,
                                       proj_date=f"{year}-04-15")
    ex, exs = extras_dists(train, since=f"{year - EXTRAS_SEASONS}-01-01")
    last = f"IPL|{year - 1}"
    ipl = train[train["comp"].astype(str) == "IPL"]
    runs = ipl.groupby(ipl["date"].dt.year)["runs_total"].mean().to_dict()
    way = scoring_direction(M.blk("cs"), M.blocks["cs"][1], runs)
    shock = estimate_match_shock(M, train, cov, BAT, BOWL, exs, since=f"{year - SHOCK_SEASONS}-01-01", direction=way)
    # players with no delivery before the cut-off fall back to the simulator's unseen-player prior
    M.bat_pos = seen_only(M.bat_pos, set(train["batter"]))
    M.bowl_pos = seen_only(M.bowl_pos, set(train["bowler"]))
    pool = sorted(set(M.bat_pos) | set(M.bowl_pos))
    venues = sorted(set(train["venue"].astype(str)))
    write_sim_params(M, BAT, BOWL, pb, pw, ex, pool, venues, styles, load_people(), path=params_path(year),
                     env_alias={f"IPL|{year}": last}, default_env=last,
                     match_shock={"sd": round(shock["sd"], 4), "innings_sd": round(shock["innings_sd"], 4),
                                  "dir": shock["dir"]})
    info = dict(year=year, cutoff=str(cut.date()), train_rows=int(len(train)), iters=M.m["iters"], secs=M.m.get("secs"),
                converged=M.m["iters"] < MAXITER,
                shock_sd=shock["sd"], shock_innings_sd=shock["innings_sd"], shock_matches=shock["n_matches"],
                shock_runs_per_unit=shock["runs_per_ball_per_unit"], shock_direction_seasons=[min(runs), max(runs)],
                batters=len(M.bat_pos), bowlers=len(M.bowl_pos))
    (PROC / f"wf_fold_{year}.json").write_text(json.dumps(info, indent=1))
    return info


# %% shocks sized on held-out innings
def held_out_spread(year, f=None, styles=None):
    """How far season `year`'s innings landed from its fold's expectation given who batted and bowled, by the recipe
    of ratings.estimate_match_shock: the covariance of a match's two innings and each innings' spread beyond that and
    ball-by-ball noise, in squared runs a delivery. The season is played in the environment of the one before, and the
    mean miss of its first innings and of its second innings is taken out. Matches without a result are left out: rain
    ended two chases after an over. Reads the season's scores, not who won."""
    from models.ipl.ratings import Model, estimate_match_shock, extras_dists, folded_players, last_played
    from models.ipl.tune import map_env
    M = Model(model_path(year))
    if f is None:
        f = pd.read_parquet(PROC / "frame.parquet")
        f = f[~f["reduced"]].reset_index(drop=True)
    if styles is None:
        styles = pd.read_parquet(PROC / "styles.parquet")
    cut = pd.Timestamp(M.m["cutoff"])
    train = f[f["date"] < cut].reset_index(drop=True)
    m = ipl_matches()
    played = set(m.loc[m["result"].isin(["win", "tie"]), "match_id"].astype(str))
    own = f[(f["comp"].astype(str) == "IPL") & (f["date"].dt.year == year) & f["match_id"].astype(str).isin(played)].reset_index(drop=True)
    cov = pd.read_parquet(PROC / f"covariates_wf_{year}.parquet")
    BAT, BOWL, _, _ = folded_players(M, cov, styles, last_top=last_played(train), ref_date=cut, proj_date=f"{year}-04-15")
    _, exs = extras_dists(train, since=f"{year - EXTRAS_SEASONS}-01-01")
    way = json.loads(params_path(year).read_text())["match_shock"]["dir"]
    s = estimate_match_shock(M, map_env(train, own), cov, BAT, BOWL, exs, since=f"{year}-01-01", direction=way)
    unit = json.loads((PROC / f"wf_fold_{year}.json").read_text())["shock_runs_per_unit"]   # from before the cut-off
    out = dict(year=year, matches=s["n_matches"], cov=s["residual_cov"], excess=float(np.mean(s["innings_excess_var"])),
               fold_runs_per_unit=unit)
    (PROC / f"wf_spread_{year}.json").write_text(json.dumps(out, indent=1))
    return out


def held_out_shock(year, spreads):
    """Match and innings shock sizes for fold `year` from the other seasons' held-out innings (spreads: rows of
    held_out_spread), averaged by matches and put in the fold's own units. Its own season is left out. Every season of
    HELD_OUT must be there: sizes from a part of them are other sizes."""
    if sorted(s["year"] for s in spreads) != list(HELD_OUT):
        raise ValueError(f"the shock sizes need every season from {HELD_OUT[0]} to {HELD_OUT[-1]}, once each")
    rest = [s for s in spreads if s["year"] != year]
    own = next(s for s in spreads if s["year"] == year)
    w = np.array([s["matches"] for s in rest], float)
    cov, exc = (float(np.average([s[k] for s in rest], weights=w)) for k in ("cov", "excess"))
    return dict(sd=float(np.sqrt(max(cov, 0.0)) / own["fold_runs_per_unit"]),
                innings_sd=float(np.sqrt(max(exc, 0.0)) / own["fold_runs_per_unit"]), seasons=sorted(s["year"] for s in rest))


# %% forecasts
def forecast_season(year, n=None, verbose=True, shock=None, suffix="", corrected=False):
    """Both information states for every full-length IPL match of `year` with a result, from the fold's parameters. Same loop
    and seeds as models.ipl.process.run; the lineup fallbacks read the fold's covariates. n: simulations a match (default:
    4,000 from 2023, as declared for the first block, and SIMS_LONG before). shock: {sd, innings_sd} to play with in place
    of the fold's own (the direction stays). corrected: put back, before each match, what the ratings have missed so far
    (models/ipl/form.py). Saved as process_<year><suffix>.parquet with n and the sizes in each row."""
    from models.ipl import form, process
    from models.ipl.sim import Params
    H = process.History()
    H.cov = pd.read_parquet(PROC / f"covariates_wf_{year}.parquet")
    n = n or (process.N_SIMS if year >= MAIN_FROM else SIMS_LONG)
    P = Params.load(params_path(year))
    if shock is not None:
        P.shock_sd, P.shock_inn_sd = float(shock["sd"]), float(shock["innings_sd"])
    F, unit = (form.load(year), form.unit_of(year)) if corrected else (None, None)
    ms = H.m[(H.m["year"] == year) & (H.m["result"].isin(["win", "tie"])) & (~H.m["reduced"])]
    rows = []
    for k, r in enumerate(ms.itertuples()):
        Q = P if F is None else form.Adjusted(P, *F.before(r.date), unit)
        for state in STATES:
            fc = process.forecast(Q, H, r, state, n=n, seed=10 * k + (state == "post_toss"))
            if fc is None:
                continue
            rows.append(dict(match_id=r.match_id, date=r.date, year=year, team1=r.team1, team2=r.team2, venue=r.venue,
                             state=state, result=r.result, team1_won=0.5 if not r.winner else float(r.winner == r.team1),
                             team1_bat_first=float(H.bat_first.get(r.match_id) == r.team1),
                             t1_actual=float(H.t1.get(r.match_id, np.nan)), sims=n, shock_sd=float(P.shock_sd),
                             shock_innings_sd=float(P.shock_inn_sd), **fc))
        if verbose and k % 20 == 0:
            print(f"forecast {year}{suffix}: {k + 1}/{len(ms)}", flush=True)
    out = pd.DataFrame(rows)
    path = PROC / f"process_{year}{suffix}.parquet"
    out.to_parquet(path.with_suffix(f".{os.getpid()}.tmp"), index=False)
    os.replace(path.with_suffix(f".{os.getpid()}.tmp"), path)
    return out


def forecast_is_current(year, suffix, sizes, n=SIMS_LONG):
    """True if process_<year><suffix>.parquet was simulated n times a match with these shock sizes."""
    path = PROC / f"process_{year}{suffix}.parquet"
    if not path.exists():
        return False
    d = pd.read_parquet(path)
    return ("sims" in d and bool((d["sims"] == n).all()) and np.allclose(d["shock_sd"], sizes["sd"], rtol=0, atol=1e-9)
            and np.allclose(d["shock_innings_sd"], sizes["innings_sd"], rtol=0, atol=1e-9))


def shock_pair(year, sizes):
    """Suffixes of the two forecasts X4 compares, both simulated SIMS_LONG times: the fold's own shocks and the held-out
    ones. `sizes` is held_out_shock's answer."""
    own = json.loads(params_path(year).read_text())["match_shock"]
    own = dict(sd=own["sd"], innings_sd=own["innings_sd"])
    base = "" if forecast_is_current(year, "", own) else "_long"          # the first block has 4,000 a match in its own file
    return {base: own, "_shock": sizes}


# %% Elo
def elo(m, K=20.0, carry=1.0, base=ELO_BASE):
    """Results-only Elo over IPL matches in playing order (m: date, year, team1, team2, winner, result). Returns
    team1's expected score before each match. Only wins update the ratings; at each new season a rating keeps
    `carry` of its distance from `base`. No home term; a new side starts at `base`."""
    R, e, year = {}, np.full(len(m), np.nan), None
    for i, r in enumerate(m.itertuples()):
        if year is not None and r.year != year:
            R = {t: base + carry * (v - base) for t, v in R.items()}
        year = r.year
        a, b = R.setdefault(r.team1, base), R.setdefault(r.team2, base)
        e[i] = 1.0 / (1.0 + 10 ** (-(a - b) / 400.0))
        if r.result == "win" and r.winner in (r.team1, r.team2):
            s = float(r.winner == r.team1)
            R[r.team1], R[r.team2] = a + K * (s - e[i]), b - K * (s - e[i])
    return e


def log_loss(p, y):
    p = np.clip(np.asarray(p, float), 1e-3, 1 - 1e-3)
    y = np.asarray(y, float)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def tune_elo(m, first_scored, start=ELO_TUNE_FROM, grid=ELO_GRID):
    """K and carry with the lowest log loss on decided matches of seasons start..first_scored-1. Matches from
    `first_scored` on are cut off before anything is scored, so they cannot move the choice."""
    m = m[m["year"] < first_scored].reset_index(drop=True)
    ok = ((m["year"] >= start) & (m["result"] == "win")).to_numpy()
    y = (m["winner"] == m["team1"]).astype(float).to_numpy()
    best = None
    for K in grid["K"]:
        for c in grid["carry"]:
            ll = float(log_loss(elo(m, K, c)[ok], y[ok]).mean())
            if best is None or ll < best[0] - 1e-12:
                best = (ll, K, c)
    return dict(K=float(best[1]), carry=float(best[2]), tune_log_loss=best[0], tune_matches=int(ok.sum()),
                tune_seasons=[start, first_scored - 1])


# %% table
def seasons_done(suffix=""):
    """Seasons with a process_<year><suffix>.parquet."""
    hits = (re.fullmatch(rf"process_(\d{{4}}){suffix}", p.stem) for p in PROC.glob("process_2*.parquet"))
    return sorted(int(h[1]) for h in hits if h)


def table_paths(years):
    """Where a block's table and its settings go. Seasons before 2023 get files of their own, so making them cannot
    change the first block's table or its Elo settings."""
    if min(years) >= MAIN_FROM:
        return FORECASTS, OUT / "meta.json"
    if max(years) >= MAIN_FROM:
        raise ValueError(f"one table holds seasons from {MAIN_FROM} or seasons before it, not both")
    tag = f"_{min(years)}_{max(years)}"
    return OUT / f"forecasts{tag}.csv", OUT / f"meta{tag}.json"


def table(years=None):
    """One row per scored match: both states' chances for team1, the Elo chance and the result. Decided
    full-length matches only, less those where a side has no earlier match to project a lineup from (listed in the meta
    file). Written to data/backtest/ipl/forecasts.csv, or forecasts_<first>_<last>.csv for seasons before 2023 (model and
    Cricsheet only: no prices)."""
    years = [y for y in seasons_done() if y >= MAIN_FROM] if years is None else sorted(years)
    d = pd.concat([pd.read_parquet(PROC / f"process_{y}.parquet") for y in years], ignore_index=True)
    d = d[d["result"] == "win"]
    w = d.pivot(index="match_id", columns="state", values="p_team1").rename(columns=lambda s: f"p_{s}")
    keep = ["match_id", "date", "year", "team1", "team2", "venue", "team1_won", "team1_bat_first", "overlap1", "overlap2"]
    pre = d[d["state"] == "pre_news"][keep].rename(columns={"overlap1": "xii_overlap1", "overlap2": "xii_overlap2"})
    out = pre.merge(w.reset_index(), on="match_id")
    m = ipl_matches()
    m = m[m["year"] >= ELO_START].reset_index(drop=True)
    due = m[m["year"].isin(years) & (m["result"] == "win") & (~m["reduced"])]
    left_out = due.loc[~due["match_id"].isin(out["match_id"]), "match_id"].astype(str).tolist()
    first = int(out["year"].min())
    cfg = tune_elo(m, first)
    m["p_elo"] = elo(m, cfg["K"], cfg["carry"])
    out = out.merge(m[["match_id", "p_elo"]], on="match_id").sort_values(["date", "match_id"]).reset_index(drop=True)
    out["date"] = pd.to_datetime(out["date"]).dt.strftime("%Y-%m-%d")
    for c in ("p_pre_news", "p_post_toss", "p_elo", "xii_overlap1", "xii_overlap2"):
        out[c] = out[c].round(4)
    OUT.mkdir(parents=True, exist_ok=True)
    path, meta = table_paths(years)
    out.to_csv(path, index=False)
    folds = [json.loads((PROC / f"wf_fold_{y}.json").read_text()) for y in sorted(out["year"].unique())
             if (PROC / f"wf_fold_{y}.json").exists()]
    meta.write_text(json.dumps(dict(elo=cfg, folds=folds, matches=int(len(out)), no_projected_lineup=left_out), indent=1))
    out.attrs["left_out"] = left_out
    return out, cfg


def repaired_table(years=tuple(range(2015, 2027))):
    """data/backtest/ipl/forecasts_repaired.csv: team1's chance in each state as first built (first_*), with the bowling plans and
    the Impact Player repaired (plan_*) and with the season corrections too (p_*), beside Elo and the result, for every match of
    the two first-build tables; and the first innings as forecast and as made."""
    old = pd.concat([pd.read_csv(p, dtype={"match_id": str}) for p in (OUT / "forecasts_2015_2022.csv", FORECASTS)], ignore_index=True)
    old = old[old["year"].isin(years)].rename(columns={"p_" + s: "first_" + s for s in STATES})
    for kind, pre in (("plan", "plan_"), ("form", "p_")):
        d = pd.concat([pd.read_parquet(PROC / f"process_{y}_{kind}.parquet") for y in years], ignore_index=True)
        d["match_id"] = d["match_id"].astype(str)
        w = d.pivot(index="match_id", columns="state", values="p_team1").rename(columns=lambda s: pre + s)
        t = d[d["state"] == "post_toss"].set_index("match_id")["t1_mean"].rename("t1_" + kind)
        old = old.merge(w.join(t).reset_index(), on="match_id", how="left")
        if kind == "form":
            old = old.merge(d[d["state"] == "post_toss"][["match_id", "t1_actual"]], on="match_id", how="left")
    if old[["plan_pre_news", "p_post_toss"]].isna().any(axis=None):
        raise RuntimeError("a match of the first build has no repaired forecast")
    keep = ["match_id", "date", "year", "team1", "team2", "venue", "team1_won", "p_elo"]
    out = old[keep + [a + s for a in ("first_", "plan_", "p_") for s in STATES] + ["t1_actual", "t1_plan", "t1_form"]]
    out.sort_values(["date", "match_id"]).round(4).to_csv(OUT / "forecasts_repaired.csv", index=False)
    return out


def shock_table(sizes, spreads):
    """forecasts_shock.csv: team1's chance with the held-out shocks (p_*) and with the fold's own (base_*), both simulated
    SIMS_LONG times, for every season of HELD_OUT; and meta_shock.json, the sizes and the spreads behind them."""
    rows = []
    for y in HELD_OUT:
        sides = []
        for suffix, s in shock_pair(y, sizes[str(y)]).items():
            if not forecast_is_current(y, suffix, s):
                raise RuntimeError(f"process_{y}{suffix}.parquet is missing or was made with other sizes: run `shock {y}`")
            d = pd.read_parquet(PROC / f"process_{y}{suffix}.parquet")
            w = d[d["result"] == "win"].pivot(index=["year", "match_id"], columns="state", values="p_team1")
            sides.append(w.rename(columns=lambda st: ("p_" if suffix == "_shock" else "base_") + st))
        if not sides[0].index.equals(sides[1].index) or any(x.isna().any(axis=None) for x in sides):
            raise RuntimeError(f"the two builds of {y} do not cover the same matches")
        rows.append(pd.concat(sides, axis=1))
    w = pd.concat(rows)[["p_pre_news", "p_post_toss", "base_pre_news", "base_post_toss"]].round(5).reset_index()
    OUT.mkdir(parents=True, exist_ok=True)
    w.to_csv(OUT / "forecasts_shock.csv", index=False)
    (OUT / "meta_shock.json").write_text(json.dumps(dict(sims=SIMS_LONG, sizes=sizes, spread=spreads), indent=1))
    return w


# %% run
def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd, years = argv[0], [int(a) for a in argv[1:]]
    if cmd == "fit":
        from models.ipl.fit import load
        f, cov_all = load()
        styles = pd.read_parquet(PROC / "styles.parquet")
        W = None
        for y in sorted(years):
            if model_path(y).exists():
                with open(model_path(y), "rb") as fh:
                    W = pickle.load(fh)["W"]
                print(f"fit {y}: cached", flush=True)
            else:
                W = fit_fold(y, f, cov_all, styles, warm=W)
            info = write_params(y, f, styles)
            print(info, "" if info["converged"] else "  *** STOPPED AT THE ITERATION LIMIT ***", flush=True)
    elif cmd == "forecast":                    # counts only: nothing here says how the forecasts did
        for y in years:
            d = forecast_season(y)
            print(y, d["match_id"].nunique(), "matches forecast,", int(d["sims"].iloc[0]), "simulations each", flush=True)
    elif cmd == "spread":
        for y in years:
            print(held_out_spread(y), flush=True)
    elif cmd == "shock":
        spreads = [json.loads((PROC / f"wf_spread_{y}.json").read_text()) for y in HELD_OUT]
        sizes = {str(y): held_out_shock(y, spreads) for y in HELD_OUT}
        for y in years:
            print(y, {k: round(v, 3) for k, v in sizes[str(y)].items() if k != "seasons"}, flush=True)
            for suffix, s in shock_pair(y, sizes[str(y)]).items():
                if not forecast_is_current(y, suffix, s):
                    forecast_season(y, n=SIMS_LONG, shock=s, suffix=suffix)
        if not years:
            print(len(shock_table(sizes, spreads)), "matches")
    elif cmd == "table":
        out, cfg = table(years or None)
        print(cfg)
        print(out.groupby("year").size().to_string())
        print("left out, no projected lineup:", out.attrs["left_out"])
    elif cmd == "repaired":
        for y in years:
            for kind in ("plan", "form"):
                forecast_season(y, n=4000, suffix="_" + kind, corrected=kind == "form", verbose=False)
                print(y, kind, "done", flush=True)
        if not years:
            print(len(repaired_table()), "matches")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
