"""Walk-forward tuning of recency half-life, shrinkage strengths and optional blocks.

Two paths.
* Per-ball (the original): two folds per format, train before a cut-off, score per-ball log loss on the window
  after it, each variant compared with the base ball by ball (standard error clustered by match).
      python -m models.intl.tune odi|test [round | adopt]
* Outcome screen (Tests; stream 8): candidate settings are named variants of the walk-forward backtest
  (models/intl/backtest/variants.py). Each is fitted on the screen folds through the harness and scored on how
  well its held-out per-ball expectations rank the two sides of each match (the runs-per-wicket gap), with the
  per-ball log loss beside it. No simulation, so a candidate costs only its fits.
      python -m models.intl.tune screen VARIANT [VARIANT ...] [--folds F1,F2] [--ref baseline]
      python -m models.intl.tune outcome VARIANT [VARIANT ...] [--folds F1,F2]     fit + resid + screen
  Settings picked here are confirmed on every fold with simulated match outcomes (backtest sim + report).
"""
# %% imports
import json
import sys
import time

import numpy as np
import pandas as pd

from models.intl.config import FORMATS

K_PSEUDO = 2.0   # pseudo-wickets at the expected rate added to each side's actual runs per wicket

NO_PLAYERS = dict(bat=1e9, bat_split=1e9, bat_type=1e9, bowl=1e9, bowl_split=1e9)


def grid(fmt, rnd):
    H = fmt.default_half_life
    if rnd == 1:
        # ordered so the variants round 2 depends on most come first
        g = [("base", H, {}), ("no player terms", H, NO_PLAYERS), ("half-life 9", 9.0, {}), ("half-life 14", 14.0, {}),
             ("season walk tighter", H, dict(rw=800)), ("no other-format prior", H, dict(xf=None)),
             ("team prior tighter", H, dict(team=30)), ("venue tighter", H, dict(venue=1000, venue2=2000))]
        if fmt.key == "odi":
            g += [("chase x wickets in hand", H, dict(chase_w=30.0)), ("no terms for past field restrictions", H, dict(rules=None))]
        else:
            g += [("match-state tighter", H, dict(sit=10.0)), ("match-state looser", H, dict(sit=1.0))]
        g += [("half-life 3", 3.0, {}), ("season walk looser", H, dict(rw=50)), ("venue looser", H, dict(venue=100, venue2=200)),
              ("players looser", H, dict(bat=20, bowl=50)), ("players tighter", H, dict(bat=80, bowl=200)),
              ("splits looser", H, dict(bat_split=50, bowl_split=50, bat_type=75)),
              ("splits tighter", H, dict(bat_split=300, bowl_split=300, bat_type=450))]
        return g
    # round 2: everything round 1 supported, taken together, then a few steps further along the same axes
    r1 = {r["name"]: r for r in json.loads((fmt.proc / "tuning_r1.json").read_text())}
    better = lambda n: n in r1 and r1[n].get("d_vs_base", 0) < -1.5 * r1[n].get("d_se", 1)
    not_worse = lambda n: n in r1 and r1[n].get("d_vs_base", 1) <= 0.5 * r1[n].get("d_se", 0)
    hl = [r for n, r in r1.items() if n == "base" or n.startswith("half-life")]
    H2 = min(hl, key=lambda r: r["ll"])["half_life"]
    over = {}
    for n, o in (("season walk tighter", dict(rw=800)), ("season walk looser", dict(rw=50)),
                 ("venue tighter", dict(venue=1000, venue2=2000)), ("venue looser", dict(venue=100, venue2=200)),
                 ("team prior tighter", dict(team=30)), ("players tighter", dict(bat=80, bowl=200)),
                 ("players looser", dict(bat=20, bowl=50)), ("splits tighter", dict(bat_split=300, bowl_split=300, bat_type=450)),
                 ("splits looser", dict(bat_split=50, bowl_split=50, bat_type=75)), ("match-state tighter", dict(sit=10.0)),
                 ("match-state looser", dict(sit=1.0)), ("chase x wickets in hand", dict(chase_w=30.0))):
        if better(n):
            over.update(o)
    for n, k in (("no other-format prior", "xf"), ("no terms for past field restrictions", "rules")):
        if not_worse(n):   # a block that does not pay for itself is left out
            over[k] = None
    g = [("combined", H2, dict(over))]
    if over.get("rw") == 800:   # the tighter walk won in round 1: try one step further
        g.append(("combined, season walk 3000", H2, dict(over, rw=3000)))
    return g


