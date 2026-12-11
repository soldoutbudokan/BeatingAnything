"""Bowlers without a rating: give them a real bowling subtype in the simulator.

The simulator gives a bowler the fold has no rating for the role prior plus the subtype term of 'pace_U' or
'spin_U', the fit's 'type unknown' levels. Those levels have almost no data and sit near zero, while every real
subtype carries a large negative term on every class against the dot ball (pace_R: -1.1 on the wicket class,
-0.5 to -1.8 on the scoring classes). On held-out balls bowled by unrated bowlers the simulator therefore gave
2.5 times the model's wicket chance and 1.6 times its runs (fold f2024): too few dot balls, innings too short.

Fix without look-ahead: a blended subtype per group ('pace_X', 'spin_X'), the subtype terms averaged with the
shares of legal balls each subtype bowled in the fold's training data (the four years before the cut-off), and
sim_params.sub_unrated pointing at them. Where the real subtype of a bowler is known before the match, passing
it as team.roles[id].sub is better still (the harness does not do that today).

    python -m models.intl.backtest sim baseline --name unc_fix --edit models.intl.uncertainty.unrated:edit_all
"""
# %% imports
import os

import numpy as np
import pandas as pd

from models.intl.backtest import folds

GROUPS = {"pace": ("pace_R", "pace_L"), "spin": ("OB", "LB", "SLA", "SLW")}


# %% blended subtypes
def shares(fold, years=4, base=None):
    """Share of legal balls by bowling subtype within pace and spin, training data of the fold only."""
    cut = folds.cut_of(fold)
    f = pd.read_parquet(folds.data_dir(fold, "test", base) / "frame.parquet", columns=["date", "bowl_subtype", "legal"])
    f = f[(f["date"] < cut) & (f["date"] >= cut - pd.DateOffset(years=years)) & f["legal"]]
    n = f["bowl_subtype"].astype(str).value_counts()
    return {g: {s: float(n.get(s, 0)) / max(sum(n.get(t, 0) for t in subs), 1) for s in subs} for g, subs in GROUPS.items()}


def add_blend(sp, sh):
    """Add 'pace_X' / 'spin_X' subtype rows (sub, sub_lhb, sub_phase) and point sub_unrated at them."""
    for g, w in sh.items():
        key = f"{g}_X"
        sp["sub"][key] = list(np.round(sum(wt * np.asarray(sp["sub"][s]) for s, wt in w.items()), 4))
        sp["sub_lhb"][key] = list(np.round(sum(wt * np.asarray(sp["sub_lhb"][s]) for s, wt in w.items()), 4))
        sp["sub_phase"][key] = np.round(sum(wt * np.asarray(sp["sub_phase"][s]) for s, wt in w.items()), 4).tolist()
    sp["sub_unrated"] = {g: f"{g}_X" for g in sh}
    return sp


def edit(sp, fold):
    """Only the unrated-bowler fix."""
    return add_blend(sp, shares(fold))


def edit_all(sp, fold):
    """The unrated-bowler fix plus held-out shock sizes (leave one fold out) for UNC_VARIANT (default baseline)."""
    from models.intl.uncertainty import sizing
    return sizing.make_edit(os.environ.get("UNC_VARIANT", "baseline"), "lofo")(edit(sp, fold), fold)


def edit_all_strict(sp, fold):
    from models.intl.uncertainty import sizing
    return sizing.make_edit(os.environ.get("UNC_VARIANT", "baseline"), "strict")(edit(sp, fold), fold)


# %% per player: the bowler's own subtype (harness --job-edit)
_STYLES = {}


def job_edit_sub(job, row, fold):
    """Give every unrated bowler in a job his own known bowling subtype (team.roles[id].sub), from the player
    styles table copied into the fold's data (a bowler's style is known before the match). Use with --job-edit;
    bowlers with no known subtype fall back to sub_unrated or the unknown type."""
    if fold not in _STYLES:
        s = pd.read_parquet(folds.data_dir(fold, "test") / "styles.parquet")
        _STYLES[fold] = s["bowl_subtype"].astype(str).to_dict()
    st = _STYLES[fold]
    for side in ("A", "B"):
        for pid, r in (job[side].get("roles") or {}).items():
            if "bowl" in r and st.get(pid) in GROUPS["pace"] + GROUPS["spin"]:
                r["sub"] = st[pid]
    return job
