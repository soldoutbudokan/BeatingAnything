"""Optional step for the published Test projections: blend the simulator's two-way price with results-only Elo.

Declared in reports/cricket-test-books-declaration-2026-12-20.md and scored in
reports/cricket-test-books-2026-12-20.md. Two-way log-odds = (1 - w) x the simulator's + w x Elo's; the draw (and
tie) chance stays the simulator's and the two sides share the rest in the blended proportion. Elo's ratings are
frozen at the published model's data cut-off, so both use the same results; w = 0.5 is what was tested.

Off unless INTL_TEST_ELO_BLEND is set to the weight on Elo; the scheduled refresh
(.github/workflows/cricket-schedule.yml) sets 0.5. The ratings are read from docs/models/test/data/elo.json, which
the Test build writes:

    python -m models.intl.elo_blend [--through YYYY-MM-DD]   (elo.json from the processed Test matches; --through
                                                             stops at the published model's data cut-off)
"""
# %% imports
import json
import math
import os
import sys

from models.intl.config import FORMATS

ENV = "INTL_TEST_ELO_BLEND"
# the walk-forward benchmark's settings: tuned on decided Tests from 2008 to July 2022 (models/intl/backtest/elo.py)
K, H, DECAY = 28.0, 120.0, 0.0
START = {"Bangladesh": 1250.0, "Zimbabwe": 1250.0, "Ireland": 1250.0, "Afghanistan": 1250.0}


def weight():
    """The weight on Elo: INTL_TEST_ELO_BLEND, 0 (off) when unset or empty."""
    w = float(os.environ.get(ENV) or 0)
    if not 0 <= w <= 1:
        raise ValueError(f"{ENV} must be between 0 and 1, not {w}")
    return w


# %% ratings
def ratings(m, K=K, H=H, decay=DECAY):
    """Ratings once every result in m is known, applied in the order they became known (by last day, as
    models.intl.backtest.elo.run applies them). m: the rows of elo.matches (A, B, home, sA, date, last_date)."""
    R, year = {}, None

    def rating(t):
        return R.setdefault(t, START.get(t, 1500.0))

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
    """elo.json in the export: ratings after every Test in the processed data (which ends at the build's cut-off),
    or after every Test starting on or before `through`."""
    from models.intl.backtest import elo
    fmt = FORMATS[key]
    m = elo.matches(fmt.proc / "matches.parquet")
    if through:
        m = m[m["date"] <= through]
    doc = {"as_of": str(m["date"].max().date()), "K": K, "H": H, "decay": DECAY,
           "note": "Results-only Elo after every Test to as_of; the home side gets H points. Read by "
                   "models/intl/elo_blend.py when INTL_TEST_ELO_BLEND is set.",
           "ratings": {t: round(v, 2) for t, v in sorted(ratings(m).items())}}
    p = out or fmt.export / "elo.json"
    p.write_text(json.dumps(doc, indent=1))
    print(f"{p.name}: {len(doc['ratings'])} sides, results to {doc['as_of']}")
    return doc


def load(key="test"):
    p = FORMATS[key].export / "elo.json"
    return json.loads(p.read_text()) if p.exists() else None


# %% the blend
def elo_p(elo, a, b, home):
    """Elo's chance that a beats b given a result, or None if either side has no rating. home: "A", "B" or None."""
    R = elo["ratings"]
    if a not in R or b not in R:
        return None
    h = elo["H"] if home == "A" else (-elo["H"] if home == "B" else 0.0)
    return 1.0 / (1.0 + 10 ** (-(R[a] + h - R[b]) / 400.0))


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
    write(through=a[a.index("--through") + 1] if "--through" in a else None)
