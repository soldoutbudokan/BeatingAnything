"""Optional step for the published projections: blend the simulator's two-way price with results-only Elo.

Two-way log-odds = (1 - w) x the simulator's + w x Elo's; the draw (and tie) chance stays the simulator's and the two
sides share the rest in the blended proportion. w = 0.5 is what was tested. The ratings are those at the published model's data
cut-off, moved on by the results since that the fixtures feed gives (catch_up): the walk-forwards were run both ways, with Elo frozen at
each fold's cut-off and with every earlier result known.

Tests: every match. Declared in reports/cricket-test-books-declaration-2026-12-20.md, scored in
reports/cricket-test-books-2026-12-20.md.
ODIs: only those with an associate side, where the ball-by-ball model is weak. Declared in
reports/cricket-odi-walkforward-2019-2022-declaration-2026-12-21.md (R3), scored in
reports/cricket-odi-walkforward-2019-2022-2026-12-22.md.

Off unless INTL_TEST_ELO_BLEND / INTL_ODI_ELO_BLEND is set to the weight on Elo; the scheduled refresh
(.github/workflows/cricket-schedule.yml) sets 0.5. The ratings are read from docs/models/<format>/data/elo.json, which
the build writes:

    python -m models.intl.elo_blend [test] [odi] [--through YYYY-MM-DD]   (elo.json from the processed matches;
                                                                          --through stops at an earlier cut-off)
"""
# %% imports
import json
import math
import os
import sys

import numpy as np
import pandas as pd

from models.intl import recent
from models.intl.config import FORMATS, FULL_MEMBERS

ENV = {"test": "INTL_TEST_ELO_BLEND", "odi": "INTL_ODI_ELO_BLEND"}
START = {"Bangladesh": 1250.0, "Zimbabwe": 1250.0, "Ireland": 1250.0, "Afghanistan": 1250.0}
# the walk-forward benchmarks' settings. A side's first rating: START's, 1500 for another full member, `other` for the rest.
# Tests: tuned on decided Tests from 2008 to July 2022 (models/intl/backtest/elo.py); the sixteen folds of 2019 to 2026 were scored with K = 32, tuned to
# 2018 and frozen at each cut-off, which does no better (reports/cricket-sized-2026-12-29.md, the seventh round). ODIs: on decided ODIs from 2008 to
# 2018, and again to 2022 with the same answer (models/intl/backtest/odi.py).
SETTINGS = {"test": dict(K=28.0, H=120.0, decay=0.0, other=1500.0), "odi": dict(K=20.0, H=80.0, decay=0.0, other=750.0)}


def weight(key="test"):
    """The weight on Elo from the format's environment variable; 0 (off) when unset or empty."""
    w = float(os.environ.get(ENV[key]) or 0)
    if not 0 <= w <= 1:
        raise ValueError(f"{ENV[key]} must be between 0 and 1, not {w}")
    return w


def applies(key, a, b):
    """The matches the blend was tested on: every Test; ODIs with an associate side."""
    return key == "test" or not (a in FULL_MEMBERS and b in FULL_MEMBERS)


# %% ratings
def history(m, K, H, decay=0.0, other=1500.0):
    """Both sides' ratings before every match of m (the rows of elo.matches, by start date): two arrays, for A and for B.
    A result counts for a match only if its last day is before that match starts, as in models.intl.backtest.elo.run."""
    R, year = {}, None

    def rating(t):
        return R.setdefault(t, START.get(t, 1500.0 if t in FULL_MEMBERS else other))
    rows = list(m[["A", "B", "home", "sA", "date", "last_date"]].itertuples(index=False))
    out, wait = [], []
    for i, r in enumerate(rows):
        wait.sort()
        while wait and wait[0][0] < r.date:
            q = rows[wait.pop(0)[1]]
            if decay and year is not None and q.date.year != year:
                for t in R:
                    R[t] = 1500 + (R[t] - 1500) * (1 - decay)
            year = q.date.year
            ra, rb = rating(q.A), rating(q.B)
            x = 1.0 / (1.0 + 10 ** (-(ra + (H if q.home == q.A else 0.0) - rb) / 400.0))
            R[q.A], R[q.B] = ra + K * (q.sA - x), rb - K * (q.sA - x)
        out.append((rating(r.A), rating(r.B)))
        wait.append((r.last_date, i))
    a = np.array(out, float).reshape(-1, 2)
    return a[:, 0], a[:, 1]


def ratings(m, K, H, decay=0.0, other=1500.0):
    """Ratings once every result in m is known, applied in the order they became known (by last day, as
    models.intl.backtest.elo.run applies them). m: the rows of elo.matches (A, B, home, sA, date, last_date)."""
    R, year = {}, None

    def rating(t):
        return R.setdefault(t, START.get(t, 1500.0 if t in FULL_MEMBERS else other))

    for r in m.sort_values(["last_date", "date", "match_id"]).itertuples():
        if decay and year is not None and r.date.year != year:
            for t in R:
                R[t] = 1500 + (R[t] - 1500) * (1 - decay)
        year = r.date.year
        ra, rb = rating(r.A), rating(r.B)
        x = 1.0 / (1.0 + 10 ** (-(ra + (H if r.home == r.A else 0.0) - rb) / 400.0))
        R[r.A], R[r.B] = ra + K * (r.sA - x), rb - K * (r.sA - x)
    return R


