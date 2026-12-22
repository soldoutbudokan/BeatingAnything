"""Score the IPL walk-forward (models/ipl/walkforward.py) against closing odds, captured prices and Elo.

    python -m models.ipl.market.walkforward_score ODDS_CSV [PRICES_CSV ...]
    python -m models.ipl.market.walkforward_score ODDS_CSV --repaired   (the repaired process on 2015 to 2022, closed until then)

ODDS_CSV is the third-party OddsPortal closing-odds file read by models/ipl/market/closing_file.py. It stays
outside the repository: only summary numbers are written (reports/cricket-ipl-walkforward-2026-12-21.json).
PRICES_CSV adds a price table to the tracked one, such as data/processed/intl/betfair_archive/ipl.csv.gz. The tests
and pass rules are in reports/cricket-ipl-walkforward-declaration-2026-12-21.md and, for the earlier seasons and the
repaired process, reports/cricket-ipl-walkforward-2015-2022-declaration-2026-12-21.md (second amendment).
"""
# %% imports
import json
import sys

import numpy as np
import pandas as pd

from models.ipl.config import ROOT
from models.ipl.market import closing_file as cf

FORECASTS = ROOT / "data" / "backtest" / "ipl" / "forecasts.csv"
PRICES = ROOT / "data" / "markets" / "ipl" / "prices.csv.gz"
REPAIRED = FORECASTS.with_name("forecasts_repaired.csv")
RESULTS = ROOT / "reports" / "cricket-ipl-walkforward-2026-12-21.json"
RESULTS_REPAIRED = ROOT / "reports" / "cricket-ipl-walkforward-2015-2022-2026-12-22.json"
FIRST_RUN_FROM = 2023      # the first run's seasons: seen, and where the faults were found
OLD_SHRINK, SHRINK = 0.203, 0.5   # declared: the slope of the first build and of the repaired process on the first run
N_BOOT, SEED = 10000, 0
STATES = ("pre_news", "post_toss")
COIN = float(np.log(2))
BINS = (0.5, 0.55, 0.6, 0.65, 0.7, 1.0)   # reliability table: the favourite's chance


# %% scoring pieces
def log_loss(p, y):
    p = np.clip(np.asarray(p, float), 1e-3, 1 - 1e-3)
    y = np.asarray(y, float)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def boot_counts(n, n_boot=N_BOOT, seed=SEED):
    """How often each of n matches is drawn in each bootstrap resample (n_boot x n)."""
    rng = np.random.default_rng(seed)
    return rng.multinomial(n, np.full(n, 1.0 / n), size=n_boot)


def paired(a, b, n_boot=N_BOOT, seed=SEED, also=None):
    """Mean of a - b over matches with a 95% percentile interval from resampling matches. also: a second level, such as
    97.5, added as lo_975 and hi_975."""
    d = np.asarray(a, float) - np.asarray(b, float)
    n = len(d)
    if n == 0:
        return dict(n=0, diff=None, lo=None, hi=None)
    m = boot_counts(n, n_boot, seed) @ d / n
    lo, hi = np.quantile(m, [0.025, 0.975])
    out = dict(n=int(n), diff=float(d.mean()), lo=float(lo), hi=float(hi), excludes_zero=bool(lo > 0 or hi < 0))
    if also is not None:
        tag, half = str(also).replace(".", ""), (1 - also / 100) / 2
        out[f"lo_{tag}"], out[f"hi_{tag}"] = (float(v) for v in np.quantile(m, [half, 1 - half]))
    return out


def slope_fit(s, w=None, iters=50):
    """Calibration slope b: the result regressed on the forecast's log odds, each match entered in both
    orientations, so the intercept is zero by symmetry and b maximises sum w * log sigmoid(b * s), where s is the
    log odds the forecast gave the winner. w: one row of weights, or a matrix (one row per resample)."""
    s = np.asarray(s, float)
    w = np.ones((1, len(s))) if w is None else np.atleast_2d(np.asarray(w, float))
    b = np.ones(w.shape[0])
    for _ in range(iters):
        q = 1.0 / (1.0 + np.exp(-np.outer(b, s)))          # chance given to the winner at slope b
        g = (w * (1 - q) * s).sum(1)
        h = (w * q * (1 - q) * s * s).sum(1)
        b = np.clip(b + g / np.maximum(h, 1e-12), -20, 20)
    return b


