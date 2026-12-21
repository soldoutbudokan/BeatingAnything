"""The home edge on held-out Tests: how big the gap is, and three walk-forward fixes scored against the simulator.

Declared in reports/cricket-test-home-edge-declaration-2026-12-21.md, results in
reports/cricket-test-home-edge-2026-12-21.md. Side A is the home side in every backtest row.

    BACKTEST_FOLDS=ext python -m models.intl.backtest.home_edge measure [VARIANT:SIM]
    BACKTEST_FOLDS=ext python -m models.intl.backtest sim adopted --name he_half \
        --edit models.intl.uncertainty.sizing:edit_lofo --job-edit models.intl.backtest.home_edge:half     (UNC_VARIANT=adopted)
    BACKTEST_FOLDS=ext python -m models.intl.backtest.home_edge plan [VARIANT:SIM]       writes home_edge_scale.json
    BACKTEST_FOLDS=ext python -m models.intl.backtest sim adopted --name he_scale \
        --edit models.intl.uncertainty.sizing:edit_lofo --job-edit models.intl.backtest.home_edge:scale
    BACKTEST_FOLDS=ext python -m models.intl.backtest.home_edge score [VARIANT:SIM] [--out JSON]

The candidates (each fold's parameter is fitted on decided home Tests that finished before the fold's cut-off):
shift_all, a constant shift of the home side's two-way log-odds fitted on every earlier fold; shift_recent, the same
on the previous four folds; scale, the simulator's homeScale chosen on results through a run at half the edge.
bonus_all and bonus_recent change Elo's home points instead, chosen again before each fold on every decided Test
from 2008 or on the last four years, and are scored on the blend.
"""
# %% imports
import argparse
import json
import sys

import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar

from models.intl.backtest import folds, scoring

MIN_N = 30          # decided home Tests needed before a parameter leaves its neutral value
RECENT = 4          # folds in the recent window
HALF = 0.5          # homeScale of the sensitivity run
S_BOUNDS = (0.0, 1.5)
N_BOOT = 10000
BONUS = tuple(range(0, 161, 20))   # Elo home points tried
BONUS_START = "2008-01-01"
BONUS_YEARS = 4                    # the recent window for Elo's home points


# %% the gap
def boot_mean(d, n=N_BOOT, seed=0, level=95.0):
    """Mean of d with a bootstrap interval over rows. Returns (mean, lo, hi)."""
    d = np.asarray(d, float)
    if len(d) == 0:
        return np.nan, np.nan, np.nan
    bs = d[np.random.default_rng(seed).integers(0, len(d), size=(n, len(d)))].mean(1)
    lo, hi = np.percentile(bs, [(100 - level) / 2, 100 - (100 - level) / 2])
    return float(d.mean()), float(lo), float(hi)


def gap(p_home, won, n=N_BOOT, seed=0):
    """Quoted home chance minus share won: dict(n, quoted, won, gap, lo, hi)."""
    p, y = np.asarray(p_home, float), np.asarray(won, float)
    g, lo, hi = boot_mean(p - y, n, seed)
    return dict(n=int(len(p)), quoted=float(p.mean()) if len(p) else np.nan, won=float(y.mean()) if len(y) else np.nan,
                gap=g, lo=lo, hi=hi)


def gap_table(d, by, col="p_A"):
    """Home gap (three-way: every Test with a home side) for each value of column `by`."""
    h = d[d["home"] == "A"]
    rows = [dict({by: k}, **gap(g[col], g["res"] == "A")) for k, g in h.groupby(by, observed=True, sort=True)]
    return pd.DataFrame(rows)


# %% the shift
def fit_shift(lo, y):
    """Maximum-likelihood constant d so that sigmoid(lo + d) fits y. Returns (d, se)."""
    lo, y = np.asarray(lo, float), np.asarray(y, float)
    if len(lo) == 0 or y.min() == y.max():
        return 0.0, np.inf
    r = minimize_scalar(lambda d: np.mean(np.logaddexp(0, lo + d) - y * (lo + d)), bounds=(-3, 3), method="bounded",
                        options={"xatol": 1e-7})
    p = 1 / (1 + np.exp(-(lo + r.x)))
    return float(r.x), float(1 / np.sqrt(np.sum(p * (1 - p))))


