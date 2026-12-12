"""Results-based team ratings beside the harness's win/loss Elo: an Elo on run margins (log runs per wicket),
and a hybrid. Same no-look-ahead rule as models/intl/backtest/elo.py: a result counts once its last day is before
the later match starts. Constants are tuned on decided Tests from 2008 to mid-2022 (before every fold).

margin of A = log(runs_A / wkts_A) - log(runs_B / wkts_B) over the match (wickets at least 1, clipped to +-1.5).
The rating difference d = R_A + H - R_B is in log runs-per-wicket units; P(A wins | decided) = 1 / (1 + exp(-b d)).
Update: R_A += K (target - d), target = margin (margin Elo) or mix * margin + (1 - mix) * (win - 0.5) * 2 / b
(hybrid: the win/loss outcome turned into a margin on the same scale).
"""
# %% imports
import itertools
import json

import numpy as np
import pandas as pd

from models.intl.backtest import elo as E
from models.intl.backtest import folds, scoring

GRID = dict(K=(0.02, 0.03, 0.04, 0.06, 0.08, 0.12), H=(0.05, 0.10, 0.15, 0.20, 0.25, 0.30), mix=(1.0,))


# %% data
def margins(m, path=None):
    raw = pd.read_parquet(path or folds.LIVE / "test" / "matches.parquet", columns=["match_id", "innings"])
    raw["match_id"] = raw["match_id"].astype(str)
    inn = dict(zip(raw["match_id"], raw["innings"]))
    out = np.zeros(len(m))
    for i, (mid, a, b) in enumerate(zip(m["match_id"], m["A"], m["B"])):
        x = json.loads(inn[mid])
        ra, wa = sum(z["runs"] for z in x if z["team"] == a), sum(z["wkts"] for z in x if z["team"] == a)
        rb, wb = sum(z["runs"] for z in x if z["team"] == b), sum(z["wkts"] for z in x if z["team"] == b)
        out[i] = np.log(max(ra, 1) / max(wa, 1)) - np.log(max(rb, 1) / max(wb, 1))
    return np.clip(out, -1.5, 1.5)


# %% rating run
def run(m, marg, K=0.08, H=0.10, b=3.0, mix=1.0, freeze=None):
    """Pre-match rating difference d (A minus B, with home) per row; matches sorted by date."""
    R, d = {}, np.zeros(len(m))
    dates, last = m["date"].to_numpy(), m["last_date"].to_numpy()
    A, B, home, sA = m["A"].to_numpy(), m["B"].to_numpy(), m["home"].to_numpy(), m["sA"].to_numpy()
    freeze = None if freeze is None else np.datetime64(pd.Timestamp(freeze))
    pending = []

    def apply(i):
        h = H if home[i] == A[i] else 0.0
        x = R.get(A[i], 0.0) + h - R.get(B[i], 0.0)
        tgt = mix * marg[i] + (1 - mix) * (sA[i] - 0.5) * 2 / b
        R[A[i]] = R.get(A[i], 0.0) + K * (tgt - x)
        R[B[i]] = R.get(B[i], 0.0) - K * (tgt - x)

    for i in range(len(m)):
        now = dates[i] if freeze is None or dates[i] < freeze else freeze
        pending.sort()
        while pending and pending[0][0] < now:
            apply(pending.pop(0)[1])
        d[i] = R.get(A[i], 0.0) + (H if home[i] == A[i] else 0.0) - R.get(B[i], 0.0)
        pending.append((last[i], i))
    return d, R


def win_scale(m, d, lo, hi):
    """b fitted by logistic regression of decided results on d in [lo, hi)."""
    k = ((m["date"] >= lo) & (m["date"] < hi) & (m["result"] == "win")).to_numpy()
    return float(scoring.logistic(d[k, None], m.loc[k, "sA"].to_numpy())[0])


def tune(m, marg, grid=GRID, start=E.TUNE_START, end=E.TUNE_END):
    """Grid on K, H, mix; b refitted for each; scored by two-way log loss on [start, end) (before the folds)."""
    assert pd.Timestamp(end) <= min(folds.cut_of(f) for f in folds.FOLDS)
    best = None
    for K, H, mix in itertools.product(grid["K"], grid["H"], grid["mix"]):
        b = 3.0
        for _ in range(3):   # the hybrid target depends on b: iterate
            d, _ = run(m, marg, K, H, b, mix)
            b = win_scale(m, d, start, end)
        k = ((m["date"] >= start) & (m["date"] < end) & (m["result"] == "win")).to_numpy()
        ll = scoring.ll2(1 / (1 + np.exp(-b * d[k])), m.loc[k, "sA"])
        if best is None or ll < best["ll"]:
            best = dict(ll=ll, K=K, H=H, b=b, mix=mix)
    return best


def build(mix_grid=(1.0,), path=None):
    """Live pre-match P(A wins | decided) for every match, constants tuned before 2022-07; returns (frame, settings)."""
    m = E.matches(path)
    marg = margins(m, path)
    t = tune(m, marg, dict(GRID, mix=mix_grid))
    d, _ = run(m, marg, t["K"], t["H"], t["b"], t["mix"])
    m["d"], m["p"] = d, 1 / (1 + np.exp(-t["b"] * d))
    m["margin"] = marg
    return m, t