def run(key, rnd=1, extra=None):
    from models.intl.fit import build_design, fit_model, indices, load, logloss_rows, map_env
    fmt = FORMATS[key]
    out = fmt.proc / f"tuning_r{rnd}.json"
    f = load(key)
    idx = indices(f)
    results = json.loads(out.read_text()) if out.exists() else []
    done = {r["name"] for r in results}
    todo = [g for g in (extra or grid(fmt, rnd)) if g[0] not in done]
    if not todo:
        return results
    folds = []
    for lo, hi in fmt.cutoffs:
        lo, hi = pd.Timestamp(lo), pd.Timestamp(hi)
        train = f[f["date"] < lo].reset_index(drop=True)
        test = map_env(train, f[(f["date"] >= lo) & (f["date"] < hi)].reset_index(drop=True))
        folds.append((train, test))
    base_ll, base_W = None, [None] * len(folds)
    if "base" in done or rnd > 1:   # reload the round-1 base losses for paired comparisons (and as a warm start)
        cache = np.load(fmt.proc / "tuning_r1_base.npz", allow_pickle=True)
        base_ll = [cache[f"ll{k}"] for k in range(len(folds))]
        base_W = [cache[f"W{k}"] for k in range(len(folds))]
    for name, H, over in todo:
        lam = {k: v for k, v in dict(fmt.default_lam, **over).items() if v is not None}
        t = time.time()
        lls, its = [], []
        for k, (train, test) in enumerate(folds):
            fitr, D, idx_k = fit_model(train, fmt, lam, H, train["date"].max(), idx=idx, maxiter=400 if rnd == 1 else 600,
                                   tol=1e-7 if rnd == 1 else 1e-9, W0=base_W[k])
            _, Xt = build_design(test, idx_k, fmt, lam)   # idx_k: idx plus the fit's recent window, if any
            ll, _ = logloss_rows(Xt, test["y"].to_numpy(), fitr.W)
            lls.append(ll)
            its.append(int(fitr.res.nit))
            if name == "base":
                base_W[k] = fitr.W.copy()
        if name == "base":
            base_ll = lls
            np.savez(fmt.proc / "tuning_r1_base.npz", **{f"ll{k}": v for k, v in enumerate(lls)},
                     **{f"W{k}": v for k, v in enumerate(base_W)})
        r = dict(name=name, half_life=H, lam=lam, iters=its, secs=round(time.time() - t),
                 ll=float(np.concatenate(lls).mean()), ll_folds=[float(x.mean()) for x in lls],
                 n_balls=[int(len(x)) for x in lls])
        if base_ll is not None and name != "base":
            d = np.concatenate(lls) - np.concatenate(base_ll)
            mid = np.concatenate([t_["match_id"].to_numpy() for _, t_ in folds])
            g = pd.DataFrame({"m": mid, "d": d}).groupby("m")["d"].agg(["sum", "size"])
            nm = len(g)
            r["d_vs_base"] = float(d.mean())
            r["d_se"] = float(np.sqrt(nm / (nm - 1) * np.sum((g["sum"] - d.mean() * g["size"]) ** 2)) / len(d))
            r["n_matches"] = int(nm)
        results.append(r)
        out.write_text(json.dumps(results, indent=1))
        print(f"{key} r{rnd} {name}: ll={r['ll']:.5f} folds={[round(x, 5) for x in r['ll_folds']]} "
              f"d={r.get('d_vs_base', 0):+.5f}+/-{r.get('d_se', 0):.5f} it={its} {r['secs']}s", flush=True)
    return results


def adopt(key):
    """Write the configuration with the best holdout score to models/intl/static/hyper_<format>.json."""
    from models.intl.config import STATIC
    fmt = FORMATS[key]
    rows = []
    for rnd in (1, 2):
        p = fmt.proc / f"tuning_r{rnd}.json"
        if p.exists():
            rows += [dict(r, round=rnd) for r in json.loads(p.read_text()) if r["lam"].get("bat", 0) < 1e8]
    best = min(rows, key=lambda r: r["ll"])
    out = {"half_life": best["half_life"], "lam": best["lam"],
           "note": (f"Adopted: round {best['round']} '{best['name']}', walk-forward log loss {best['ll']:.5f} "
                    f"({best.get('d_vs_base', 0):+.5f} +/- {best.get('d_se', 0):.5f} against the base). "
                    "Evidence: Diagnostics sheet, tuning table.")}
    (STATIC / f"hyper_{key}.json").write_text(json.dumps(out, indent=1))
    print(f"{key}: adopted {best['name']} (round {best['round']}) H={best['half_life']} ll={best['ll']:.5f}")
    return out


