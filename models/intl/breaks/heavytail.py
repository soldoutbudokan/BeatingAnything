"""Are season-to-season moves in host-country scoring heavy-tailed?

For each host country and season (two or more Tests) take log runs per dismissal and log dismissals per ball.
Step d = x_s - x_prev between consecutive hosted seasons. Under the model's assumption a step is a Gaussian walk
increment (variance tau^2) plus sampling noise. tau^2 is estimated by moments: mean(d^2 - noise var).
Null distribution: keep each season's own sampling noise (resample its matches, centred on the season value) and
add a Gaussian step N(0, tau^2). Statistics: excess kurtosis of standardised steps, share beyond 2.5 SD, and the
largest step. 4000 simulations. Done on raw values (2003 on) and on the live model's in-sample residual of the
same measure (2016 on), which shows what is left once the fitted walk has taken its share.

Usage: python -m models.intl.breaks.heavytail
"""
# %% imports
import json

import numpy as np
import pandas as pd
from scipy.stats import kurtosis

from models.intl.breaks.common import CACHE, PROC, full_agg

NSIM = 4000
MEAS = {"log_rpw": [("runs", 1), ("dis", -1)], "log_wpb": [("dis", 1), ("balls", -1)],
        "r_log_rpw": [("r_runs", 1), ("xr", -1), ("w", -1), ("xw", 1)], "r_log_wpb": [("w", 1), ("xw", -1)]}


# %% season values with bootstrap noise


def season_table(a, meas, rng, B):
    feats = sorted({f for f, _ in MEAS[meas]})
    sign = dict(MEAS[meas])
    g = a.groupby(["host", "cseason", "match_id"])[feats].sum().reset_index()
    first = a.groupby(["host", "cseason"])["date"].min().rename("d0")
    rows = []
    for (h, s), df in g.groupby(["host", "cseason"]):
        if len(df) < 2:
            continue
        X = df[feats].to_numpy(float)
        if np.any(X.sum(0) <= 0):
            continue
        val = sum(sign[f] * np.log(X[:, j].sum()) for j, f in enumerate(feats))
        ix = rng.integers(0, len(df), size=(B, len(df)))
        T = X[ix].sum(1)
        with np.errstate(divide="ignore"):
            bs = sum(sign[f] * np.log(T[:, j]) for j, f in enumerate(feats))
        bs = np.where(np.isfinite(bs), bs, np.nan)
        noise = bs - np.nanmean(bs)
        rows.append(dict(host=h, season=s, d0=first.loc[(h, s)], val=val, n=len(df), noise=noise))
    t = pd.DataFrame(rows).sort_values(["host", "d0"])
    return t


def steps(t):
    out = []
    for h, df in t.groupby("host"):
        df = df.sort_values("d0")
        for i in range(1, len(df)):
            a0, a1 = df.iloc[i - 1], df.iloc[i]
            out.append(dict(host=h, s0=a0["season"], s1=a1["season"], d=a1["val"] - a0["val"],
                            nz=(a1["noise"], a0["noise"])))
    return out


def stats(z):
    z = np.asarray(z)
    return dict(kurt=float(kurtosis(z, fisher=True, bias=False)), tail25=float(np.mean(np.abs(z) > 2.5)),
                maxabs=float(np.max(np.abs(z))))


def run_one(a, meas, rng):
    t = season_table(a, meas, rng, NSIM)
    st = steps(t)
    d = np.array([s["d"] for s in st])
    nv = np.array([np.nanvar(s["nz"][0]) + np.nanvar(s["nz"][1]) for s in st])
    tau2 = max(0.0, float(np.mean(d ** 2 - nv)))
    sd = np.sqrt(tau2 + nv)
    zobs = d / sd
    obs = stats(zobs)
    sims = {k: [] for k in obs}
    for b in range(NSIM):
        e = np.array([np.nan_to_num(s["nz"][0][b]) - np.nan_to_num(s["nz"][1][b]) for s in st])
        zs = (e + rng.normal(0, np.sqrt(tau2), len(st))) / sd
        for k, v in stats(zs).items():
            sims[k].append(v)
    pv = {k: float((1 + np.sum(np.array(sims[k]) >= obs[k])) / (NSIM + 1)) for k in obs}
    big = sorted(zip(np.abs(zobs), zobs, st), key=lambda x: -x[0])[:8]
    res = dict(measure=meas, n_steps=len(st), tau=float(np.sqrt(tau2)), noise_sd_median=float(np.median(np.sqrt(nv))),
               observed=obs, null_mean={k: float(np.mean(v)) for k, v in sims.items()}, p=pv,
               largest=[dict(host=s["host"], from_=s["s0"], to=s["s1"], step=float(s["d"]), z=float(z)) for _, z, s in big])
    print(json.dumps(res, indent=1))
    return res


def run():
    rng = np.random.default_rng(7)
    a = full_agg()
    m = pd.read_parquet(PROC / "matches.parquet", columns=["match_id", "season"])
    m["match_id"] = m["match_id"].astype(str)
    a = a.merge(m, on="match_id", how="left")
    a["cseason"] = a["season"].astype(str)
    out = [run_one(a, k, rng) for k in ("log_rpw", "log_wpb")]
    ar = a[a["has_res"]]
    out += [run_one(ar, k, rng) for k in ("r_log_rpw", "r_log_wpb")]
    (CACHE / "heavytail.json").write_text(json.dumps(out, indent=1, default=float))


if __name__ == "__main__":
    run()
