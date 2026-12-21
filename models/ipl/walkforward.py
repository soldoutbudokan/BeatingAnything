"""IPL walk-forward: a pre-match win chance for every match of a season from a model fitted before the season.

For season Y the ball model is fitted on every T20 delivery dated before the season's first IPL match, with the
adopted settings (static/hyper.json). Player covariates, extras tables and the match shock are rebuilt from those
deliveries too, so the simulator parameters hold nothing from season Y. The lineups come from models/ipl/process.py
at its two information states (pre_news, post_toss). A results-only Elo is carried beside it as the benchmark.

    python -m models.ipl.walkforward fit 2023 2024 2025 2026      (heavy: one fit at a time, each warm-started
                                                                   from the season before)
    python -m models.ipl.walkforward forecast 2023 2024 2025 2026 (simulations; one process per season is fine)
    python -m models.ipl.walkforward table                        (data/backtest/ipl/forecasts.csv, with Elo)

What is and is not walk-forward is set out in reports/cricket-ipl-walkforward-declaration-2026-12-21.md. Scoring
against prices is models/ipl/market/walkforward_score.py.
"""
# %% imports
import json
import pickle
import sys
import time

import numpy as np
import pandas as pd

from models.ipl.config import PROC, ROOT

OUT = ROOT / "data" / "backtest" / "ipl"
FORECASTS = OUT / "forecasts.csv"
STATES = ("pre_news", "post_toss")
EXTRAS_SEASONS = 3          # extras tables: this many IPL seasons before the forecast season
SHOCK_SEASONS = 4           # match shock: residuals of this many IPL seasons before it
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
def fit_fold(year, f=None, cov_all=None, styles=None, warm=None, maxiter=800, tol=1e-9, verbose=True):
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
                shock_sd=shock["sd"], shock_innings_sd=shock["innings_sd"], shock_matches=shock["n_matches"],
                shock_runs_per_unit=shock["runs_per_ball_per_unit"], shock_direction_seasons=[min(runs), max(runs)],
                batters=len(M.bat_pos), bowlers=len(M.bowl_pos))
    (PROC / f"wf_fold_{year}.json").write_text(json.dumps(info, indent=1))
    return info


# %% forecasts
def forecast_season(year, n=None, verbose=True):
    """Both information states for every full-length IPL match of `year` with a result, from the fold's
    parameters. Same loop and seeds as models.ipl.process.run; the lineup fallbacks read the fold's covariates, and a
    side that used no Impact Player gets its twelfth man from the projection."""
    from models.ipl import process
    from models.ipl.sim import Params
    H = process.History()
    H.cov = pd.read_parquet(PROC / f"covariates_wf_{year}.parquet")
    P = Params.load(params_path(year))
    ms = H.m[(H.m["year"] == year) & (H.m["result"].isin(["win", "tie"])) & (~H.m["reduced"])]
    rows = []
    for k, r in enumerate(ms.itertuples()):
        for state in STATES:
            fc = process.forecast(P, H, r, state, n=n or process.N_SIMS, seed=10 * k + (state == "post_toss"), fill=True)
            if fc is None:
                continue
            rows.append(dict(match_id=r.match_id, date=r.date, year=year, team1=r.team1, team2=r.team2, venue=r.venue,
                             state=state, result=r.result, team1_won=0.5 if not r.winner else float(r.winner == r.team1),
                             team1_bat_first=float(H.bat_first.get(r.match_id) == r.team1),
                             t1_actual=float(H.t1.get(r.match_id, np.nan)), **fc))
        if verbose and k % 20 == 0:
            print(f"forecast {year}: {k + 1}/{len(ms)}", flush=True)
    out = pd.DataFrame(rows)
    out.to_parquet(PROC / f"process_{year}.parquet", index=False)
    return out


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
def table(years=None):
    """One row per scored match: both states' chances for team1, the Elo chance and the result. Decided
    full-length matches only. Written to data/backtest/ipl/forecasts.csv (model and Cricsheet only: no prices)."""
    files = sorted(PROC.glob("process_2*.parquet")) if years is None else [PROC / f"process_{y}.parquet" for y in years]
    d = pd.concat([pd.read_parquet(p) for p in files], ignore_index=True)
    d = d[d["result"] == "win"]
    w = d.pivot(index="match_id", columns="state", values="p_team1").rename(columns=lambda s: f"p_{s}")
    keep = ["match_id", "date", "year", "team1", "team2", "venue", "team1_won", "team1_bat_first", "overlap1", "overlap2"]
    pre = d[d["state"] == "pre_news"][keep].rename(columns={"overlap1": "xii_overlap1", "overlap2": "xii_overlap2"})
    out = pre.merge(w.reset_index(), on="match_id")
    m = ipl_matches()
    m = m[m["year"] >= ELO_START].reset_index(drop=True)
    first = int(out["year"].min())
    cfg = tune_elo(m, first)
    m["p_elo"] = elo(m, cfg["K"], cfg["carry"])
    out = out.merge(m[["match_id", "p_elo"]], on="match_id").sort_values(["date", "match_id"]).reset_index(drop=True)
    out["date"] = pd.to_datetime(out["date"]).dt.strftime("%Y-%m-%d")
    for c in ("p_pre_news", "p_post_toss", "p_elo", "xii_overlap1", "xii_overlap2"):
        out[c] = out[c].round(4)
    OUT.mkdir(parents=True, exist_ok=True)
    out.to_csv(FORECASTS, index=False)
    folds = [json.loads((PROC / f"wf_fold_{y}.json").read_text()) for y in sorted(out["year"].unique())
             if (PROC / f"wf_fold_{y}.json").exists()]
    (OUT / "meta.json").write_text(json.dumps(dict(elo=cfg, folds=folds, matches=int(len(out))), indent=1))
    return out, cfg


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
            print(write_params(y, f, styles), flush=True)
    elif cmd == "forecast":
        from models.ipl import process
        for y in years:
            d = forecast_season(y)
            print(y, process.summary(d[d["result"] == "win"]).round(4).to_string(index=False), sep="\n", flush=True)
    elif cmd == "table":
        out, cfg = table(years or None)
        print(cfg)
        print(out.groupby("year").size().to_string())
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
