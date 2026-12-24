"""Warm starts: carry a fitted solution over to a new design (another fold, other penalties or blocks)."""
# %% imports
import numpy as np

from models.intl.config import PAST


# %% warm start
def warm_start_from(model, D):
    """`warm_start` from a saved model onto design D; a model cut down for forecasting carries its whole fit as "start"."""
    m = model.get("start", model)
    return warm_start(m["W"], m["blocks"], D.blocks, D.p)


def warm_start(W_prev, blocks_prev, blocks_new, p_new):
    """Map a solution onto a new design by block name and label: a column whose (block, label) existed before
    takes its old coefficients, every other column starts at zero. Where men's years (config.PAST) are new, half of a man's
    old level goes to his own row and half to every year of his. Repeated labels inside a block (season blocks with several
    columns per season) are matched in order of appearance. Returns (W0, n_mapped)."""
    W_prev = np.asarray(W_prev)
    W0 = np.zeros((p_new, W_prev.shape[1]))
    n = 0
    for name, (o, labels, _) in blocks_new.items():
        if name in PAST and name not in blocks_prev:           # the men's own rows come earlier in the design
            own, ids, _ = blocks_new[PAST[name]]
            row = {str(p): own + i for i, p in enumerate(ids)}
            W0[own:own + len(ids)] *= 0.5
            for i, lab in enumerate(labels):
                W0[o + i] = W0[row[lab.rsplit("|", 1)[0]]]
        if name not in blocks_prev:
            continue
        po, plabels, _ = blocks_prev[name]
        where, seen = {}, {}
        for i, lab in enumerate(plabels):
            k = seen.get(lab, 0)
            seen[lab] = k + 1
            where[(lab, k)] = po + i
        seen = {}
        for i, lab in enumerate(labels):
            k = seen.get(lab, 0)
            seen[lab] = k + 1
            j = where.get((lab, k))
            if j is not None:
                W0[o + i] = W_prev[j]
                n += 1
    return W0, n