def apply_shift(pa, pb, d):
    """Shift the home side's (A's) two-way log-odds by d. The draw is untouched: A and B share pa + pb."""
    pa, pb = np.asarray(pa, float), np.asarray(pb, float)
    t = 1 / (1 + np.exp(-(scoring.logit(scoring.two_way(pa, pb)) + d)))
    return (pa + pb) * t, (pa + pb) * (1 - t)


def known_before(d, fold, fold_list, recent=None):
    """Mask of decided home Tests from earlier folds (the last `recent` of them if given) that ended before the
    fold's cut-off. Needs columns fold, home, res, last_date."""
    i = fold_list.index(fold)
    prev = fold_list[:i] if recent is None else fold_list[max(0, i - recent):i]
    return (d["fold"].isin(prev) & (d["home"] == "A") & d["res"].isin(["A", "B"])
            & (pd.to_datetime(d["last_date"]) < folds.cut_of(fold))).to_numpy()


def walk_shift(d, fold_list, recent=None, min_n=MIN_N, col=("p_A", "p_B")):
    """fold -> shift fitted on earlier folds only (0 until min_n decided home Tests are known)."""
    lo = scoring.logit(scoring.two_way(d[col[0]].to_numpy(float), d[col[1]].to_numpy(float)))
    y = (d["res"] == "A").to_numpy(float)
    out = {}
    for f in fold_list:
        k = known_before(d, f, fold_list, recent)
        out[f] = fit_shift(lo[k], y[k])[0] if k.sum() >= min_n else 0.0
    return out


def shifted(d, shifts):
    """Rows of d with p_* and q_* of Tests with a home side shifted by their fold's value."""
    x = d.copy()
    s = np.where(x["home"] == "A", x["fold"].map(shifts).astype(float), 0.0)
    for pre in "pq":
        if f"{pre}_A" in x:
            x[f"{pre}_A"], x[f"{pre}_B"] = apply_shift(x[f"{pre}_A"], x[f"{pre}_B"], s)
    return x


# %% the scale
def interp_lo(lo1, lo_half, s, half=HALF):
    """Two-way log-odds at homeScale s, linear through the runs at 1 and at `half`."""
    return np.asarray(lo1, float) + (s - 1.0) * (np.asarray(lo1, float) - np.asarray(lo_half, float)) / (1.0 - half)


def fit_scale(lo1, lo_half, y, bounds=S_BOUNDS, half=HALF):
    """homeScale minimising two-way log loss of the interpolated log-odds."""
    lo1, lo_half, y = np.asarray(lo1, float), np.asarray(lo_half, float), np.asarray(y, float)
    f = lambda s: np.mean(np.logaddexp(0, interp_lo(lo1, lo_half, s, half)) - y * interp_lo(lo1, lo_half, s, half))
    return float(minimize_scalar(f, bounds=bounds, method="bounded", options={"xatol": 1e-5}).x)


def walk_scale(d, dh, fold_list, min_n=MIN_N):
    """fold -> homeScale chosen on earlier folds only (1 until min_n decided home Tests are known). d: the run at
    scale 1; dh: the run at HALF, same matches."""
    dh = dh.set_index("match_id").loc[d["match_id"]]
    lo1 = scoring.logit(scoring.two_way(d["p_A"].to_numpy(float), d["p_B"].to_numpy(float)))
    loh = scoring.logit(scoring.two_way(dh["p_A"].to_numpy(float), dh["p_B"].to_numpy(float)))
    y = (d["res"] == "A").to_numpy(float)
    out = {}
    for f in fold_list:
        k = known_before(d, f, fold_list)
        out[f] = round(fit_scale(lo1[k], loh[k], y[k]), 3) if k.sum() >= min_n else 1.0
    return out


def scale_path(variant, base=None):
    return folds.fold_dir(variant, folds.FOLDS[0], base).parent / "home_edge_scale.json"


