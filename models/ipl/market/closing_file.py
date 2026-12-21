"""Check a file of IPL closing odds against Cricsheet results and against the prices captured here.

The file checked on 20 December 2026 is a third-party scrape of OddsPortal (github.com/reactiv/delphi,
cricket/data/odds/oddsportal_cricket.csv). That repository has no licence, so the file is not copied into this one:
pass its path. Columns read: date, team1, team2, odds1, odds2 (decimal closing odds of each side).

    python -m models.ipl.market.closing_file ODDS_CSV [--cricsheet PATH_TO_ipl_male_json.zip]

Prints how many rows key to a Cricsheet match, how the closing line scores against a coin by era, and how far it
sits from the captured prices (data/markets/ipl/prices.csv.gz) on the matches both hold. Results are in
reports/cricket-odds-sources-2026-12-20.md.
"""
# %% imports
import argparse
import json
import urllib.request
import zipfile

import numpy as np
import pandas as pd

from models.ipl.config import RAW, ROOT

ZIP = RAW / "ipl_male_json.zip"
ZIP_URL = "https://cricsheet.org/downloads/ipl_male_json.zip"
PRICES = ROOT / "data" / "markets" / "ipl" / "prices.csv.gz"
MAX_MARGIN = 0.12     # odds whose margin is below 0 or above this are a typo or one stale side, not a price
DAYS = 2              # a row keys to the same two sides' match within this many days
ERAS = ((2010, 2014), (2015, 2019), (2020, 2022), (2023, 2025))
ALIAS = {"Delhi Daredevils": "Delhi Capitals", "Kings XI Punjab": "Punjab Kings",
         "Royal Challengers Bangalore": "Royal Challengers Bengaluru", "Rising Pune Supergiants": "Rising Pune Supergiant",
         "Pune Warriors India": "Pune Warriors", "Deccan Chargers Hyderabad": "Deccan Chargers",
         "Kings Punjab": "Punjab Kings", "Punjab": "Punjab Kings", "Delhi": "Delhi Capitals",
         "Bangalore": "Royal Challengers Bengaluru"}


def canon(name):
    s = str(name).strip()
    return ALIAS.get(s, s)


