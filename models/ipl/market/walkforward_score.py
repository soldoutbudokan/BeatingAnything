"""Score the IPL walk-forward (models/ipl/walkforward.py) against closing odds, captured prices and Elo.

    python -m models.ipl.market.walkforward_score ODDS_CSV [PRICES_CSV ...]

ODDS_CSV is the third-party OddsPortal closing-odds file read by models/ipl/market/closing_file.py. It stays
outside the repository: only summary numbers are written (reports/cricket-ipl-walkforward-2026-12-21.json).
PRICES_CSV adds a price table to the tracked one, such as data/processed/intl/betfair_archive/ipl.csv.gz. The tests
and pass rules are in reports/cricket-ipl-walkforward-declaration-2026-12-21.md.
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
RESULTS = ROOT / "reports" / "cricket-ipl-walkforward-2026-12-21.json"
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


def paired(a, b, n_boot=N_BOOT, seed=SEED):
    """Mean of a - b over matches with a 95% percentile interval from resampling matches."""
    d = np.asarray(a, float) - np.asarray(b, float)
    n = len(d)
    if n == 0:
        return dict(n=0, diff=None, lo=None, hi=None)
    m = boot_counts(n, n_boot, seed) @ d / n
    lo, hi = np.quantile(m, [0.025, 0.975])
    return dict(n=int(n), diff=float(d.mean()), lo=float(lo), hi=float(hi), excludes_zero=bool(lo > 0 or hi < 0))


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


# %% run
def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        raise SystemExit(__doc__)
    from models.ipl.walkforward import ipl_matches
    fc = pd.read_csv(FORECASTS)
    odds = pd.read_csv(argv[0])
    m = ipl_matches()
    m["date"] = m["date"].dt.strftime("%Y-%m-%d")
    m["winner"] = m["winner"].where(m["winner"] != "", None)
    prices = pd.concat([pd.read_csv(p) for p in (PRICES, *argv[1:])], ignore_index=True)
    out, _ = run(fc, odds, m[["match_id", "date", "team1", "team2", "winner"]], prices)
    meta = ROOT / "data" / "backtest" / "ipl" / "meta.json"
    if meta.exists():
        out["meta"] = json.loads(meta.read_text())
    RESULTS.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
