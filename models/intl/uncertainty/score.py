"""One table for stream 6: the harness's outcome scores plus first-innings totals, match length and draw
calibration, for several backtest entries (VARIANT or VARIANT:SIMNAME) on the matches all of them simulated.

    python -m models.intl.uncertainty.score baseline baseline:unc_lofo [...]
"""
# %% imports
import sys

import numpy as np
import pandas as pd

from models.intl.backtest import report, scoring


# %% extra columns
def extras(d, e):
    t = d.rename(columns={c: c.split("|", 1)[1] for c in d.columns if c.startswith(f"{e}|")})
    tot = scoring.totals_table(t)
    pdr, dr = d[f"{e}_draw"].to_numpy(), (d["res"] == "draw").to_numpy()
    hi = pdr >= np.quantile(pdr, 0.75)
    return {"entry": e, "t1_bias": tot["bias"], "t1_in90": tot.get("in_90"), "t1_in50": tot.get("in_50"), "t1_pinball": tot.get("pinball"),
            "t1_sd_ratio": tot.get("sd_ratio"), "overs_sim": t["x_overs"].mean(), "overs_act": t["overs"].mean(),
            "runs_sim": t["x_runs"].mean(), "runs_act": t["runs"].mean(),
            "draw_ll": float(-np.mean(np.where(dr, np.log(np.clip(pdr, 1e-4, 1)), np.log(np.clip(1 - pdr, 1e-4, 1))))),
            "draw_topq_said": 100 * pdr[hi].mean(), "draw_topq_was": 100 * dr[hi].mean()}


def main(entries, toss=False):
    d = report.frame(entries, toss=toss)
    fc = report.forecasters(d, entries)
    t = report.table(d, fc)
    x = pd.DataFrame([extras(d, e) for e in entries])
    k = np.isin(d["res"], ["A", "B"])
    y = (d["res"].to_numpy()[k] == "A").astype(float)
    ref2 = scoring.ll2_each(fc[entries[0]][0][k], y)
    ref3 = scoring.ll3_each(*fc[entries[0]][1], d["res"].to_numpy())
    for i, e in enumerate(entries):
        b2 = scoring.paired_bootstrap(scoring.ll2_each(fc[e][0][k], y), ref2)
        b3 = scoring.paired_bootstrap(scoring.ll3_each(*fc[e][1], d["res"].to_numpy()), ref3)
        x.loc[i, f"ll2_vs_{entries[0]}"] = f"{b2['diff']:+.3f} [{b2['lo']:+.3f}, {b2['hi']:+.3f}]"
        x.loc[i, f"ll3_vs_{entries[0]}"] = f"{b3['diff']:+.3f} [{b3['lo']:+.3f}, {b3['hi']:+.3f}]"
    print(f"{len(d)} held-out Tests, {int(np.isin(d['res'], ['A', 'B']).sum())} decided")
    print(t.round(3).to_string(index=False))
    print(x.round(3).to_string(index=False))
    return t, x


if __name__ == "__main__":
    main(sys.argv[1:])
