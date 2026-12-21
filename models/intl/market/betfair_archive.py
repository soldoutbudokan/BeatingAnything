"""Betfair's historical data for cricket: read the downloaded files, normalise, key to Cricsheet.

    python -m models.intl.market.betfair_archive PATH [PATH ...]
        writes data/processed/intl/betfair_archive/{test,odi}.csv.gz (+ unmatched_*.csv)

The files come from historicdata.betfair.com with a Betfair login: sport Cricket, plan Basic (free), any date range
(Betfair says nearly all markets since 2016), market type Match Odds if the filter offers it. PATH is what the site
gives: data.tar, a folder of .bz2 files, or single .bz2 files. Nothing is unpacked to disk. data/raw/markets/betfair/
is a place for it that git ignores.

A file is one market: JSON lines of Betfair's stream format. `marketDefinition` carries the sides, the scheduled
start and the moment the market turns in-play; `rc` carries last traded prices, one a minute at most on the Basic
plan. A price here is 1 / last traded price. Trades from the moment the market turned in-play are dropped, whatever
the scheduled start says.

  Tests   three runners (both sides and The Draw): structure three_binary, table layout of prices.py
  ODIs    two runners; a tie pays half: structure two_way_half, table layout of odi.py. T20Is look the same in the
          files; they match no Cricsheet ODI and end up in the unmatched list

Then, for Tests:

    python -m models.intl.market.score adopted:lofo16 adopted:lofo16_elo \\
        --prices data/processed/intl/betfair_archive/test.csv.gz          (with BACKTEST_FOLDS=ext)

Betfair licenses the files to the account that downloads them, so neither they nor these tables are tracked.
Tested on made-up cricket files and on the message structure of one real Basic file (a 2017 horse race, from the test
data of the betfairlightweight package): not yet run on a real cricket file.
"""
# %% imports
import bz2
import io
import json
import sys
import tarfile
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl.config import ROOT
from models.intl.market import collect as c
from models.intl.market import odi, prices

OUT = ROOT / "data" / "processed" / "intl" / "betfair_archive"
CRICKET = "4"            # Betfair's event type id
DRAW = "the draw"


# %% files
def files(path):
    """(name, compressed bytes) of every .bz2 market file under a folder, in a tar, or the file itself."""
    path = Path(path)
    if path.is_dir():
        for p in sorted(path.rglob("*")):
            if p.is_file() and p.suffix in (".bz2", ".tar"):
                yield from files(p)
    elif path.suffix == ".bz2" and not path.name.endswith(".tar.bz2"):
        yield path.name, path.read_bytes()
    else:
        with tarfile.open(path, "r|*") as tar:      # read as a stream: members are never written out
            for m in tar:
                if m.isfile() and m.name.endswith(".bz2"):
                    yield m.name, tar.extractfile(m).read()


# %% one market
def wanted(d):
    """A cricket Match Odds market between two senior men's Test nations, from its definition."""
    if str(d.get("eventTypeId")) != CRICKET or d.get("marketType") != "MATCH_ODDS":
        return False
    names = [r.get("name") or "" for r in d.get("runners", [])]
    sides = [c.nation(n) for n in names if n.strip().lower() != DRAW]
    return len(sides) == 2 and all(sides) and sides[0] != sides[1] and not c.NOT_SENIOR.search(d.get("eventName") or "")


