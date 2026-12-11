"""Robustness for the declared tests: shorter windows and placebo dates. Not part of the declared pass rule.

* short: windows cut to two years either side of the break (post window kept if already shorter).
* placebo: the same test with the break moved two years earlier, both windows ending at the real date, so a
  steady trend (not a jump) would show up here too.
Usage: python -m models.intl.breaks.robustness
"""
# %% imports
import json

import pandas as pd

from models.intl.breaks.common import CACHE, did, full_agg
from models.intl.breaks.hypotheses import H


# %% variants


def shift(d, years):
    return (pd.Timestamp(d) + pd.DateOffset(years=years)).strftime("%Y-%m-%d")


def variants(h):
    out = {}
    if h["pre"] is None:
        return out
    t = h["date"]
    s = dict(h)
    s["pre"] = (max(h["pre"][0], shift(t, -2)), h["pre"][1])
    s["post"] = (h["post"][0], min(h["post"][1], shift(t, 2)))
    s["post2"] = None
    out["short2y"] = s
    p = dict(h)
    p["pre"] = (shift(t, -4), shift(t, -2))
    p["post"] = (shift(t, -2), t)
    p["post2"] = None
    out["placebo_minus2y"] = p
    return out


def run():
    a = full_agg()
    res = {}
    for h in H:
        if h["pre"] is None:
            continue
        res[h["id"]] = {}
        for k, v in variants(h).items():
            r = did(a, v, h["primary"], B=500)
            res[h["id"]][k] = r
            print(h["id"], k, round(r["est"], 3), round(r["se"], 3), round(r["z"], 2), r.get("n_pre_t"), r.get("n_post_t"))
    (CACHE / "robust.json").write_text(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    run()
