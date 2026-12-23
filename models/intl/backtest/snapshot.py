"""A small tracked snapshot of the walk-forward backtest and the market comparison, so the published diagnostics
can show them without the backtest cache (about 1 GB, gitignored).

    BACKTEST_FOLDS=ext python -m models.intl.backtest.snapshot [--entry sized:base] [--before adopted:pre16] [--market DIR] [--out PATH]

entry: the model as published; before: the one it replaced. Reads their cached simulations (python -m models.intl.backtest sim ...) and the
market scorer's tables (python -m models.intl.market.score ENTRY BEFORE; the default directory is the one that call writes). Writes
models/intl/static/walkforward_test.json.
"""
# %% imports
import argparse
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl.backtest import folds, odi, report, scoring
from models.intl.config import STATIC

OUT = STATIC / "walkforward_test.json"
MARKET = folds.LIVE / "market_score"
LABELS = {"Elo": "Elo (results only)", "Elo frozen at cut-off": "Elo frozen at each cut-off", "coin": "Coin (50/50)",
          "blend": "Blend as published (half simulator, half Elo frozen at each cut-off)"}
ENTRY, BEFORE = "sized:base", "adopted:pre16"


def r(x, d=4):
    """Round for the snapshot (NaN -> None)."""
    if isinstance(x, dict):
        return {k: r(v, d) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [r(v, d) for v in x]
    if isinstance(x, (float, np.floating)):
        return None if not np.isfinite(x) else round(float(x), d)
    if isinstance(x, np.integer):
        return int(x)
    return x


# %% outcome tables
def paired(a, b, y, n=10000):
    """Mean two-way log-loss difference a - b on decided matches with a 95% paired bootstrap interval."""
    out = scoring.paired_bootstrap(scoring.ll2_each(a, y), scoring.ll2_each(b, y), n=n)
    return {"diff": out["diff"], "lo": out["lo"], "hi": out["hi"]}


def paired3(d, e1, e2, n=10000):
    res = d["res"].to_numpy()
    l1 = scoring.ll3_each(d[f"{e1}_A"].to_numpy(), d[f"{e1}_B"].to_numpy(), d[f"{e1}_draw"].to_numpy(), res)
    l2 = scoring.ll3_each(d[f"{e2}_A"].to_numpy(), d[f"{e2}_B"].to_numpy(), d[f"{e2}_draw"].to_numpy(), res)
    out = scoring.paired_bootstrap(l1, l2, n=n)
    return {"diff": out["diff"], "lo": out["lo"], "hi": out["hi"]}


def outcomes(entry, before, labels):
    entries = [e for e in (entry, before) if e]
    d = report.frame(entries)
    fc = report.forecasters(d, entries)
    mix, x = odi.blend(fc[entry][0], fc["Elo frozen at cut-off"][0]), fc[entry][1][2]      # the draw stays the simulator's
    fc = {entry: fc[entry], "blend": (mix, (mix * (1 - x), (1 - mix) * (1 - x), x)), **{k: v for k, v in fc.items() if k != entry}}
    t = report.table(d, fc)
    t["forecaster"] = t["forecaster"].map(lambda x: labels.get(x, LABELS.get(x, x)))
    res = d["res"].to_numpy()
    k = np.isin(res, ["A", "B"])
    y = (res[k] == "A").astype(float)
    p = {e: scoring.two_way(d[f"{e}_A"], d[f"{e}_B"])[k] for e in entries}
    elo = d["elo_A"].to_numpy()[k]
    diffs = [dict(a=labels[entry], b=LABELS["Elo"], kind="two-way", **paired(p[entry], elo, y)),
             dict(a=labels[entry], b=LABELS["coin"], kind="two-way", **paired(p[entry], np.full(k.sum(), 0.5), y)),
             dict(a=LABELS["blend"], b=labels[entry], kind="two-way", **paired(mix[k], p[entry], y)),
             dict(a=LABELS["blend"], b=LABELS["Elo"], kind="two-way", **paired(mix[k], elo, y))]
    if before:
        diffs.append(dict(a=labels[entry], b=labels[before], kind="two-way", **paired(p[entry], p[before], y)))
        diffs.append(dict(a=labels[entry], b=labels[before], kind="three-way", **paired3(d, entry, before)))
    # calibration of the adopted entry: favourites, home sides, draws, first-innings ranges, match length
    e = entry
    pa, pb, pdr = d[f"{e}_A"].to_numpy(), d[f"{e}_B"].to_numpy(), d[f"{e}_draw"].to_numpy()
    fav = scoring.calibration_table(p[e], y).merge(scoring.calibration_table(d["elo_A"].to_numpy()[k], y), on="bin",
                                                     suffixes=("", "_elo"))
    home = d["home"].to_numpy() == "A"
    q = np.quantile(pdr, [0.25, 0.5, 0.75])
    b = np.searchsorted(q, pdr, side="right")
    draws = [{"group": f"quarter {j + 1} by quoted draw chance", "n": int((b == j).sum()), "said": float(pdr[b == j].mean()),
              "was": float((res[b == j] == "draw").mean())} for j in range(4)]
    draws.insert(0, {"group": "all", "n": int(len(d)), "said": float(pdr.mean()), "was": float((res == "draw").mean())})
    t1 = d.rename(columns={c: c.split("|", 1)[1] for c in d.columns if c.startswith(f"{e}|")})
    tb = scoring.totals_table(t1)
    length = {"overs_sim": float(t1["x_overs"].mean()), "overs_actual": float(d["overs"].mean()),
              "runs_sim": float(t1["x_runs"].mean()), "runs_actual": float(d["runs"].mean())}
    if before:
        tb0 = scoring.totals_table(d.rename(columns={c: c.split("|", 1)[1] for c in d.columns if c.startswith(f"{before}|")}))
        x0 = d[f"{before}|x_overs"].mean() if f"{before}|x_overs" in d else np.nan
        length.update(overs_before=float(x0), runs_before=float(d.get(f"{before}|x_runs", pd.Series([np.nan])).mean()))
    else:
        tb0 = None
    return {
        "matches": int(len(d)), "decided": int(k.sum()), "first": str(d["date"].min().date()), "last": str(d["date"].max().date()),
        "folds": sorted(d["fold"].unique().tolist(), key=folds.FOLDS.index),
        "table": t.to_dict(orient="records"), "paired": diffs,
        "favourites": fav.to_dict(orient="records"),
        "home": {"n": int(home.sum()), "said": float(pa[home].mean()), "won": float((res[home] == "A").mean()),
                 "draw": float((res[home] == "draw").mean())},
        "draws": draws, "first_innings": tb, "first_innings_before": tb0, "length": length,
    }


# %% market tables
def market(dir_, entry, before):
    """The scorer's headline tables for the adopted entry (and the reference entry where useful)."""
    if dir_ is None or not Path(dir_).exists():
        return None
    rd = lambda n: pd.read_csv(Path(dir_) / f"{n}.csv")
    meta = json.loads((Path(dir_) / "meta.json").read_text())
    acc = rd("accuracy")
    acc = acc[(acc["source"] == "consensus") & acc["kind"].isin(["two", "three"])]
    acc = acc[acc["forecaster"].isin(["market", entry, "Elo", "coin"])]
    cal = rd("calibration")
    cal = cal[cal["forecaster"].isin(["market", entry, "Elo"])]
    bet = rd("betting")
    bet = bet[(bet["entry"] == entry)]
    mov = rd("movement")
    mov = mov[mov["forecaster"].isin([entry, "Elo"])]
    cov = rd("coverage")
    inf = rd("information")
    inf = inf[inf["forecaster"].isin([entry, "Elo"])]
    pw = rd("power")
    pw = pw[pw["measure"].str.contains("log loss")].drop_duplicates(["measure", "against"])
    keep = lambda t, cols: t[[c for c in cols if c in t]].to_dict(orient="records")
    return {"entries": meta.get("entries"), "prices": meta.get("prices"), "n_boot": meta.get("n_boot"),
            "coverage": keep(cov, ["state", "source", "matches", "decided", "three_way", "toss_known"]),
            "accuracy": keep(acc, ["state", "kind", "forecaster", "n", "log_loss", "brier", "minus_market", "lo", "hi"]),
            "calibration": keep(cal, ["state", "forecaster", "n", "slope", "slope_se", "fav_said", "fav_won", "draw_n", "draw_said", "draw_was"]),
            "information": keep(inf, ["state", "forecaster", "n", "p_model_adds", "p_market_adds"]),
            "betting": keep(bet, ["state", "edge_min", "bets", "wins", "mean_edge", "roi_flat", "roi_lo", "roi_hi", "clv_n", "clv",
                                  "clv_lo", "clv_hi", "move", "move_lo", "move_hi"]),
            "movement": keep(mov, ["forecaster", "n", "slope", "lo", "hi"]),
            "power": keep(pw, ["measure", "against", "sd_per_obs", "mde_at_44", "mde_at_300", "mde_at_500"])}


# %% main
def build(entry=ENTRY, before=BEFORE, market_dir=None, out=OUT):
    labels = {entry: "Simulator (walk-forward)", before: "The simulator it replaced (published until December 2026)"}
    snap = {"note": ("Each half-year's Tests are scored by a model fitted on the matches before it. The size of every prior and of every "
                     "swing comes from deliveries before 2019. The XIs are the ones that played; batting orders and bowling plans come "
                     "from earlier matches."),
            "written": str(date.today()), "entries": {"published": entry, "before": before}, "outcomes": outcomes(entry, before, labels)}
    if market_dir is None:
        market_dir = MARKET / "+".join(x.replace(":", "-") for x in (entry, before))
    snap["market"] = market(market_dir, entry, before)
    out.write_text(json.dumps(r(snap), indent=1, allow_nan=False) + "\n")
    print(f"wrote {out} ({out.stat().st_size / 1e3:.1f} kB): {snap['outcomes']['matches']} Tests, market "
          f"{'yes' if snap['market'] else 'no'}")
    return snap


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m models.intl.backtest.snapshot")
    ap.add_argument("--entry", default=ENTRY)
    ap.add_argument("--before", default=BEFORE)
    ap.add_argument("--market")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args(argv)
    if not folds.EXT:
        sys.exit("run it with BACKTEST_FOLDS=ext: the pages say what sixteen half-years showed")
    build(a.entry, a.before, a.market, Path(a.out))


if __name__ == "__main__":
    main(sys.argv[1:])