# %% Cricsheet
def matches(path=ZIP):
    """One row per match in Cricsheet's IPL zip (downloaded if missing): match_id, date, team1, team2, winner."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(ZIP_URL, path)
    rows = []
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            if n.endswith(".json"):
                info = json.loads(z.read(n))["info"]
                out = info.get("outcome", {})
                rows.append(dict(match_id=n[:-5], date=info["dates"][0], team1=info["teams"][0], team2=info["teams"][1],
                                 winner=out.get("winner"), result=out.get("result"), method=out.get("method")))
    return pd.DataFrame(rows).sort_values(["date", "match_id"]).reset_index(drop=True)


# %% key
def key(odds, m, days=DAYS):
    """Each dated odds row to the Cricsheet match of the same two sides nearest its date, within `days`, each match
    used once, in file order. Returns (keyed rows with match_id, cs_date, winner, margin and p1, the margin-free
    chance of team1; dated rows, with `keyed`)."""
    o, m = odds.copy(), m.copy()
    for d in (o, m):
        d["t1"], d["t2"] = d["team1"].map(canon), d["team2"].map(canon)
        d["pair"] = [frozenset(x) for x in zip(d["t1"], d["t2"])]
    o["d"] = pd.to_datetime(o["date"], errors="coerce")
    m["d"] = pd.to_datetime(m["date"])
    o = o.dropna(subset=["d"]).reset_index(drop=True)
    used, hit = set(), []
    for r in o.itertuples():
        c = m[(m["pair"] == r.pair) & ((m["d"] - r.d).abs() <= pd.Timedelta(days=days)) & ~m["match_id"].isin(used)]
        if not len(c):
            hit.append(None)
            continue
        j = (c["d"] - r.d).abs().idxmin()
        used.add(m.at[j, "match_id"])
        hit.append(j)
    o["j"] = hit
    o["keyed"] = o["j"].notna()
    k = o[o["keyed"]].astype({"j": int})
    k = k.join(m[["match_id", "d", "winner"]].rename(columns={"d": "cs_date"}), on="j").drop(columns=["j", "pair"])
    k["winner"] = k["winner"].map(lambda s: canon(s) if isinstance(s, str) else s)
    i1, i2 = 1 / k["odds1"], 1 / k["odds2"]
    k["margin"], k["p1"] = i1 + i2 - 1, i1 / (i1 + i2)
    return k.reset_index(drop=True), o.drop(columns=["j", "pair"])


def usable(k, max_margin=MAX_MARGIN):
    """Rows with a sane margin, both odds above 1 and a winner that is one of the two sides (a tie settled by a
    super over has no winner in Cricsheet and is left out)."""
    ok = k["margin"].between(0, max_margin) & (k["odds1"] > 1) & (k["odds2"] > 1)
    return k[ok & ((k["winner"] == k["t1"]) | (k["winner"] == k["t2"]))].copy()


# %% score
def score(k, eras=ERAS, n_boot=4000, seed=0):
    """Log loss of the closing line on decided matches, all seasons and by era, against a coin (bootstrap interval
    over matches), with the favourite's mean price and how often it won."""
    rng = np.random.default_rng(seed)
    y = (k["winner"] == k["t1"]).astype(float)
    k = k.assign(y=y, ll=-(y * np.log(k["p1"]) + (1 - y) * np.log(1 - k["p1"])), year=k["cs_date"].dt.year)
    rows = []
    for name, x in [("all", k)] + [(f"{a}-{b}", k[k["year"].between(a, b)]) for a, b in eras]:
        if not len(x):
            continue
        d = (x["ll"] - np.log(2)).to_numpy()
        b = np.array([d[rng.integers(0, len(d), len(d))].mean() for _ in range(n_boot)])
        fav = np.maximum(x["p1"], 1 - x["p1"])
        rows.append(dict(seasons=name, matches=len(x), log_loss=x["ll"].mean(), minus_coin=d.mean(),
                         lo=np.quantile(b, .025), hi=np.quantile(b, .975), favourite_priced=fav.mean(),
                         favourite_won=np.where(x["p1"] >= .5, x["y"], 1 - x["y"]).mean()))
    return pd.DataFrame(rows)


def against_captured(k, prices=None):
    """The file's chance of team1 against each captured source and state on the same match (same two sides, start
    on the file's date in India): matches, median absolute difference and correlation."""
    p = pd.read_csv(PRICES) if prices is None else prices.copy()
    p["d"] = pd.to_datetime(p["start"], utc=True).dt.tz_convert("Asia/Kolkata").dt.tz_localize(None).dt.normalize()
    p["team"], p["opponent"] = p["team"].map(canon), p["opponent"].map(canon)
    j = k[["d", "t1", "t2", "p1"]].merge(p, left_on=["d", "t1", "t2"], right_on=["d", "team", "opponent"])
    j["diff"] = j["p1"] - j["price"]
    g = j.groupby(["source", "state"])
    return pd.DataFrame({"matches": g.size(), "median_abs": g["diff"].apply(lambda v: v.abs().median()),
                         "corr": g.apply(lambda x: np.corrcoef(x["p1"], x["price"])[0, 1] if len(x) > 2 else np.nan,
                                         include_groups=False)}).reset_index()


# %% run
def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m models.ipl.market.closing_file")
    ap.add_argument("odds")
    ap.add_argument("--cricsheet", default=str(ZIP))
    a = ap.parse_args(argv)
    from pathlib import Path
    odds = pd.read_csv(a.odds)
    m = matches(Path(a.cricsheet))
    k, dated = key(odds, m)
    off = (k["d"] - k["cs_date"]).dt.days
    print(f"{len(odds)} rows, {len(dated)} dated; keyed {len(k)} ({int((off == 0).sum())} on the same day); "
          f"unkeyed by year: {dated[~dated['keyed']].groupby(dated['d'].dt.year).size().to_dict()}")
    ok = usable(k)
    bad = int((~k["margin"].between(0, MAX_MARGIN)).sum())
    print(f"margin outside 0-{MAX_MARGIN:.0%}: {bad} rows; decided and usable: {len(ok)}")
    print(score(ok).round(4).to_string(index=False))
    print(against_captured(k).round(4).to_string(index=False))
    return k, ok


if __name__ == "__main__":
    main()