# %% Elo's home points
def live_by_bonus(m, K, decay, grid=BONUS):
    """home points -> live Elo forecast of side A for every row of m (elo.matches layout)."""
    from models.intl.backtest import elo
    return {h: elo.run(m, K, float(h), decay)[0] for h in grid}


def walk_bonus(m, live, fold_list, years=None):
    """fold -> the home points whose live forecasts have the lowest two-way log loss on decided Tests that ended
    before the fold's cut-off: all of them since BONUS_START, or those begun in the last `years`."""
    y, won = m["sA"].to_numpy(float), (m["result"] == "win").to_numpy()
    loss = {h: scoring.ll2_each(e, y) for h, e in live.items()}
    out = {}
    for f in fold_list:
        cut = folds.cut_of(f)
        lo = pd.Timestamp(BONUS_START) if years is None else cut - pd.DateOffset(years=years)
        k = won & ((m["date"] >= lo) & (m["last_date"] < cut)).to_numpy()
        out[f] = min(live, key=lambda h: (loss[h][k].mean(), h))
    return out


def elo_with_bonus(m, K, decay, bonus):
    """match id -> side A's Elo chance frozen at its fold's cut-off, each fold with its own home points."""
    from models.intl.backtest import elo
    out = {}
    for f, h in bonus.items():
        lo, hi = folds.window(f)
        k = ((m["date"] >= lo) & (m["date"] < hi)).to_numpy()
        e = elo.run(m[m["date"] < hi], K, float(h), decay, freeze=lo)[0]
        out.update(zip(m["match_id"][k], e[k[:len(e)]]))
    return out


# %% harness hooks (--job-edit)
def half(job, row, fold):
    """Sensitivity run: half the home edge in every match."""
    if job["opts"].get("home"):
        job["opts"]["homeScale"] = HALF
    return job


def scale(job, row, fold):
    """The fold's walk-forward homeScale (home_edge_scale.json, written by `plan`). A scale of exactly 1 leaves the
    job untouched, so that fold reproduces the unscaled run."""
    s = json.loads(scale_path(row["variant"]).read_text())["scale"][fold]
    if job["opts"].get("home") and s != 1.0:
        job["opts"]["homeScale"] = float(s)
    return job


# %% scoring
def losses(d):
    """Per-match two-way loss (NaN when not decided), three-way loss and first-innings pinball (both sides)."""
    y = (d["res"] == "A").to_numpy(float)
    dec = d["res"].isin(["A", "B"]).to_numpy()
    l2 = np.where(dec, scoring.ll2_each(scoring.two_way(d["p_A"].to_numpy(float), d["p_B"].to_numpy(float)), y), np.nan)
    l3 = scoring.ll3_each(d["p_A"].to_numpy(float), d["p_B"].to_numpy(float), d["p_draw"].to_numpy(float), d["res"].to_numpy())
    lev = np.array([0.05, 0.25, 0.5, 0.75, 0.95])
    pin = np.zeros(len(d))
    for side in "AB":
        q = d[[f"q{int(100 * v):02d}_t1{side}" for v in lev]].to_numpy(float)
        u = d[f"t1{side}"].to_numpy(float)[:, None] - q
        pin += np.nan_to_num(np.maximum(lev * u, (lev - 1) * u).mean(1))
    return l2, l3, pin


