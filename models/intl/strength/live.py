"""Strength options for the published build: what models/intl/schedule.py would add to a fixture's opts.

The published fit is one model fitted on everything up to its reference date. Its residuals on the 24 months before
that date play the part a fold's in-sample window plays in the backtest; matches played since the fit (if the fit
is older than they are) are added at full weight, as held-out innings are. The same ridge GLS and settings as the
walk-forward (offsets.walk, build.SETTINGS) give theta, from which

    opts["teamAdj"] = {"A": team_adj(theta, A, B), "B": team_adj(theta, B, A)};  opts["homeScale"] = 1 + theta[2]

    rows = data.innings_table(per_ball)                     # per_ball: data.predict_window logic on the published model
    tbl = fit(rows, as_of)                                  # once per build
    opts.update(options(tbl, A, B, candidate="offsets"))   # per fixture
"""
# %% imports
import numpy as np
import pandas as pd

from models.intl.strength import build, offsets as O


def fit(rows, as_of, insample_before=None, settings=build.SETTINGS, home=True, team=True):
    """theta from innings rows (data.innings_table columns) of matches that ended before as_of. Rows dated before
    insample_before (the fit's reference date) are the fit's own (weight alpha)."""
    as_of = pd.Timestamp(as_of)
    rows = rows[rows["date"] < as_of - pd.Timedelta(days=5)].reset_index(drop=True)   # a Test can run five days
    teams = sorted(set(rows["bat"]) | set(rows["bowl"]))
    G, Om, r, h = O.arrays(rows)
    X = O.design(rows, teams, G, h, home, team)
    age = (as_of - rows["date"]).dt.days.to_numpy()
    own = rows["date"] < pd.Timestamp(insample_before) if insample_before is not None else np.ones(len(rows), bool)
    w = 0.5 ** (age / settings["half_life"]) * np.where(own, settings["alpha"], 1.0)
    th, _ = O.solve(X, np.linalg.inv(Om), r, w, O.prior_prec(len(teams), settings["prior"]))
    return {"theta": th, "teams": teams, "as_of": str(as_of.date())}


def options(tbl, A, B, home_scale=True, team_adj=True):
    """The opts keys for a fixture with A (home side when there is one) and B."""
    th, teams = tbl["theta"], tbl["teams"]
    out = {}
    if team_adj:
        a, b = O.team_adj(th, teams, A, B), O.team_adj(th, teams, B, A)
        out["teamAdj"] = {"A": [float(a[0]), float(a[1])], "B": [float(b[0]), float(b[1])]}
    if home_scale:
        out["homeScale"] = float(1 + th[2])
    return out