def write(key="test", out=None, through=None):
    """elo.json in the export: ratings after every match in the processed data (which ends at the build's cut-off),
    or after every match starting on or before `through`."""
    from models.intl.backtest import elo
    fmt, t = FORMATS[key], SETTINGS[key]
    m = elo.matches(fmt.proc / "matches.parquet")
    if through:
        m = m[m["date"] <= through]
    doc = {"as_of": str(m["date"].max().date()), "K": t["K"], "H": t["H"], "decay": t["decay"],
           "note": f"Results-only Elo after every {'Test' if key == 'test' else 'ODI'} to as_of; the home side gets H points. Read by "
                   f"models/intl/elo_blend.py when {ENV[key]} is set.",
           "ratings": {k: round(v, 2) for k, v in sorted(ratings(m, **t).items())}, "counted": recent.counted(m)}
    if key == "odi":
        doc["other"] = t["other"]          # the rating of an associate with no ODI yet
    p = out or fmt.export / "elo.json"
    p.write_text(json.dumps(doc, indent=1))
    print(f"{key}: {p.name}, {len(doc['ratings'])} sides, results to {doc['as_of']}")
    return doc


def load(key="test"):
    p = FORMATS[key].export / "elo.json"
    return json.loads(p.read_text()) if p.exists() else None


def is_current(key="test"):
    """True if elo.json holds the ratings after the last match in the processed data, with this module's settings. File
    times cannot tell: the export is tracked, so a checkout makes it newer than the data."""
    doc = load(key)
    last = pd.read_parquet(FORMATS[key].proc / "matches.parquet", columns=["date"])["date"].max()
    return bool(doc) and "counted" in doc and doc.get("as_of") == str(last.date()) and all(doc[k] == SETTINGS[key][k] for k in ("K", "H", "decay"))


# %% the blend
def first(elo, t):
    """The rating of a side the data holds no match of: in ODIs what `ratings` would start it at (Cricsheet has none of Afghanistan's), in Tests none."""
    return START.get(t, elo["other"]) if "other" in elo else None


def elo_p(elo, a, b, home):
    """Elo's chance that a beats b given a result, or None if either side has no rating. home: "A", "B" or None."""
    ra, rb = (elo["ratings"].get(t, first(elo, t)) for t in (a, b))
    if ra is None or rb is None:
        return None
    h = elo["H"] if home == "A" else (-elo["H"] if home == "B" else 0.0)
    return 1.0 / (1.0 + 10 ** (-(ra + h - rb) / 400.0))


def catch_up(doc, games):
    """elo.json's content once the results of `games` count too: dicts with id, date, A, B, home ("A", "B" or None) and sA, what A took
    from it, oldest first. A game without a result changes nothing, nor does one with a side that `ratings` would not know either."""
    out = dict(doc, ratings=dict(doc["ratings"]), since=[])
    R = out["ratings"]
    for g in games:
        x = elo_p(out, g["A"], g["B"], g["home"])
        if g["sA"] is None or x is None:
            continue
        for t, step in ((g["A"], g["sA"] - x), (g["B"], x - g["sA"])):
            R[t] = round(R.get(t, first(doc, t)) + doc["K"] * step, 2)
        out["since"].append(g)
        out["as_of"] = max(out["as_of"], g["date"])
    return out


def for_page(elo, key, w):
    """What the workbook's Match sheet needs to blend its own prices as the schedule's are (docs/models/cricket/app.js, CK.blend).
    not_between: two of these sides meeting are left alone (`applies`)."""
    out = {**{k: elo[k] for k in ("as_of", "H", "ratings", "other") if k in elo}, "weight": w}
    return out if key == "test" else dict(out, not_between=sorted(FULL_MEMBERS))


def apply(proj, a, b, home, elo, w):
    """Blend proj's p_A and p_B with Elo in place; keeps the simulator's under proj["elo_blend"]. No change when w
    is 0, a side has no rating or the simulator gives a side no chance."""
    pa, pb = proj.get("p_A"), proj.get("p_B")
    e = elo_p(elo, a, b, home) if elo and w else None
    if e is None or not pa or not pb:
        return proj
    lo = lambda p: math.log(p / (1 - p))
    t = 1.0 / (1.0 + math.exp(-((1 - w) * lo(pa / (pa + pb)) + w * lo(e))))
    proj["elo_blend"] = {"weight": w, "elo_p_A": round(e, 4), "as_of": elo.get("as_of"),
                         "simulator": {"p_A": pa, "p_B": pb}}
    proj["p_A"], proj["p_B"] = (pa + pb) * t, (pa + pb) * (1 - t)
    return proj


# %% run
if __name__ == "__main__":
    a = sys.argv[1:]
    for k in [x for x in a if x in SETTINGS] or list(SETTINGS):
        write(k, through=a[a.index("--through") + 1] if "--through" in a else None)