# %% outcome screen (held-out, no simulation)


def side_table(r):
    """One row per held-out match and batting side from a residual table (backtest resid): actual and expected
    runs and wickets, and log runs per wicket (actual shrunk by K_PSEUDO wickets at the expected rate)."""
    g = (r.assign(bat_team=r["bat_team"].astype(str), bowl_team=r["bowl_team"].astype(str), n=1)
         .groupby(["fold", "match_id", "bat_team", "bowl_team"], observed=True)
         .agg(R=("runs_total", "sum"), W=("w", "sum"), xR=("xr", "sum"), xW=("xw", "sum"), n=("n", "sum"), ll=("ll", "sum"),
              home=("bat_home", "max"), away=("bowl_home", "max")).reset_index())
    g["xlr"] = np.log(g["xR"] / g["xW"])
    g["lr"] = np.log((g["R"] + K_PSEUDO * g["xR"] / g["xW"]) / (g["W"] + K_PSEUDO))
    return g


def match_table(sides, results=None):
    """Both sides of each match side by side. A is the home side (else the first in name order); gap = A's log
    runs per wicket minus B's, actual and expected. results: {match_id: 'A team' | 'draw' ...} winner names."""
    rows = []
    for (fold, mid), g in sides.groupby(["fold", "match_id"], sort=False):
        if len(g) != 2:
            continue
        g = g.sort_values(["home", "bat_team"], ascending=[False, True])
        a, b = g.iloc[0], g.iloc[1]
        rows.append(dict(fold=fold, match_id=mid, A=a["bat_team"], B=b["bat_team"], home=bool(a["home"]),
                         gap=a["lr"] - b["lr"], xgap=a["xlr"] - b["xlr"], n=int(a["n"] + b["n"]), ll=a["ll"] + b["ll"]))
    m = pd.DataFrame(rows)
    if results is not None and len(m):
        w = m["match_id"].map(results)
        m["y"] = np.where(w == m["A"], 1.0, np.where(w == m["B"], 0.0, np.nan))
    return m


def _logit_fit(x, y):
    """One-coefficient logistic regression through the origin (Newton)."""
    b = 0.0
    for _ in range(50):
        p = 1 / (1 + np.exp(-b * x))
        h = np.sum(p * (1 - p) * x * x)
        if h <= 0:
            break
        b += np.sum((y - p) * x) / h
    return b


def screen_stats(m, sides):
    """The screen. Gap: actual against expected runs-per-wicket gap between the sides (slope and R2 of actual on
    expected, mean squared error). Home: mean error of the home side's gap (positive: home sides did better than
    expected). Team: RMS of the pooled residual of each team's batting and bowling in each fold. Win: log loss
    of the winner from the expected gap through a one-coefficient logistic, coefficient fitted leave one fold
    out. Ball: held-out per-ball log loss."""
    x, y = m["xgap"].to_numpy(), m["gap"].to_numpy()
    e = y - x
    c = np.cov(x, y)
    out = dict(matches=len(m), mse=float(np.mean(e ** 2)), slope=float(c[0, 1] / c[0, 0]) if c[0, 0] > 0 else np.nan,
               r2=float(np.corrcoef(x, y)[0, 1] ** 2), bias=float(e.mean()), home=float(e[m["home"].to_numpy()].mean()),
               xgap_sd=float(np.std(x)))
    tg = []
    for side, col in (("bat", "bat_team"), ("bowl", "bowl_team")):
        t = sides.groupby(["fold", col]).agg(R=("R", "sum"), W=("W", "sum"), xR=("xR", "sum"), xW=("xW", "sum"), k=("match_id", "nunique"))
        t["e"] = np.log((t["R"] + K_PSEUDO * t["xR"] / t["xW"]) / (t["W"] + K_PSEUDO)) - np.log(t["xR"] / t["xW"])
        tg.append(t)
    t = pd.concat(tg)
    out["team_rms"] = float(np.sqrt(np.average(t["e"] ** 2, weights=t["k"])))
    if "y" in m:
        d = m[m["y"].notna()]
        out["decided"] = len(d)
        folds_ = d["fold"].unique()
        lo = []
        for f_ in folds_:
            tr, te = d[d["fold"] != f_], d[d["fold"] == f_]
            b = _logit_fit(tr["xgap"].to_numpy(), tr["y"].to_numpy()) if len(folds_) > 1 else _logit_fit(d["xgap"].to_numpy(), d["y"].to_numpy())
            p = np.clip(1 / (1 + np.exp(-b * te["xgap"].to_numpy())), 1e-4, 1 - 1e-4)
            lo.append(-(te["y"] * np.log(p) + (1 - te["y"]) * np.log(1 - p)))
        out["win_ll"] = float(np.concatenate(lo).mean())
        out["win_coef"] = float(_logit_fit(d["xgap"].to_numpy(), d["y"].to_numpy()))
    out["ball_ll"] = float(m["ll"].sum() / m["n"].sum())
    return out