def calibration(p, y, n_boot=N_BOOT, seed=SEED):
    """Slope with a 95% interval (bootstrap by match). 1 is calibrated; below 1 the forecasts are too far from
    a half."""
    p = np.clip(np.asarray(p, float), 1e-3, 1 - 1e-3)
    y = np.asarray(y, float)
    s = np.where(y == 1, 1, -1) * np.log(p / (1 - p))
    b = slope_fit(s, boot_counts(len(s), n_boot, seed))
    lo, hi = np.quantile(b, [0.025, 0.975])
    return dict(n=int(len(s)), slope=float(slope_fit(s)[0]), lo=float(lo), hi=float(hi),
                includes_one=bool(lo <= 1 <= hi))


def reliability(p, y, bins=BINS):
    """The favourite's chance against how often it won, by band. A forecast of exactly a half counts team1 as
    the favourite."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    fav = np.maximum(p, 1 - p)
    won = np.where(p >= 0.5, y, 1 - y)
    rows = []
    for a, b in zip(bins[:-1], bins[1:]):
        k = (fav >= a) & ((fav < b) | (b >= 1))
        if k.any():
            rows.append(dict(band=f"{a:.2f}-{b:.2f}", n=int(k.sum()), quoted=float(fav[k].mean()), won=float(won[k].mean())))
    rows.append(dict(band="all", n=int(len(p)), quoted=float(fav.mean()), won=float(won.mean())))
    return rows


# %% prices beside the forecasts
def with_closing(fc, odds, matches):
    """Forecast rows with p_close, the closing chance of the forecast's team1 (NaN where the file has no usable
    row). matches: Cricsheet IPL matches (match_id, date, team1, team2, winner), which the file is keyed to."""
    k, _ = cf.key(odds, matches)
    k = cf.usable(k)
    k["match_id"] = k["match_id"].astype(str)
    out = fc.copy()
    out["match_id"] = out["match_id"].astype(str)
    out = out.merge(k[["match_id", "t1", "p1", "margin"]], on="match_id", how="left")
    same = out["t1"] == out["team1"].map(cf.canon)
    out["p_close"] = np.where(out["t1"].isna(), np.nan, np.where(same, out["p1"], 1 - out["p1"]))
    return out.drop(columns=["t1", "p1"]).rename(columns={"margin": "close_margin"})


def with_captured(fc, prices):
    """Forecast rows with one column per captured source and state (`<source>_<state>`): team1's price at that
    state. A market matches on the two sides and the start date in India."""
    p = prices.copy()
    p["d"] = (pd.to_datetime(p["start"], utc=True).dt.tz_convert("Asia/Kolkata").dt.tz_localize(None).dt.normalize()
              .dt.strftime("%Y-%m-%d"))
    p["team"], p["opponent"] = p["team"].map(cf.canon), p["opponent"].map(cf.canon)
    p["col"] = p["source"] + "_" + p["state"]
    w = p.pivot_table(index=["d", "team", "opponent"], columns="col", values="price", aggfunc="first").reset_index()
    out = fc.copy()
    out["_t1"], out["_t2"] = out["team1"].map(cf.canon), out["team2"].map(cf.canon)
    out = out.merge(w, left_on=["date", "_t1", "_t2"], right_on=["d", "team", "opponent"], how="left")
    return out.drop(columns=["_t1", "_t2", "d", "team", "opponent"])


# %% the declared tests
def by_season(d, a, b):
    """paired(a - b) for all rows where both exist, and for each season."""
    x = d.dropna(subset=[a, b])
    rows = {"all": paired(x[a], x[b])}
    for y, g in x.groupby("year"):
        rows[str(int(y))] = paired(g[a], g[b])
    return rows


def run(fc, odds, matches, prices):
    d = with_captured(with_closing(fc, odds, matches), prices)
    y = d["team1_won"].to_numpy()
    d["ll_pre"], d["ll_post"] = log_loss(d["p_pre_news"], y), log_loss(d["p_post_toss"], y)
    d["ll_elo"], d["ll_coin"] = log_loss(d["p_elo"], y), COIN
    d["ll_close"] = np.where(d["p_close"].notna(), log_loss(d["p_close"].fillna(0.5), y), np.nan)
    out = {"matches": int(len(d)), "with_closing": int(d["p_close"].notna().sum()),
           "by_year": {str(int(k)): dict(matches=int(len(g)), with_closing=int(g["p_close"].notna().sum()))
                       for k, g in d.groupby("year")}}
    lev = {}
    for name, col in (("model_pre_news", "ll_pre"), ("model_post_toss", "ll_post"), ("elo", "ll_elo"), ("closing", "ll_close")):
        x = d.dropna(subset=[col])
        lev[name] = {"all": dict(n=int(len(x)), log_loss=float(x[col].mean())),
                     **{str(int(k)): dict(n=int(len(g)), log_loss=float(g[col].mean())) for k, g in x.groupby("year")}}
    c = d.dropna(subset=["ll_close"])
    lev["on_closing_matches"] = {k: float(c[v].mean()) for k, v in
                                 (("model_pre_news", "ll_pre"), ("model_post_toss", "ll_post"), ("elo", "ll_elo"), ("closing", "ll_close"))}
    out["log_loss"] = lev
    out["T1_post_toss_minus_closing"] = by_season(d, "ll_post", "ll_close")
    out["T2_pre_news_minus_closing"] = by_season(d, "ll_pre", "ll_close")
    out["T3_pre_news_minus_elo"] = by_season(d, "ll_pre", "ll_elo")
    out["T4"] = {"post_toss_minus_elo": by_season(d, "ll_post", "ll_elo"),
                 "closing_minus_elo": by_season(d, "ll_close", "ll_elo"),
                 "pre_news_minus_coin": by_season(d, "ll_pre", "ll_coin"),
                 "post_toss_minus_coin": by_season(d, "ll_post", "ll_coin"),
                 "elo_minus_coin": by_season(d, "ll_elo", "ll_coin"),
                 "closing_minus_coin": by_season(d, "ll_close", "ll_coin"),
                 "post_toss_minus_pre_news": by_season(d, "ll_post", "ll_pre")}
    t5 = {}
    for col in sorted(c_ for c_ in d.columns if c_.endswith(STATES) and not c_.startswith("p_")):
        src, state = col.split("_", 1)
        x = d.dropna(subset=[col])
        mine = "ll_pre" if state == "pre_news" else "ll_post"
        ls = log_loss(x[col], x["team1_won"])
        for yr, g in x.groupby("year"):
            k = (x["year"] == yr).to_numpy()
            t5[f"{int(yr)}|{src}|{state}"] = dict(model=float(g[mine].mean()), source=float(ls[k].mean()),
                                                  source_minus_coin=paired(ls[k], np.full(k.sum(), COIN)),
                                                  model_minus_source=paired(g[mine], ls[k]),
                                                  mean_abs_gap=float((g["p_" + state] - g[col]).abs().mean()),
                                                  corr=float(np.corrcoef(g["p_" + state], g[col])[0, 1]) if len(g) > 2 else None)
    out["T5_captured"] = t5
    if "betfair_post_toss" in d:
        x = d.dropna(subset=["betfair_post_toss", "p_close"])
        out["closing_file_against_betfair_post_toss"] = dict(
            n=int(len(x)), mean_abs_gap=float((x["p_close"] - x["betfair_post_toss"]).abs().mean()) if len(x) else None)
    cal = {}
    for name, col in (("model_pre_news", "p_pre_news"), ("model_post_toss", "p_post_toss"), ("elo", "p_elo"), ("closing", "p_close")):
        x = d.dropna(subset=[col])
        cal[name] = dict(slope=calibration(x[col], x["team1_won"]), reliability=reliability(x[col], x["team1_won"]),
                         by_year={str(int(k)): calibration(g[col], g["team1_won"]) for k, g in x.groupby("year")})
    out["T6_calibration"] = cal
    out["corr"] = {"pre_news_closing": float(c[["p_pre_news", "p_close"]].corr().iloc[0, 1]),
                   "post_toss_closing": float(c[["p_post_toss", "p_close"]].corr().iloc[0, 1]),
                   "elo_closing": float(c[["p_elo", "p_close"]].corr().iloc[0, 1]),
                   "pre_news_elo": float(d[["p_pre_news", "p_elo"]].corr().iloc[0, 1])}
    out["lineups"] = {str(int(k)): float(g[["xii_overlap1", "xii_overlap2"]].to_numpy().mean()) for k, g in d.groupby("year")}
    return out, d


# %% the repaired process on the seasons kept closed
def shrink(p, c):
    """The chance with its log odds multiplied by c: 1 leaves it, 0 makes it a half."""
    p = np.clip(np.asarray(p, float), 1e-3, 1 - 1e-3)
    return 1.0 / (1.0 + np.exp(-c * np.log(p / (1 - p))))


def share_kept(d, cols, keep=None):
    """How much of a correction to the ratings the deliveries bear out: the slope of runs beyond the forecast on the sum of
    `cols`, both measured from their mean in the season, innings and phase, with a standard error by match. d: form.applied."""
    d = d if keep is None else d[keep]
    cell = [d["year"], d["innings"], d["phase"]]
    x, r = d[cols].sum(axis=1), (d["runs_total"] - d["x"]).astype(float)
    x, r = x - x.groupby(cell).transform("mean"), r - r.groupby(cell).transform("mean")
    h = float((x * x).sum())
    if h == 0:
        return None
    b = float((x * r).sum() / h)
    se = float(np.sqrt(((x * (r - b * x)).groupby([d["year"], d["match_id"]]).sum() ** 2).sum()) / h)
    return dict(deliveries=int(len(d)), slope=b, se=se, lo=b - 1.96 * se, hi=b + 1.96 * se, spread_per_120=float(120 * x.std()))


def repaired(d, balls, odds, matches):
    """The declared tests of the second amendment. d: forecasts_repaired.csv; balls: form.applied of every season."""
    d = with_closing(d, odds, matches)
    y, is_new = d["team1_won"].to_numpy(float), (d["year"] < FIRST_RUN_FROM).to_numpy()
    for st in STATES:
        d["half_" + st], d["shrunk_first_" + st] = shrink(d["p_" + st], SHRINK), shrink(d["first_" + st], OLD_SHRINK)
    names = [k for k in d.columns if k.startswith(("p_", "first_", "plan_", "half_", "shrunk_"))]
    ll = {k: np.where(d[k].notna(), log_loss(d[k].fillna(0.5), y), np.nan) for k in names} | {"coin": np.full(len(d), COIN)}
    has = d["p_close"].notna().to_numpy()
    parts = {"new": is_new, "first_run": ~is_new, "all": np.ones(len(d), bool),
             **{str(int(v)): (d["year"] == v).to_numpy() for v in sorted(d["year"].unique())}}

    def diff(a, b, priced=False, also=None):
        return {n: paired(ll[a][k & (has | (not priced))], ll[b][k & (has | (not priced))], also=also) for n, k in parts.items()}
    kept = {"all three": ["groups_bat", "groups_bowl", "own"], "groups, batters": ["groups_bat"], "groups, bowlers": ["groups_bowl"],
            "batters' own form": ["own"]}
    new_balls = (balls["year"] < FIRST_RUN_FROM).to_numpy()
    first = d["t1_actual"]
    totals = {n: {k: dict(miss=float((first - d[c])[w].mean()), rms=float(np.sqrt(((first - d[c])[w] ** 2).mean()))) for k, c in (("plans only", "t1_plan"), ("corrected", "t1_form"))}
              for n, w in parts.items()}
    out = {"matches": {n: dict(matches=int(k.sum()), with_closing=int((k & has).sum())) for n, k in parts.items()},
           "log_loss": {n: {a: float(np.nanmean(v[k])) for a, v in ll.items() if a != "coin" and np.isfinite(v[k]).any()} for n, k in parts.items()},
           "log_loss_priced": {n: {a: float(v[k & has].mean()) for a, v in ll.items() if a != "coin"} for n, k in parts.items() if (k & has).any()},
           "N1_share_kept": {n: {a: share_kept(balls, c, k) for a, c in kept.items()} for n, k in
                             (("new", new_balls), ("first_run", ~new_balls), *((str(v), (balls["year"] == v).to_numpy()) for v in sorted(balls["year"].unique())))},
           "N2_corrected_minus_plans": {st: diff("p_" + st, "plan_" + st) for st in STATES},
           "N3_corrected_minus_closing": {st: diff("p_" + st, "p_close", True) for st in STATES},
           "N5_half_minus_corrected": {st: diff("half_" + st, "p_" + st, also=97.5) for st in STATES},
           "N6": {**{f"{a}_{st}_minus_{b}": diff(f"{a}_{st}", f"{b}_{st}" if b in ("first", "plan") else "p_elo" if b == "elo" else "coin")
                     for st in STATES for a, b in (("p", "first"), ("plan", "first"), ("p", "elo"), ("p", "coin"), ("half", "coin"), ("half", "elo"))},
                  "elo_minus_coin": diff("p_elo", "coin"), "closing_minus_coin": diff("p_close", "coin", True),
                  "closing_minus_elo": diff("p_close", "p_elo", True), "half_post_toss_minus_closing": diff("half_post_toss", "p_close", True),
                  "post_toss_minus_pre_news": diff("p_post_toss", "p_pre_news")},
           "first_build": {"X1_post_toss_minus_closing": diff("first_post_toss", "p_close", True),
                           "X3_shrink_minus_model": {st: diff("shrunk_first_" + st, "first_" + st, also=97.5) for st in STATES}},
           "first_innings": totals}
    slopes = {}
    for name in [a + st for a in ("p_", "plan_", "first_") for st in STATES] + ["p_elo", "p_close"]:
        ok = d[name].notna().to_numpy()
        slopes[name] = {n: calibration(d.loc[k & ok, name], y[k & ok]) for n, k in parts.items() if (k & ok).any()}
    out["N4_slope"] = slopes
    out["reliability"] = {a: {n: reliability(d.loc[parts[n], a], y[parts[n]]) for n in ("new", "all")} for a in ("p_pre_news", "p_post_toss")}
    return out, d


# %% run
def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    second = "--repaired" in argv
    argv = [a for a in argv if a != "--repaired"]
    if not argv:
        raise SystemExit(__doc__)
    from models.ipl.walkforward import ipl_matches
    fc = pd.read_csv(FORECASTS)
    odds = pd.read_csv(argv[0])
    m = ipl_matches()
    m["date"] = m["date"].dt.strftime("%Y-%m-%d")
    m["winner"] = m["winner"].where(m["winner"] != "", None)
    if second:
        from models.ipl import form
        d = pd.read_csv(REPAIRED)
        balls = pd.concat([form.applied(int(v)) for v in sorted(d["year"].unique())], ignore_index=True)
        out, _ = repaired(d, balls, odds, m[["match_id", "date", "team1", "team2", "winner"]])
        RESULTS_REPAIRED.write_text(json.dumps(out, indent=1) + "\n")
        print(json.dumps(out, indent=1))
        return
    prices = pd.concat([pd.read_csv(p) for p in (PRICES, *argv[1:])], ignore_index=True)
    out, _ = run(fc, odds, m[["match_id", "date", "team1", "team2", "winner"]], prices)
    meta = ROOT / "data" / "backtest" / "ipl" / "meta.json"
    if meta.exists():
        out["meta"] = json.loads(meta.read_text())
    RESULTS.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
