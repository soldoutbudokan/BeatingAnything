"""Bowling subtypes for bowlers without a rating: the blended 'pace_X' / 'spin_X' levels.

sim.js gives an unrated bowler the fit's 'type unknown' level unless sim_params.sub_unrated names another. That
level has almost no data and sits near zero, where every real type is about -1 against the dot ball on each
other outcome, so such a bowler almost never bowled a dot ball. These helpers build a blended real type from the
shares of legal balls each type bowled. They need only numpy and pandas, so the published build
(models.intl.ratings), the backtest (models.intl.uncertainty.unrated) and the tests all use the same code.
"""
# %% imports
import numpy as np
import pandas as pd

SUB_GROUPS = {"pace": ("pace_R", "pace_L"), "spin": ("OB", "LB", "SLA", "SLW")}
SUB_YEARS = 4   # real subtypes are weighted by their share of legal balls in these years


# %% shares and blend
def sub_shares(f, years=SUB_YEARS):
    """Share of legal balls by real bowling subtype within pace and within spin, over the last `years` of the data."""
    end = f["date"].max()
    r = f[(f["date"] > end - pd.DateOffset(years=years)) & f["legal"]]
    n = r["bowl_subtype"].astype(str).value_counts()
    return {g: {s: float(n.get(s, 0)) / max(sum(n.get(t, 0) for t in subs), 1) for s in subs} for g, subs in SUB_GROUPS.items()}


def add_sub_unrated(sp, sh):
    """Blended subtypes 'pace_X' / 'spin_X' (each real subtype's exported rows weighted by its share) and
    sim_params.sub_unrated pointing at them."""
    for g, w in sh.items():
        key = f"{g}_X"
        sp["sub"][key] = list(np.round(sum(wt * np.asarray(sp["sub"][s]) for s, wt in w.items()), 4))
        sp["sub_lhb"][key] = list(np.round(sum(wt * np.asarray(sp["sub_lhb"][s]) for s, wt in w.items()), 4))
        sp["sub_phase"][key] = np.round(sum(wt * np.asarray(sp["sub_phase"][s]) for s, wt in w.items()), 4).tolist()
    sp["sub_unrated"] = {g: f"{g}_X" for g in sh}
    return sp
