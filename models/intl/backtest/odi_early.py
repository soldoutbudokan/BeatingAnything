"""The ODI walk-forward's second run: folds of 2019 to 2022, and the tests declared for them.

    python -m models.intl.backtest.odi_early

Rules: reports/cricket-odi-walkforward-2019-2022-declaration-2026-12-21.md. R1 and R2 ask whether the first-innings range
is too narrow and whether shocks sized on held-out innings mend it; R3 to R5 put three leads of the first run to fresh
matches. Needs the early folds fitted and simulated twice:

    python -m models.intl.backtest.odi fit h2019a --maxiter 800                    (then f2019 and so on, in time order)
    python -m models.intl.backtest.odi sim h2019a
    python -m models.intl.backtest.odi sim h2019a --name shock --shocks heldout    (sizes from the folds of 2023 to 2026)

and the first run's folds and Elo in place. Writes data/backtest/odi/forecasts_2019_2022.csv and results_2019_2022.json.
"""
# %% imports
import json

import numpy as np
import pandas as pd

from models.intl import config
from models.intl.backtest import folds, odi, scoring

ELO = folds.BASE / "elo_odi_2019_2022.parquet"
RESULTS = odi.OUT / "results_2019_2022.json"
FORECASTS = odi.OUT / "forecasts_2019_2022.csv"
NOT_WORSE = 0.003              # R2c: the most log loss the wider shocks may cost, as the upper end of the interval
THREE = 100 - 5 / 3            # R3 to R5 are three leads: decided at 98.3%
RANGES = {"in_90": ("q05_t1", "q95_t1"), "in_50": ("q25_t1", "q75_t1")}


# %% pieces
def interval_score(lo, hi, y, miss=0.1):
    """Score of a central range that should miss a share `miss`: its width plus 2 / miss runs for each run outside."""
    lo, hi, y = (np.asarray(v, float) for v in (lo, hi, y))
    return hi - lo + 2 / miss * (np.maximum(lo - y, 0) + np.maximum(y - hi, 0))


def mean_ci(x, groups=None, n_boot=10000, also=None):
    """Mean of x with a 95% interval, and another level's as lo_wide and hi_wide. groups: resample whole groups."""
    x = np.asarray(x, float)
    r = scoring.paired_bootstrap(x, np.zeros(len(x)), n=n_boot, groups=groups)
    out = dict(n=int(len(x)), mean=r["diff"], lo=r["lo"], hi=r["hi"])
    if also:
        r = scoring.paired_bootstrap(x, np.zeros(len(x)), n=n_boot, groups=groups, level=also)
        out.update(lo_wide=r["lo"], hi_wide=r["hi"])
    return out


def fold_ci(x, fold, level):
    """Mean of x with a t interval on the folds' means, weighted by their size. For an error that drifts from one
    half-year to the next: matches or series drawn afresh would hide the drift."""
    from scipy import stats
    g = pd.Series(np.asarray(x, float)).groupby(np.asarray(fold)).agg(["mean", "size"])
    w, k = (g["size"] / g["size"].sum()).to_numpy(), len(g)
    m = float((w * g["mean"]).sum())
    if k < 3:
        return dict(folds=k, mean=m, lo=float("nan"), hi=float("nan"))
    half = stats.t.ppf(0.5 + level / 200, k - 1) * np.sqrt((w ** 2 * (g["mean"] - m) ** 2).sum() * k / (k - 1))
    return dict(folds=k, mean=m, lo=float(m - half), hi=float(m + half))


def block(fold_list, elo, base=None):
    """One row per ODI of the folds: facts, Elo, and both builds' chances and first-innings ranges (`_shock`)."""
    d = odi.frame(fold_list, base=base, elo=elo, also=[("shock", odi.VARIANT, "shock")])
    s = odi.load_sims(fold_list, name="shock", base=base)
    q = ["x_t1", "sd_t1"] + list(odi.T1_QUANTILES)
    d = d.merge(s[["match_id"] + q].rename(columns={c: c + "_shock" for c in q}), on="match_id", how="left")
    if d[["f_pre_shock", "q05_t1_shock"]].isna().any(axis=None):
        raise ValueError("an ODI has no forecast with held-out shocks")
    return d


