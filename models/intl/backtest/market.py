"""Interface for pre-match market prices (built by the market stream under models/intl/market/).

The harness reads a long table, one row per match, source and outcome:

    match_id   str    cricsheet match id
    source     str    e.g. "pinnacle", "betfair", "kalshi", "polymarket"
    team       str    cricsheet team name of the outcome, or "draw"
    p          float  no-vig pre-match probability of that outcome
    as_of      datetime, optional: when the price was taken; must be before the match's start date

Two outcomes per match (the two teams) is a two-way price; with a "draw" row it is three-way. Any parquet or csv
with these columns works: pass its path to the report command with --market. The market stream's own table
(models.intl.market.prices: data/markets/test/prices.csv.gz, one row per match, source and state with
p_team1 / p_team2 / p_draw) is converted on load, keeping one information state ("close" unless told otherwise).
"""
# %% imports
from pathlib import Path

import numpy as np
import pandas as pd

COLUMNS = ("match_id", "source", "team", "p")


# %% load and shape
def from_prices(t, state="close"):
    """Long table from the market stream's wide one (p_team1, p_team2, p_draw oriented to cricsheet team1)."""
    t = t[t["state"] == state] if "state" in t else t
    two = t["p_draw"].isna() if "p_draw" in t else pd.Series(True, index=t.index)
    pa = np.where(two, t.get("p_team1_two_way", t["p_team1"]), t["p_team1"])
    pb = np.where(two, 1 - pa, t["p_team2"])
    base = dict(match_id=t["match_id"].astype(str).to_numpy(), source=t["source"].to_numpy(),
                as_of=pd.to_datetime(t["price_ts"], utc=True, format="ISO8601").to_numpy() if "price_ts" in t else pd.NaT)
    parts = [pd.DataFrame(dict(base, team=t["team1"].to_numpy(), p=pa)), pd.DataFrame(dict(base, team=t["team2"].to_numpy(), p=pb))]
    if "p_draw" in t:
        parts.append(pd.DataFrame(dict(base, team="draw", p=t["p_draw"].to_numpy())))
    out = pd.concat(parts, ignore_index=True)
    return out[out["p"].notna()].reset_index(drop=True)


def load(path, state="close"):
    path = Path(path)
    t = pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path)
    if "p_team1" in t and "team" not in t:
        t = from_prices(t, state)
    missing = [c for c in COLUMNS if c not in t]
    if missing:
        raise ValueError(f"market table {path} lacks columns {missing}")
    t["match_id"] = t["match_id"].astype(str)
    if not t["p"].between(0, 1).all():
        raise ValueError("market probabilities must be in [0, 1]")
    return t


def wide(t, matches):
    """Per match and source: mkt_<source>_A, _B, _draw (NaN when not quoted), A/B as in the harness's match
    rows (home side A). Prices taken on or after the start date are refused (no look-ahead)."""
    m = matches[["match_id", "date", "A", "B"]].copy()
    m["match_id"] = m["match_id"].astype(str)
    t = t.merge(m, on="match_id", how="inner")
    if "as_of" in t:
        ts = pd.to_datetime(t["as_of"], utc=True, format="mixed").dt.tz_localize(None)
        late = ts.notna() & (ts.dt.normalize() > t["date"])
        if late.any():
            raise ValueError(f"{int(late.sum())} market prices are dated after the match's start day")
    t["side"] = np.where(t["team"] == t["A"], "A", np.where(t["team"] == t["B"], "B", np.where(t["team"] == "draw", "draw", None)))
    bad = t["side"].isna()
    if bad.any():
        raise ValueError(f"market rows whose team is neither side nor 'draw': {t.loc[bad, ['match_id', 'team']].head().to_dict('records')}")
    w = t.pivot_table(index="match_id", columns=["source", "side"], values="p", aggfunc="last")
    w.columns = [f"mkt_{s}_{k}" for s, k in w.columns]
    return w.reset_index()


def sources(w):
    return sorted({c.split("_", 1)[1].rsplit("_", 1)[0] for c in w.columns if c.startswith("mkt_")})