def diff(a, b, level=95.0, n=N_BOOT, seed=0):
    """Mean of a - b over rows where both are finite, with a paired bootstrap interval. (mean, lo, hi, n)."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    k = np.isfinite(a) & np.isfinite(b)
    m, lo, hi = boot_mean(a[k] - b[k], n, seed, level)
    return m, lo, hi, int(k.sum())


def compare(cand, ref, pinball=False):
    """The declared comparison of a candidate's rows against the simulator's (same matches, same order)."""
    assert (cand["match_id"].to_numpy() == ref["match_id"].to_numpy()).all()
    (c2, c3, cp), (r2, r3, rp) = losses(cand), losses(ref)
    h = (ref["home"] == "A").to_numpy()
    out = dict(ll2=float(np.nanmean(c2)), ll3=float(c3.mean()), d2=diff(c2, r2), d2_983=diff(c2, r2, level=100 - 5 / 3), d3=diff(c3, r3),
               gap=gap(cand["p_A"][h], (cand["res"] == "A")[h]), ref_gap=gap(ref["p_A"][h], (ref["res"] == "A")[h]))
    if pinball:
        out["dpin"] = diff(cp, rp)
    out["pass"] = bool(out["d2"][2] < 0 and out["d3"][1] <= 0 and abs(out["gap"]["gap"]) < abs(out["ref_gap"]["gap"])
                       and (not pinball or out["dpin"][1] <= 0))
    return out


def needed(d, z=1.96):
    """Matches needed for the mean of d to sit z standard errors from zero: (z x SD / mean)^2."""
    d = np.asarray(d, float)
    d = d[np.isfinite(d)]
    return float("inf") if d.mean() == 0 else float((z * d.std(ddof=1) / d.mean()) ** 2)


# %% data
def load(entry="adopted:lofo16", fold_list=None, base=None):
    """A simulation's rows with last_date and Elo (frozen at the cut-off, and live) for side A."""
    from models.intl.backtest import elo as elo_mod
    from models.intl.backtest import report, simulate
    v, s = report.parse(entry)
    d = simulate.load_sims(v, s, fold_list or folds.FOLDS, base)
    d["match_id"] = d["match_id"].astype(str)
    el = elo_mod.load()
    el["match_id"] = el["match_id"].astype(str)
    d = d.merge(el[["match_id", "last_date", "elo_A", "elo_cut_A"]], on="match_id", how="left")
    d["date"] = pd.to_datetime(d["date"])
    d["last_date"] = pd.to_datetime(d["last_date"]).fillna(d["date"] + pd.Timedelta(days=4))
    d["year"] = d["date"].dt.year
    d["period"] = (d["year"] - (d["year"] + 1) % 2).astype(str) + "-" + ((d["year"] - (d["year"] + 1) % 2 + 1) % 100).astype(str).str.zfill(2)
    return d


def blend_rows(d, w=0.5):
    """Rows with the simulator's two-way log-odds blended with Elo frozen at the cut-off (weight w on the simulator)."""
    from models.intl.backtest import blend
    return blend.resplit(d, d["elo_cut_A"].to_numpy(float), w)


# %% command line
def _fmt(t):
    return f"{t[0]:+.4f} [{t[1]:+.4f}, {t[2]:+.4f}]"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m models.intl.backtest.home_edge")
    ap.add_argument("cmd", choices=["measure", "plan", "score"])
    ap.add_argument("entry", nargs="?", default="adopted:lofo16")
    ap.add_argument("--half", default="he_half")
    ap.add_argument("--scaled", default="he_scale")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    v = a.entry.split(":")[0]
    d = load(a.entry)
    fl = folds.FOLDS
    if a.cmd == "measure":
        for by in ("period", "year", "A", "B"):
            print(gap_table(d, by).round(3).to_string(index=False), "\n")
        return
    if a.cmd == "plan":
        s = walk_scale(d, load(f"{v}:{a.half}"), fl)
        scale_path(v).write_text(json.dumps({"entry": a.entry, "half": a.half, "scale": s}, indent=1))
        print(s)
        return
    cands = {"shift_all": shifted(d, walk_shift(d, fl)), "shift_recent": shifted(d, walk_shift(d, fl, RECENT))}
    try:
        cands["scale"] = load(f"{v}:{a.scaled}").set_index("match_id").loc[d["match_id"]].reset_index()
    except FileNotFoundError:
        print("no scaled run; scoring the shifts only")
    res = {k: compare(x, d, pinball=(k == "scale")) for k, x in cands.items()}
    for k, r in res.items():
        print(f"{k}: two-way {r['ll2']:.4f} diff {_fmt(r['d2'])}; three-way diff {_fmt(r['d3'])}; gap {r['gap']['gap']:+.4f} "
              f"(simulator {r['ref_gap']['gap']:+.4f}); pass {r['pass']}")
    if a.out:
        with open(a.out, "w") as fh:
            json.dump(res, fh, indent=1)


if __name__ == "__main__":
    main(sys.argv[1:])
