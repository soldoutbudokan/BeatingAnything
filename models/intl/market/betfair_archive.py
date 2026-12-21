"""Betfair's historical data for cricket: read the downloaded files, normalise, key to Cricsheet.

    python -m models.intl.market.betfair_archive PATH [PATH ...]
        writes data/processed/intl/betfair_archive/{test,odi,ipl}.csv.gz (+ unmatched_*.csv)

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
  IPL     two franchises: each side's share of the two prices, table layout of models/ipl/market/prices.py (a match is
          keyed later, on the two sides and the start date in India)

Then, for Tests:

    python -m models.intl.market.score adopted:lofo16 adopted:lofo16_elo \\
        --prices data/processed/intl/betfair_archive/test.csv.gz          (with BACKTEST_FOLDS=ext)

models/intl/backtest/odi.py report and models/ipl/market/walkforward_score.py take the other two tables as an extra
price file.

Betfair licenses the files to the account that downloads them, so neither they nor these tables are tracked.
Tested on made-up cricket files and on the message structure of one real Basic file (a 2017 horse race, from the test
data of the betfairlightweight package): not yet run on a real cricket file.
"""
# %% imports
import bz2
import io
import json
import re
import sys
import tarfile
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl.config import ROOT
from models.intl.market import collect as c
from models.intl.market import odi, prices
from models.ipl.market import prices as ipl_prices

OUT = ROOT / "data" / "processed" / "intl" / "betfair_archive"
CRICKET = "4"            # Betfair's event type id
DRAW = "the draw"
WOMEN = re.compile(r"\b(women|w|wpl)\b", re.I)    # the WPL's sides share the IPL's names
GONE = {"gujarat lions": "Gujarat Lions", "rising pune": "Rising Pune Supergiant"}    # the 2016-17 sides, not in prices.NAMES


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
def franchise(name):
    """The current name of the one IPL franchise in `name`, or None."""
    hit = ipl_prices.team_in(name) or [v for k, v in GONE.items() if k in name.lower()]
    return hit[0] if len(hit) == 1 and not WOMEN.search(name) else None


def wanted(d):
    """How to name the sides of a cricket Match Odds market, from its definition: collect.nation for two senior men's
    Test nations, franchise for two IPL sides, None for any other market."""
    if str(d.get("eventTypeId")) != CRICKET or d.get("marketType") != "MATCH_ODDS":
        return None
    event = d.get("eventName") or ""
    names = [r.get("name") or "" for r in d.get("runners", [])]
    sides = [n for n in names if n.strip().lower() != DRAW]
    if len(sides) != 2:
        return None
    for name, ok in ((c.nation, not c.NOT_SENIOR.search(event)), (franchise, len(names) == 2 and not WOMEN.search(event))):
        a, b = name(sides[0]), name(sides[1])
        if ok and a and b and a != b:
            return name
    return None


def read(data):
    """One market file -> the dict prices.price reads, or None if the market is not wanted or never traded before
    play. Extra keys: ipl, inplay (when it turned in-play), settled, won (the side paid, "draw" or None)."""
    pre = last = mid = name = None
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
                    if last is None:
                        name = wanted(d)
                        if name is None:
                            return None     # the first message defines the market: other markets stop here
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
    won = None if len(paid) != 1 else "draw" if paid[0].lower() == DRAW else name(paid[0])
    stamp = lambda ms: pd.NaT if ms is None else pd.Timestamp(ms, unit="ms", tz="UTC")
    return dict(source="betfair", market_id=str(mid), a=name(names[a]), b=name(names[b]), start=pd.Timestamp(pre["marketTime"]),
                ipl=name is franchise, structure="three_binary" if draw else "two_way_half", legs=legs, volume_total=np.nan, volume_unit=None,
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


def ipl_table(ms):
    """IPL markets at pre_news and post_toss: one row per side, its share of the two last traded prices."""
    frames = []
    for m in ms:
        a, b = (m["legs"][k].drop_duplicates("ts", keep="last").set_index("ts")["price"] for k in "ab")
        idx = a.index.union(b.index)
        a, b = a.reindex(idx, method="ffill"), b.reindex(idx, method="ffill")
        p = (a / (a + b)).dropna()
        for side, px in ((m["a"], p), (m["b"], 1 - p)):
            frames.append(pd.DataFrame({"source": m["source"], "market_id": m["market_id"], "team": side, "teams": f"{m['a']}|{m['b']}",
                                        "ts": p.index, "price": px.to_numpy(), "start": m["start"], "spread": np.nan}))
    return ipl_prices.state_prices(pd.concat(frames, ignore_index=True)) if frames else pd.DataFrame(columns=ipl_prices.STATE_COLS)


def tables(ms, test_fx=None, odi_fx=None, starts=None):
    """{"test": (prices, unmatched), "odi": (prices, unmatched), "ipl": (prices, None)} from the read markets. An
    international listed twice keeps the market with the freshest price at each state."""
    three = [m for m in ms if m["structure"] == "three_binary"]
    two = [m for m in ms if m["structure"] == "two_way_half" and not m["ipl"]]
    t, u = prices.normalise(three, prices.fixtures() if test_fx is None else test_fx, starts)
    t = t.sort_values(["start", "match_id", "state", "age_min"]).drop_duplicates(["match_id", "source", "state"]).reset_index(drop=True)
    return {"test": (t, u), "odi": odi.table(two, odi.fixtures() if odi_fx is None else odi_fx, starts),
            "ipl": (ipl_table([m for m in ms if m["ipl"]]), None)}


# %% run
def main(argv=None):
    paths = sys.argv[1:] if argv is None else argv
    if not paths:
        print(__doc__)
        return 2
    ms, n = markets(paths)
    print(f"{n['files']} files: {len(ms)} Match Odds markets (men's internationals and IPL), {n['other']} others, {n['unreadable']} unreadable")
    OUT.mkdir(parents=True, exist_ok=True)
    fx = {"test": prices.fixtures(), "odi": odi.fixtures()}
    for fmt, (t, u) in tables(ms, fx["test"], fx["odi"]).items():
        t.to_csv(OUT / f"{fmt}.csv.gz", index=False, float_format="%.5f")
        span = f", {t['start'].min():%Y-%m-%d} to {t['start'].max():%Y-%m-%d}" if len(t) else ""
        if u is None:
            print(f"{fmt}: {t['market_id'].nunique()} matches priced{span}; rows by state {t['state'].value_counts().to_dict()}")
            continue
        u.to_csv(OUT / f"unmatched_{fmt}.csv", index=False)
        print(f"{fmt}: {t['match_id'].nunique()} matches priced{span}; rows by state {t['state'].value_counts().to_dict()}; {len(u)} markets unmatched")
        if len(t):
            bad = disagree(t, ms, fx[fmt])
            print(f"  paid side differs from Cricsheet's result on {len(bad)}" + ("\n" + bad.to_string(index=False) if len(bad) else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