def read(data):
    """One market file -> the dict prices.price reads, or None if the market is not wanted or never traded before
    play. Extra keys: inplay (when it turned in-play), settled, won (the side paid, "draw" or None)."""
    pre = last = mid = None
    inplay, settled, ticks = None, None, {}
    with bz2.BZ2File(io.BytesIO(data)) as fh:
        for line in fh:
            if not line.strip():
                continue
            msg = json.loads(line)
            t = int(msg["pt"])
            for mc in msg.get("mc") or []:
                d = mc.get("marketDefinition")
                if d:
                    if last is None and not wanted(d):
                        return None         # the first message defines the market: other markets stop here
                    last, mid = d, mc.get("id")
                    if d.get("inPlay") and inplay is None:
                        inplay = t
                    if inplay is None:
                        pre = d
                    if d.get("status") == "CLOSED" and settled is None:
                        settled = t
                if inplay is None:
                    for r in mc.get("rc") or []:
                        if r.get("ltp"):
                            ticks.setdefault(r["id"], []).append((t, 1 / float(r["ltp"])))
    if pre is None:
        return None
    runners = sorted(pre["runners"], key=lambda r: r.get("sortPriority", 0))
    names = {r["id"]: r["name"].strip() for r in runners}
    draw = [i for i, n in names.items() if n.lower() == DRAW]
    a, b = [i for i in names if i not in draw]
    frame = lambda i: pd.DataFrame({"ts": pd.to_datetime([x[0] for x in ticks[i]], unit="ms", utc=True), "price": [x[1] for x in ticks[i]],
                                    "spread": np.nan, "volume": np.nan})
    legs = {k: frame(i) for k, i in zip("abd", [a, b] + draw[:1]) if i in ticks}
    if len(legs) < 2 + len(draw):
        return None
    paid = [names[r["id"]] for r in last["runners"] if r.get("status") == "WINNER" and r["id"] in names]
    won = None if len(paid) != 1 else "draw" if paid[0].lower() == DRAW else c.nation(paid[0])
    stamp = lambda ms: pd.NaT if ms is None else pd.Timestamp(ms, unit="ms", tz="UTC")
    return dict(source="betfair", market_id=str(mid), a=c.nation(names[a]), b=c.nation(names[b]), start=pd.Timestamp(pre["marketTime"]),
                structure="three_binary" if draw else "two_way_half", legs=legs, volume_total=np.nan, volume_unit=None,
                inplay=stamp(inplay), settled=stamp(settled), won=won)


def markets(paths):
    """(markets, counts) over every file of every path. A file that does not parse is counted and skipped."""
    out, n = [], dict(files=0, unreadable=0, other=0)
    for path in paths:
        for name, data in files(path):
            n["files"] += 1
            try:
                m = read(data)
            except (OSError, EOFError, ValueError, KeyError, TypeError) as e:
                n["unreadable"] += 1
                print(f"skipped {name}: {type(e).__name__} {str(e)[:100]}", file=sys.stderr)
                continue
            if m is None:
                n["other"] += 1
            else:
                out.append(m)
    return out, n


# %% tables
def disagree(t, ms, fx):
    """Keyed markets whose paid side is not Cricsheet's result: a wrong key shows up here."""
    won = {m["market_id"]: m["won"] for m in ms}
    k = t.drop_duplicates(["match_id", "market_id"]).merge(fx[["match_id", "winner", "result"]], on="match_id")
    k["paid"] = k["market_id"].map(won)
    real = np.where(k["result"] == "win", k["winner"], np.where(k["result"] == "draw", "draw", None))
    k["result_is"] = real
    k = k[k["paid"].notna() & pd.notna(real)]
    return k[k["paid"] != k["result_is"]][["match_id", "market_id", "team1", "team2", "paid", "result_is"]]


def tables(ms, test_fx=None, odi_fx=None, starts=None):
    """{"test": (prices, unmatched), "odi": (prices, unmatched)} from the read markets. A match listed twice keeps the
    market with the freshest price at each state."""
    three = [m for m in ms if m["structure"] == "three_binary"]
    two = [m for m in ms if m["structure"] == "two_way_half"]
    t, u = prices.normalise(three, prices.fixtures() if test_fx is None else test_fx, starts)
    t = t.sort_values(["start", "match_id", "state", "age_min"]).drop_duplicates(["match_id", "source", "state"]).reset_index(drop=True)
    return {"test": (t, u), "odi": odi.table(two, odi.fixtures() if odi_fx is None else odi_fx, starts)}


# %% run
def main(argv=None):
    paths = sys.argv[1:] if argv is None else argv
    if not paths:
        print(__doc__)
        return 2
    ms, n = markets(paths)
    print(f"{n['files']} files: {len(ms)} men's international Match Odds markets, {n['other']} others, {n['unreadable']} unreadable")
    OUT.mkdir(parents=True, exist_ok=True)
    fx = {"test": prices.fixtures(), "odi": odi.fixtures()}
    for fmt, (t, u) in tables(ms, fx["test"], fx["odi"]).items():
        t.to_csv(OUT / f"{fmt}.csv.gz", index=False, float_format="%.5f")
        u.to_csv(OUT / f"unmatched_{fmt}.csv", index=False)
        span = f", {t['start'].min():%Y-%m-%d} to {t['start'].max():%Y-%m-%d}" if len(t) else ""
        print(f"{fmt}: {t['match_id'].nunique()} matches priced{span}; rows by state {t['state'].value_counts().to_dict()}; {len(u)} markets unmatched")
        if len(t):
            bad = disagree(t, ms, fx[fmt])
            print(f"  paid side differs from Cricsheet's result on {len(bad)}" + ("\n" + bad.to_string(index=False) if len(bad) else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
