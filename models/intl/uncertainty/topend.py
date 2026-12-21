"""The top end of the Test forecasts: favourites given 90% or more won about 80% on the sixteen walk-forward folds.

Declared in reports/cricket-test-top-end-declaration-2026-12-21.md, results in
reports/cricket-test-top-end-2026-12-21.md. Three candidate fixes, each with its one parameter chosen on earlier
folds only:

  cap     the two-way favourite's chance is capped at c
  shrink  two-way log-odds beyond a favourite's chance of 0.80 are multiplied by s (s = 0 is a cap at 0.80)
  shock   the simulator's match and batting-side shock variances are multiplied by k (needs a re-simulation)

    python -m models.intl.backtest sim adopted --name te_k2 --edit models.intl.uncertainty.topend:edit_k2
    python -m models.intl.backtest sim adopted --name te_k4 --edit models.intl.uncertainty.topend:edit_k4
    (with BACKTEST_FOLDS=ext UNC_VARIANT=adopted; the report script reads the results)

Nothing here is read by the published build.
"""
# %% imports
import os

import numpy as np

KNOT = 0.80
CAP_GRID = tuple(round(0.80 + 0.02 * i, 2) for i in range(10)) + (1.0,)   # 0.80 ... 0.98, then no cap
SHRINK_GRID = tuple(round(0.05 * i, 2) for i in range(21))                # 0 ... 1 (1: no change)
SHOCK_GRID = (1.0, 2.0, 4.0)                                              # variance multipliers
MIN_TRAIN = 40                                                            # decided Tests before a parameter is fitted
CLIP = 1e-4


# %% the two transforms of a two-way chance
def _logit(p):
    p = np.clip(np.asarray(p, float), CLIP, 1 - CLIP)
    return np.log(p / (1 - p))


def cap(p, c):
    """Two-way chance with the favourite's chance capped at c (c >= 1: unchanged)."""
    p = np.asarray(p, float)
    if c >= 1:
        return p.copy()
    return np.clip(p, 1 - c, c)


def shrink(p, s, knot=KNOT):
    """Two-way chance with the log-odds beyond the knot multiplied by s (s = 1: unchanged; s = 0: a cap at the knot)."""
    p = np.asarray(p, float)
    if s == 1:
        return p.copy()
    z, k = _logit(p), float(np.log(knot / (1 - knot)))
    a = np.abs(z)
    z2 = np.sign(z) * np.where(a > k, k + s * (a - k), a)
    return np.where(a > k, 1 / (1 + np.exp(-z2)), p)


def ll2_each(p, y):
    p = np.clip(np.asarray(p, float), CLIP, 1 - CLIP)
    y = np.asarray(y, float)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def fit(fn, grid, p, y, default):
    """The grid value with the lowest mean two-way log loss on (p, y); ties go to the value nearest `default` (the
    one that changes nothing). With fewer than MIN_TRAIN matches: default."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    if len(p) < MIN_TRAIN:
        return default
    loss = np.array([ll2_each(fn(p, g), y).mean() for g in grid])
    best = np.flatnonzero(loss <= loss.min() + 1e-12)
    return grid[max(best, key=lambda i: -abs(grid[i] - default))]


# %% walk-forward: a parameter for each fold from the folds that ended before its cut-off
def earlier(fold, fold_order, cuts, ends):
    """Folds whose scoring window ended on or before `fold`'s cut-off."""
    return [f for f in fold_order if ends[f] <= cuts[fold]]


def train_mask(f, fold, fold_order, cuts, ends, start=None, gap=None):
    """Tests a fold's parameter may be fitted on: those of earlier folds and, when `start` (each Test's first day)
    and `gap` are given, only those with start + gap <= the cut-off. A Test is placed in a fold by its first day
    and lasts up to five days, so one that starts in the last days of a window can finish after the next cut-off;
    the gap keeps its result out of that fold's fit."""
    tr = np.isin(fold, earlier(f, fold_order, cuts, ends))
    if start is not None:
        tr = tr & np.asarray(start + gap <= cuts[f], bool)
    return tr


def walk_forward(fn, grid, default, p, y, fold, fold_order, cuts, ends, start=None, gap=None):
    """(adjusted chances, {fold: parameter}). p, y, fold (and start): arrays over decided Tests."""
    p, y, fold = np.asarray(p, float), np.asarray(y, float), np.asarray(fold)
    out, par = p.copy(), {}
    for f in fold_order:
        tr = train_mask(f, fold, fold_order, cuts, ends, start, gap)
        par[f] = fit(fn, grid, p[tr], y[tr], default)
        k = fold == f
        out[k] = fn(p[k], par[f])
    return out, par


def walk_forward_pick(P, y, fold, fold_order, cuts, ends, default=1.0, start=None, gap=None):
    """For forecasts that come from separate simulations. P: {k: chances over decided Tests}. Each fold takes the k
    with the lowest loss on earlier folds. Returns (chances, {fold: k})."""
    y, fold = np.asarray(y, float), np.asarray(fold)
    ks = sorted(P)
    out, par = np.asarray(P[default], float).copy(), {}
    for f in fold_order:
        tr = train_mask(f, fold, fold_order, cuts, ends, start, gap)
        if tr.sum() < MIN_TRAIN:
            par[f] = default
        else:
            loss = np.array([ll2_each(P[k][tr], y[tr]).mean() for k in ks])
            best = [ks[i] for i in np.flatnonzero(loss <= loss.min() + 1e-12)]
            par[f] = min(best, key=lambda k: abs(k - default))
        out[fold == f] = np.asarray(P[par[f]], float)[fold == f]
    return out, par


# %% simulator edits: larger match and batting-side shocks
def scale_shock(sp, k):
    """Multiply the match and batting-side shock covariances of sim_params by k (their Cholesky factors by sqrt k).
    The innings shock is left alone. k = 1 changes nothing."""
    r = float(np.sqrt(k))
    for key in ("L_match", "L_side"):
        if key in sp["shock"]:
            sp["shock"][key] = [[round(v * r, 5) for v in row] for row in sp["shock"][key]]
    return sp


def make_edit(k, variant=None):
    """edit(sim_params, fold): the held-out shock sizes of the adopted build (leave one fold out, as `lofo16`),
    then the match and side shocks scaled by k."""
    from models.intl.uncertainty import sizing

    def edit(sp, fold):
        sp = sizing.make_edit(variant or os.environ.get("UNC_VARIANT", "adopted"), "lofo")(sp, fold)
        return scale_shock(sp, k)
    return edit


def edit_k1(sp, fold):
    return make_edit(1.0)(sp, fold)


def edit_k2(sp, fold):
    return make_edit(2.0)(sp, fold)


def edit_k4(sp, fold):
    return make_edit(4.0)(sp, fold)
