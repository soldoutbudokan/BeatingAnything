"""Results-only Elo for Tests: the benchmark the ball-by-ball model has to beat.

K, home bonus and yearly regression are tuned on matches before TUNE_END only (before every fold's window).
A result counts for a later match only once it is known: its last day is before the later match starts
(strict=True). Two forecasts per match: live (every result known before the match) and frozen at the fold's
cut-off (the information the fold's model had).

    python -m models.intl.backtest elo
"""
# %% imports
import itertools

import numpy as np
import pandas as pd

from models.intl.backtest import folds

TUNE_START = "2008-01-01"
TUNE_END = "2019-01-01" if folds.EXT else "2022-07-01"   # before the first fold's window
START = {"Bangladesh": 1250.0, "Zimbabwe": 1250.0, "Ireland": 1250.0, "Afghanistan": 1250.0}
GRID = dict(K=(16, 20, 24, 28, 32, 40), H=(40, 60, 80, 100, 120), decay=(0.0, 0.05, 0.1))


# %% data
def matches(path=None):
    m = pd.read_parquet(path or folds.LIVE / "test" / "matches.parquet").sort_values(["date", "match_id"]).reset_index(drop=True)
    m = m[m["result"].isin(["win", "draw", "tie"])].copy()
    if "last_date" not in m:
        m["last_date"] = m["date"] + pd.Timedelta(days=4)
    m["match_id"] = m["match_id"].astype(str)
    m["home"] = np.where(m["team1"] == m["country"], m["team1"], np.where(m["team2"] == m["country"], m["team2"], None))
    m["A"] = np.where(m["team2"] == m["country"], m["team2"], m["team1"])
    m["B"] = np.where(m["team2"] == m["country"], m["team1"], m["team2"])
    m["sA"] = np.where(m["result"] != "win", 0.5, (m["winner"] == m["A"]).astype(float))
    return m.reset_index(drop=True)


# %% elo
def run(m, K=28.0, H=90.0, decay=0.0, strict=True, freeze=None, start=None):
    """Pre-match expected score of side A for every row of m (sorted by date). freeze: a date; matches on or after
    it are forecast from the ratings as they stood at that date. start: {side: first rating} in place of START, 1500
    for a side not in it. Returns (expected scores, final ratings)."""
    R, e = {}, np.zeros(len(m))
    first = START if start is None else start
    year = [None]
    dates, last = m["date"].to_numpy(), m["last_date"].to_numpy()
    pending = []   # (known from, row) of results not yet applied
    freeze = None if freeze is None else np.datetime64(pd.Timestamp(freeze))

    def rating(t):
        return R.setdefault(t, first.get(t, 1500.0))

    def apply(i):
        r = m.iloc[i]
        if decay and year[0] is not None and r["date"].year != year[0]:
            for t in R:
                R[t] = 1500 + (R[t] - 1500) * (1 - decay)
        year[0] = r["date"].year
        ra, rb = rating(r["A"]), rating(r["B"])
        h = H if r["home"] == r["A"] else 0.0
        x = 1.0 / (1.0 + 10 ** (-(ra + h - rb) / 400.0))
        R[r["A"]] = ra + K * (r["sA"] - x)
        R[r["B"]] = rb - K * (r["sA"] - x)

    A, B, home = m["A"].to_numpy(), m["B"].to_numpy(), m["home"].to_numpy()
    for i in range(len(m)):
        now = dates[i] if freeze is None or dates[i] < freeze else freeze
        if strict:
            pending.sort()
            while pending and pending[0][0] < now:
                apply(pending.pop(0)[1])
        else:
            while pending and (freeze is None or dates[pending[0][1]] < freeze):
                apply(pending.pop(0)[1])
        h = H if home[i] == A[i] else 0.0
        e[i] = 1.0 / (1.0 + 10 ** (-(rating(A[i]) + h - rating(B[i])) / 400.0))
        pending.append((last[i] if strict else dates[i], i))
    return e, R


def twoway_ll(m, e, lo, hi):
    """Log loss of the win probability on decided matches in [lo, hi)."""
    k = ((m["date"] >= lo) & (m["date"] < hi) & (m["result"] == "win")).to_numpy()
    p = np.clip(e[k], 1e-6, 1 - 1e-6)
    y = m.loc[k, "sA"].to_numpy()
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))), int(k.sum())


def tune(m, start=TUNE_START, end=TUNE_END, strict=True, grid=GRID):
    """Grid search on decided matches in [start, end). end must not be after the first fold's cut-off."""
    assert pd.Timestamp(end) <= min(folds.cut_of(f) for f in folds.FOLDS), "Elo tuning window reaches into a fold"
    best = None
    for K, H, dec in itertools.product(grid["K"], grid["H"], grid["decay"]):
        ll, _ = twoway_ll(m, run(m, K, H, dec, strict)[0], start, end)
        if best is None or ll < best[0]:
            best = (ll, K, H, dec)
    return dict(ll=best[0], K=best[1], H=best[2], decay=best[3])


# %% benchmark table
def build(strict=True, path=None, out=None, fold_list=None):
    """Tune, then write elo.parquet: per match the live forecast (elo_A) and the forecast frozen at the cut-off of
    the fold whose window holds the match (elo_cut_A)."""
    m = matches(path)
    t = tune(m, strict=strict)
    e, _ = run(m, t["K"], t["H"], t["decay"], strict)
    m["elo_A"] = e
    m["elo_cut_A"] = np.nan
    for f in fold_list or folds.FOLDS:
        lo, hi = folds.window(f)
        k = ((m["date"] >= lo) & (m["date"] < hi)).to_numpy()
        m.loc[k, "elo_cut_A"] = run(m, t["K"], t["H"], t["decay"], strict, freeze=lo)[0][k]
    cols = ["match_id", "date", "last_date", "A", "B", "home", "sA", "result", "elo_A", "elo_cut_A"]
    m = m[cols].assign(K=t["K"], H=t["H"], decay=t["decay"], strict=strict)
    p = out or folds.BASE / f"elo{folds.TAG}.parquet"
    p.parent.mkdir(parents=True, exist_ok=True)
    m.to_parquet(p, index=False)
    print(f"Elo tuned on {TUNE_START} to {TUNE_END} (strict={strict}): K={t['K']} H={t['H']} decay={t['decay']} "
          f"two-way log loss {t['ll']:.4f}", flush=True)
    return m


def load(path=None, fold_list=None):
    """The saved benchmark, or a new one. fold_list: whose cut-offs a new one is frozen at (the folds in use unless given)."""
    p = path or folds.BASE / f"elo{folds.TAG}.parquet"
    if not p.exists():
        return build(out=p, fold_list=fold_list)
    return pd.read_parquet(p)