# %% the declared tests
def tests(d, new, n_boot=10000):
    """d: both runs' ODIs (block); new: which rows belong to 2019 to 2022."""
    d, new = d.reset_index(drop=True), np.asarray(new, bool)
    y, series = d["y"].to_numpy(float), d["series"].to_numpy()
    full, home = d["t1_full"].to_numpy(bool), d["home"].eq("A").to_numpy()
    assoc = ~(d["A"].isin(config.FULL_MEMBERS) & d["B"].isin(config.FULL_MEMBERS)).to_numpy()
    parts = {"new": new, "first run": ~new, "both": np.ones(len(d), bool)}
    P = {"model": d["f_pre"], "shock": d["f_pre_shock"], "Elo": d["elo_A"], "coin": np.full(len(d), 0.5),
         "blend": odi.blend(d["f_pre"].to_numpy(), d["elo_A"].to_numpy())}
    L = {k: odi.ll_each(np.asarray(v, float), y) for k, v in P.items()}
    t1 = d["t1"].to_numpy(float)

    def held(col, build, k):
        a, b = (d[c + build].to_numpy(float) for c in RANGES[col])
        return mean_ci(((t1 >= a) & (t1 <= b))[k], series[k], n_boot)

    def loss(a, b, k, also=None):
        return mean_ci((L[a] - L[b])[k], None, n_boot, also)
    out = {"matches": {n: dict(odis=int(k.sum()), first_innings=int((k & full).sum()), associate=int((k & assoc).sum()), home=int((k & home).sum()))
                       for n, k in parts.items()},
           "loss": {n: {a: float(v[k].mean()) for a, v in L.items()} for n, k in parts.items()},
           "coverage": {c: {f"{n}, {b or 'base'}": held(c, s, k & full) for n, k in parts.items() for b, s in (("", ""), ("shock", "_shock"))}
                        for c in RANGES}}
    score = {s or "base": interval_score(d["q05_t1" + s], d["q95_t1" + s], t1) for s in ("", "_shock")}
    out["interval_score"] = {n: dict(base=float(score["base"][k & full].mean()), shock=float(score["_shock"][k & full].mean()),
                                     shock_minus_base=mean_ci((score["_shock"] - score["base"])[k & full], series[k & full], n_boot))
                             for n, k in parts.items()}
    out["shock_minus_base"] = {n: loss("shock", "model", k) for n, k in parts.items()}
    out["R3_blend_minus_model_associates"] = {n: loss("blend", "model", k & assoc, THREE) for n, k in parts.items()}
    out["R4_home_won_minus_quoted"] = {n: mean_ci((y - d["f_pre"].to_numpy(float))[k & home], None, n_boot, THREE) for n, k in parts.items()}
    err, fold = d["x_t1"].to_numpy(float) - t1, d["fold"].to_numpy()
    out["R5_first_innings_minus_actual"] = {n: dict(mean_ci(err[k & full], series[k & full], n_boot, THREE),
                                                    folds_95=fold_ci(err[k & full], fold[k & full], 95), folds_983=fold_ci(err[k & full], fold[k & full], THREE))
                                            for n, k in parts.items()}
    out["R6"] = {f"{a} minus {b}": {n: loss(a, b, k) for n, k in parts.items()}
                 for a, b in (("model", "Elo"), ("model", "coin"), ("blend", "model"), ("blend", "Elo"), ("Elo", "coin"))}
    out["rules"] = rules(out)
    return out


