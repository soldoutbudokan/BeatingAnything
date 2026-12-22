"""A results rating for Tests that reads the margin of a match and who is playing in his own conditions.

Elo knows who won and who was at home. This also knows by how much, from both sides' runs per wicket, and that an Asian side
outside Asia, or another side in Asia, gives away more than a visitor used to the conditions. Settings were fixed on the Tests
of 2008 to 2018 and declared in reports/cricket-fresh-eyes-declaration-2026-12-22.md (part B) before a later Test was scored.
ODIs showed neither effect. On the Tests of 2019 to 2026 it did no better than Elo (reports/cricket-fresh-eyes-2026-12-22.md), so nothing
published uses it.

    from models.intl.backtest import margin_rating as mr
    m = mr.matches()                      # one row per Test: A (the host, if one side is), B, runs and wickets
    gap = mr.history(m)                   # expected margin before each match, from the results known by then
    R = mr.ratings(m)                     # strengths once every result in m is known
    mr.chance(mr.edge("India", "England", "England") + R["India"] - R["England"])
"""
# %% imports
import numpy as np
import pandas as pd

from models.intl.config import FORMATS, REGION

PRIOR_WICKETS, PRIOR_AVERAGE = 12.0, 32.0    # each side's runs per wicket starts from this many wickets at this average
STEP = 0.05                                  # share of a surprise in the margin that goes into the two strengths
HOST, CONDITIONS = 0.05, 0.15                # expected margin for the host; for a side in its own conditions when the other is not
START = {"Bangladesh": -0.7, "Zimbabwe": -0.7, "Ireland": -0.7, "Afghanistan": -0.7}
SLOPE = 5.5                                  # log-odds of winning, given a winner, per unit of expected margin


# %% matches
def matches(proc=None):
    """Tests with a result or a draw, oldest first, with each side's runs and wickets."""
    from models.intl.backtest import elo
    proc = FORMATS["test"].proc if proc is None else proc
    m = elo.matches(proc / "matches.parquet")
    b = pd.read_parquet(proc / "balls.parquet", columns=["match_id", "bat_team", "runs_total", "cls"])
    b = pd.DataFrame({"match_id": b["match_id"].astype(str), "side": b["bat_team"].astype(str), "runs": b["runs_total"],
                      "wkts": b["cls"].astype(str).isin(["wicket", "runout"])})
    g = b.groupby(["match_id", "side"])[["runs", "wkts"]].sum()
    for s in "AB":
        x = g.reindex(pd.MultiIndex.from_arrays([m["match_id"], m[s]])).fillna(0.0)
        m["runs" + s], m["wkts" + s] = x["runs"].to_numpy(float), x["wkts"].to_numpy(float)
    return m


def margin(m):
    """Log ratio of A's runs per wicket to B's."""
    rpw = lambda s: (m["runs" + s] + PRIOR_WICKETS * PRIOR_AVERAGE) / (m["wkts" + s] + PRIOR_WICKETS)
    return np.log(rpw("A") / rpw("B")).to_numpy(float)


# %% edges and strengths
def kind(x):
    """Conditions a side or a ground belongs to: Asia or not."""
    return "asia" if REGION.get(x) == "asia" else "other"


def edge(a, b, country):
    """Expected margin for a over b from the ground alone."""
    own = lambda t: kind(t) == kind(country)
    return HOST * ((a == country) - (b == country)) + CONDITIONS * (own(a) - own(b))


def walk(m):
    """(expected margin for A before each match, strengths after every result). A result counts for a match only if its last day is
    before that match starts."""
    R, out, wait = {}, np.zeros(len(m)), []
    at = lambda t: R.setdefault(t, START.get(t, 0.0))
    A, B, day, last = m["A"].tolist(), m["B"].tolist(), m["date"].tolist(), m["last_date"].tolist()
    e, y = np.array([edge(a, b, c) for a, b, c in zip(A, B, m["country"])]), margin(m)

    def learn(j):
        step = STEP * (y[j] - (at(A[j]) - at(B[j]) + e[j]))
        R[A[j]] += step
        R[B[j]] -= step
    for i in range(len(m)):
        wait.sort()
        while wait and wait[0][0] < day[i]:
            learn(wait.pop(0)[1])
        out[i] = at(A[i]) - at(B[i]) + e[i]
        wait.append((last[i], i))
    for _, j in sorted(wait):
        learn(j)
    return out, R


def history(m):
    return walk(m)[0]


def ratings(m):
    return walk(m)[1]


def chance(gap):
    """P(A wins, given a winner)."""
    return 1.0 / (1.0 + np.exp(-SLOPE * np.asarray(gap, float)))
