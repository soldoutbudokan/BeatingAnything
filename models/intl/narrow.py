"""How far apart men and grounds lie once a fit is used on cricket it has not seen.

A fit with sized priors spreads men as the deliveries it was given have them. On the deliveries that come next they lie closer together: most of all in
the IPL, whose men are the best of their leagues and are priced from what they did in all of them. How much closer was read off held-out deliveries of 2015
to 2018, a fit a year, all asked by how much to multiply what it says of a batter, a bowler and a ground beyond the average one of his kind (95% intervals):

    IPL     batters 0.85 +- 0.08    bowlers 0.77 +- 0.10    grounds 0.81 +- 0.18
    Tests   batters 0.85 +- 0.06    bowlers 0.94 +- 0.06    grounds 0.87 +- 0.20         (two full members)
    ODIs    batters 0.97 +- 0.06    bowlers 0.91 +- 0.10    grounds 0.97 +- 0.22         (two full members, 2015 to 2017)

ODIs are not drawn in. Asked again on all of 2015 to 2018 the deliveries wanted a little of it (0.95, 0.90, 0.90), but prices made that way were no better:
winners +0.0010 [-0.0020, +0.0038] on 407 matches, the first innings' range +0.09 runs [-0.03, +0.20] (reports/cricket-sized-2026-12-29.md, the seventh round).

A design names the sizes it uses under "narrow". They are put into the saved fit itself, so ratings, simulator and held-out checks all read the same one.
"""
# %% imports
import numpy as np

MEN = {"bat": ("batter", "role_bat_row"), "bowl": ("bowler", "bowl_spin")}       # a man's kind: a batter's place in the order, a bowler's pace or spin
OWN = {"bat": ("bat_pp", "bat_death", "bat_spin", "bat_early", "bat_away", "bat_type"), "bowl": ("bowl_pp", "bowl_death", "bowl_lhb", "bowl_away")}
GROUNDS = ("venue", "venue_i2", "venue_late", "venue_spin")
SINCE = 730           # days: whose deliveries say what the average man of a kind is


def total(D, X, blocks, W, names):
    """What the rows of the parts `names` add to each delivery of a design (D, X), with the coefficients W of a fit whose parts are `blocks`."""
    out = np.zeros((X.shape[0], W.shape[1]))
    for b in names:
        if b not in D.blocks or b not in blocks:
            continue
        (o, labels), (o2, had) = D.blocks[b][:2], blocks[b][:2]
        at = {x: i for i, x in enumerate(had)}
        i = np.array([at.get(x, -1) for x in labels])
        out += X[:, o:o + len(labels)] @ np.where((i >= 0)[:, None], W[o2 + np.maximum(i, 0)], 0.0)
    return out


def narrow(m, f, design, sizes, counted):
    """A saved fit (fit.forecast_part) with its men and grounds drawn in. f: its deliveries in playing order; design(rows of f) -> (D, X), the fit's own
    design; sizes: {"bat", "bowl", "venue": by how much}; counted: which rows of f say what the average man and ground are."""
    out = {**m, "narrowed": dict(sizes)}
    keys = [k for k in ("W", "given") if m.get(k) is not None]
    for k in keys:
        out[k] = m[k].copy()
    for side, (who, kind) in MEN.items():
        if side not in sizes:
            continue
        last = f.drop_duplicates(who, keep="last").reset_index(drop=True)            # his age, his experience and his place as he last had them
        D, X = design(last)
        X = X.tocsc()
        o, labels = m["blocks"][side][:2]
        row = last[who].map({p: o + i for i, p in enumerate(labels)}).fillna(-1).to_numpy(int)
        n = last[who].map(f.loc[counted, who].value_counts()).fillna(0).to_numpy(float)
        kinds, code = np.unique(last[kind].to_numpy(int), return_inverse=True)
        parts = [b for b in D.blocks if b.startswith(side) and b not in (side + "_role", side + "_team", *OWN[side])]
        for k in keys:
            T = total(D, X, m["blocks"], m[k], parts)
            mean = np.stack([np.bincount(code, n * t, len(kinds)) for t in T.T], 1) / np.maximum(np.bincount(code, n, len(kinds)), 1e-9)[:, None]
            seen = (np.bincount(code, n, len(kinds)) > 0)[code] & (row >= 0)
            out[k][row[seen]] += (sizes[side] - 1) * (T - mean[code])[seen]
            for b in OWN[side]:
                if b in m["blocks"]:
                    a, labels_ = m["blocks"][b][:2]
                    out[k][a:a + len(labels_)] *= sizes[side]
    if "venue" in sizes:
        n = f.loc[counted, "venue"].astype(str).value_counts()
        for b in GROUNDS:
            if b in m["blocks"]:
                a, labels = m["blocks"][b][:2]
                w = np.array([n.get(x, 0) for x in labels], float)
                for k in keys:
                    v = out[k][a:a + len(labels)]
                    mean = w @ v / w.sum()
                    out[k][a:a + len(labels)] = mean + sizes["venue"] * (v - mean)
    return out
