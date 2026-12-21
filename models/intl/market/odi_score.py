"""Score forecasters against the ODI price table. One forecaster so far: results-only Elo, the benchmark an ODI
walk-forward will have to beat (declared in reports/cricket-odi-elo-declaration-2026-12-20.md).

Elo is the Test benchmark's code on Cricsheet's ODIs, tuned on results before TUNE_END, which is before the first
priced ODI. The market is the median over sources of the margin-free price of Cricsheet's first side, where a tie
or no result pays half. Only decided matches are scored.

python -m models.intl.market.odi_score     (prints the table; writes data/markets/odi/elo_vs_market.csv)
"""
# %% imports
import itertools

import numpy as np
import pandas as pd

from models.intl.backtest import elo
from models.intl.config import ROOT
from models.intl.market.score import boot_mean

MATCHES = ROOT / "data" / "processed" / "intl" / "odi" / "matches.parquet"
PRICES = ROOT / "data" / "markets" / "odi" / "prices.csv.gz"
OUT = ROOT / "data" / "markets" / "odi" / "elo_vs_market.csv"
TUNE_START, TUNE_END = "2008-01-01", "2025-07-01"
GRID = dict(K=(8, 12, 16, 20, 24, 28, 32), H=(20, 40, 60, 80, 100), decay=(0.0, 0.05, 0.1))
STATES = ("pre_news", "h24", "post_toss")      # the first is the headline


# %% Elo
def tune(m, grid=GRID, start=TUNE_START, end=TUNE_END):
    """The grid point with the lowest log loss on decided ODIs in [start, end)."""
    best = None
    for K, H, dec in itertools.product(grid["K"], grid["H"], grid["decay"]):
        ll, n = elo.twoway_ll(m, elo.run(m, K, H, dec)[0], start, end)
        if best is None or ll < best["ll"]:
            best = dict(ll=ll, n=n, K=K, H=H, decay=dec)
    return best


def elo_table(path=None, params=None):
    """Every ODI with a result: Elo's pre-match expected score of Cricsheet's first side (`elo_team1`)."""
    m = elo.matches(path or MATCHES)
    t = params or tune(m)
    e = elo.run(m, t["K"], t["H"], t["decay"])[0]
    m["elo_team1"] = np.where(m["A"] == m["team1"], e, 1 - e)
    return m[["match_id", "date", "team1", "team2", "winner", "result", "elo_team1"]], t


# %% market
def consensus(prices):
    """One row per match: m_<state> the median price of the first side over sources, n_<state> how many."""
    g = prices.groupby(["match_id", "state"]).p_team1_half
    out = g.median().unstack("state").add_prefix("m_").join(g.size().unstack("state").add_prefix("n_"))
    return out.reset_index()


# %% score
def ll(p, y):
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def blend(p, q):
    """The even mix of two probabilities in log-odds."""
    z = (np.log(p / (1 - p)) + np.log(q / (1 - q))) / 2
    return 1 / (1 + np.exp(-z))


def score(d, n_boot=10000):
    """Per state: matches, log loss of Elo, market and coin, and the paired differences with intervals."""
    rows = []
    d = d[d["result"] == "win"]
    y_all = (d["winner"] == d["team1"]).astype(float)
    for st in STATES:
        if f"m_{st}" not in d:
            continue
        k = d[f"m_{st}"].notna() & d["elo_team1"].notna()
        j, y = d[k], y_all[k].to_numpy()
        if not len(j):
            continue
        e, m = ll(j["elo_team1"], y), ll(j[f"m_{st}"], y)
        b = ll(blend(j["elo_team1"].to_numpy(), j[f"m_{st}"].clip(1e-6, 1 - 1e-6).to_numpy()), y)
        fav = np.maximum(j[f"m_{st}"], 1 - j[f"m_{st}"])
        won = np.where(j[f"m_{st}"] >= 0.5, y, 1 - y)
        rows.append(dict(state=st, matches=len(j), elo=e.mean(), market=m.mean(), coin=np.log(2),
                         **dict(zip(("elo_minus_market", "lo", "hi"), boot_mean(e - m, n_boot))),
                         **dict(zip(("blend_minus_market", "blo", "bhi"), boot_mean(b - m, n_boot))),
                         **dict(zip(("market_minus_coin", "clo", "chi"), boot_mean(m - np.log(2), n_boot))),
                         favourite_priced=fav.mean(), favourite_won=won.mean()))
    return pd.DataFrame(rows)


def table():
    """Elo and the market side by side for every priced ODI."""
    e, t = elo_table()
    p = pd.read_csv(PRICES, dtype={"match_id": str})
    d = consensus(p).merge(e, on="match_id", how="left")
    return d.sort_values(["date", "match_id"]).reset_index(drop=True), t


def main():
    d, t = table()
    print(f"Elo tuned on {t['n']} decided ODIs, {TUNE_START} to {TUNE_END}: K={t['K']} H={t['H']} decay={t['decay']} "
          f"log loss {t['ll']:.4f}")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT, index=False)
    s = score(d)
    print(s.round(4).to_string(index=False))
    return d, s, t


# %% entry point
if __name__ == "__main__":
    main()