def paired(m, mref, col):
    """Mean difference of a per-match quantity against a reference variant on the same matches, with its SE."""
    j = m.merge(mref, on=["fold", "match_id"], suffixes=("", "_ref"))
    if col == "se":
        d = (j["gap"] - j["xgap"]) ** 2 - (j["gap_ref"] - j["xgap_ref"]) ** 2
        return float(d.mean()), float(d.std(ddof=1) / np.sqrt(len(d)))
    # per-ball log loss: per-match sums, ratio-of-sums difference with a match-clustered SE
    d = j["ll"] - j["ll_ref"]
    n = j["n"].sum()
    return float(d.sum() / n), float(np.sqrt(len(d) / (len(d) - 1) * np.sum((d - d.sum() / n * j["n"]) ** 2)) / n)


def winners():
    """{match_id: winning team, or 'draw' / 'tie'} from the live processed matches."""
    mm = pd.read_parquet(FORMATS["test"].proc / "matches.parquet", columns=["match_id", "result", "winner"])
    return dict(zip(mm["match_id"].astype(str), np.where(mm["result"].isin(["draw", "tie"]), mm["result"], mm["winner"].astype(str))))


def screen_one(variant, fold_list, res=None):
    from models.intl.backtest import resid
    r = resid.load_resid(variant, fold_list)
    r["match_id"] = r["match_id"].astype(str)
    sides = side_table(r)
    return match_table(sides, res if res is not None else winners()), sides


def screen(variants, fold_list=None, ref="baseline", out=None):
    """Screen rows for each variant on the folds given (default: the declared screen folds), with paired
    differences against the reference variant. Appends to data/processed/intl/backtest/screen.json."""
    from models.intl.backtest import folds as F
    from models.intl.backtest.variants import SCREEN_FOLDS
    fold_list = fold_list or SCREEN_FOLDS
    res = winners()
    mref, _ = screen_one(ref, fold_list, res)
    out = out or F.BASE / "screen.json"
    rows = json.loads(out.read_text()) if out.exists() else []
    new = []
    for v in variants:
        m, sides = screen_one(v, fold_list, res)
        r = dict(variant=v, folds=list(fold_list), ref=ref, **screen_stats(m, sides))
        if v != ref:
            r["d_mse"], r["d_mse_se"] = paired(m, mref, "se")
            r["d_ball"], r["d_ball_se"] = paired(m, mref, "ll")
        new.append(r)
        rows = [x for x in rows if not (x["variant"] == v and x["folds"] == list(fold_list) and x["ref"] == ref)] + [r]
    out.write_text(json.dumps(rows, indent=1))
    cols = ["variant", "matches", "mse", "d_mse", "d_mse_se", "slope", "r2", "home", "team_rms", "win_ll", "ball_ll", "d_ball", "d_ball_se"]
    t = pd.DataFrame(new)
    print(t[[c for c in cols if c in t]].round(5).to_string(index=False))
    return t


def outcome(variants, fold_list=None):
    """Tuning on the outcome screen: fit each candidate variant on the screen folds through the backtest harness
    (warm from its spec's warm variant), build its held-out residuals, then screen them all."""
    from models.intl.backtest import fitting, resid
    from models.intl.backtest.variants import SCREEN_FOLDS
    fold_list = fold_list or SCREEN_FOLDS
    for v in variants:
        for f_ in fold_list:
            fitting.fit_fold(v, f_)
            resid.resid_fold(v, f_)
    return screen(variants, fold_list)


if __name__ == "__main__":
    a = sys.argv[1:]
    fl = None
    if "--folds" in a:
        i = a.index("--folds")
        fl = a[i + 1].split(",")
        a = a[:i] + a[i + 2:]
    ref = "baseline"
    if "--ref" in a:
        i = a.index("--ref")
        ref = a[i + 1]
        a = a[:i] + a[i + 2:]
    if a[0] == "screen":
        screen(a[1:], fl, ref)
    elif a[0] == "outcome":
        outcome(a[1:], fl)
    elif len(a) > 1 and a[1] == "adopt":
        adopt(a[0])
    else:
        run(a[0], int(a[1]) if len(a) > 1 else 1)