def rules(out):
    """The declared decisions, read off the numbers: every one from the new matches, but for R2c (both runs)."""
    base, fix = out["coverage"]["in_90"]["new, base"], out["coverage"]["in_90"]["new, shock"]
    r2 = {"a": bool(base["hi"] < 0.9), "b": bool(fix["lo"] <= 0.9 <= fix["hi"]), "c": bool(out["shock_minus_base"]["both"]["hi"] < NOT_WORSE),
          "d": bool(out["interval_score"]["new"]["shock_minus_base"]["lo"] <= 0)}
    return {"R1 the range is too narrow": r2["a"], "R2 all four parts hold": all(r2.values()), "R2 parts": r2,
            "R3 confirmed": bool(out["R3_blend_minus_model_associates"]["new"]["hi_wide"] < 0),
            "R4 confirmed": bool(out["R4_home_won_minus_quoted"]["new"]["lo_wide"] > 0),
            "R5 confirmed": bool(out["R5_first_innings_minus_actual"]["new"]["folds_983"]["hi"] < 0)}


def slope(p, y, iters=50):
    """The scale on a forecast's log odds that fits the results best, with its standard error. 1: as spread as the
    results warrant; near 0: the forecast says little."""
    z, w = scoring.logit(np.asarray(p, float)), 1.0
    y = np.asarray(y, float)
    for _ in range(iters):
        q = 1 / (1 + np.exp(-w * z))
        w += ((y - q) * z).sum() / (q * (1 - q) * z * z).sum()
    q = 1 / (1 + np.exp(-w * z))
    return dict(slope=float(w), se=float(1 / np.sqrt((q * (1 - q) * z * z).sum())))


def by_members(d):
    """Decided ODIs by how many full members play. Looked at after the declared tests; it decides nothing."""
    d = d[d["y"] != 0.5]
    k, y = d["A"].isin(config.FULL_MEMBERS).astype(int) + d["B"].isin(config.FULL_MEMBERS), d["y"].to_numpy(float)
    P = {"model": d["f_pre"].to_numpy(float), "Elo": d["elo_A"].to_numpy(float)}
    P["blend"] = odi.blend(P["model"], P["Elo"])
    rows = []
    for n, name in ((2, "two full members"), (1, "one of each"), (0, "two associates")):
        g = (k == n).to_numpy()
        if not g.any():
            continue
        up = d["A"].isin(config.FULL_MEMBERS).to_numpy()[g] if n == 1 else P["model"][g] > 0.5
        rows.append(dict(sides=name, n=int(g.sum()), **{f"loss_{f}": float(odi.ll_each(v[g], y[g]).mean()) for f, v in P.items()},
                         slope_model=slope(P["model"][g], y[g]), slope_Elo=slope(P["Elo"][g], y[g]),
                         said=float(np.where(up, P["model"][g], 1 - P["model"][g]).mean()), won=float(np.where(up, y[g], 1 - y[g]).mean())))
    return rows


# %% run
def main():
    early = odi.build_elo(list(folds.EARLY), out=ELO)
    new, first = block(list(folds.EARLY), early), block(folds.STANDARD, None)
    d = pd.concat([new, first], ignore_index=True)
    if d["match_id"].duplicated().any():
        raise ValueError("an ODI sits in both runs")
    out = tests(d, np.arange(len(d)) < len(new))
    out["by_members"] = by_members(d)
    e = early.iloc[0]
    out["elo"] = {k: float(e[k]) for k in ("K", "H", "decay", "assoc", "tune_ll", "tune_n")} | {"tuned_to": str(e["tuned_to"])}
    out["folds"] = [{k: m.get(k) for k in ("fold", "cut", "iters", "secs", "warm_from", "message")} for m in
                    (json.loads((folds.fold_dir(odi.VARIANT, f) / "meta.json").read_text()) for f in folds.EARLY)]
    keep = ["match_id", "date", "fold", "A", "B", "team1", "team2", "country", "venue", "home", "first", "res", "y", "reduced", "unrated", "p_A", "p_B",
            "p_tie", "q_A", "q_B", "q_tie", "f_pre", "f_toss", "f_pre_shock", "f_toss_shock", "elo_A", "elo_cut_A", "t1", "t1_full"]
    keep += [c + s for s in ("", "_shock") for c in ("x_t1", *odi.T1_QUANTILES)]
    new[keep].round(5).to_csv(FORECASTS, index=False)
    RESULTS.write_text(json.dumps(out, indent=1, default=float) + "\n")
    print(json.dumps(out, indent=1, default=float))


if __name__ == "__main__":
    main()
