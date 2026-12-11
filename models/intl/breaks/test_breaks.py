"""Run the declared break tests (hypotheses.py) on the ball data and the live model's residuals.

Usage: python -m models.intl.breaks.test_breaks
Writes /tmp/.../breaks/tests.json (read by write_json.py) and prints a table.
"""
# %% imports
import json
import sys

import numpy as np
from scipy.stats import norm

from models.intl.breaks.common import CACHE, RESID_OF, did, full_agg
from models.intl.breaks.hypotheses import H

B = 1000


# %% run


def holm(p):
    p = np.asarray(p, float)
    o = np.argsort(p)
    m = len(p)
    adj = np.empty(m)
    run = 0.0
    for r, i in enumerate(o):
        run = max(run, min(1.0, (m - r) * p[i]))
        adj[i] = run
    return adj


def one_sided_p(z, expect):
    if not np.isfinite(z):
        return np.nan
    if expect == 0:
        return 2 * norm.sf(abs(z))
    return norm.sf(z * expect)


def run():
    a = full_agg()
    rows = []
    for h in H:
        r = dict(id=h["id"], name=h["name"], date=h["date"], scope=h["scope"], primary=h["primary"], expect=h["expect"])
        if h["primary"] == "pak_uae_edge_resid":
            r["raw"] = did(a, h, "pak_uae_edge_resid", B=B, resid_kind="in")
        else:
            r["raw"] = did(a, h, h["primary"], B=B)
        r["secondary"] = {m: did(a, h, m, B=B) for m in h["secondary"]}
        rm = RESID_OF.get(h["primary"])
        if h["resid"] and rm and h["primary"] != "pak_uae_edge_resid":
            r["resid_in"] = did(a, h, rm, B=B, resid_kind="in")
            if h["post"][1] > "2023-01-01":
                ho = did(a, h, rm, B=B, resid_kind="ho")
                if ho.get("n_post_t", 0) >= 3:   # held-out level needs a few matches in the target
                    r["resid_ho_post"] = ho
        r["p_dir"] = one_sided_p(r["raw"]["z"], h["expect"])
        rows.append(r)
        print(h["id"], h["primary"], {k: (round(v, 3) if isinstance(v, float) else v) for k, v in r["raw"].items()},
              "| resid_in", {k: round(v, 3) for k, v in r.get("resid_in", {}).items() if k in ("est", "se", "z")},
              "| ho", {k: round(v, 3) for k, v in r.get("resid_ho_post", {}).items() if k in ("est", "se", "z")},
              flush=True)
        for m, v in r["secondary"].items():
            print("    sec", m, round(v["est"], 3), round(v["se"], 3), round(v["z"], 2))
    adj = holm([r["p_dir"] if np.isfinite(r["p_dir"]) else 1.0 for r in rows])
    for r, p in zip(rows, adj):
        r["p_holm"] = float(p)
    (CACHE / "tests.json").write_text(json.dumps(rows, indent=1, default=float))
    return rows


if __name__ == "__main__":
    run()
    sys.exit(0)
