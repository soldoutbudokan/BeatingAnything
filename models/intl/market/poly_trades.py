"""Polymarket's own trade records: a pre-match price for Tests, ODIs and IPL 2025 that does not get coarser with age.

    python -m models.intl.market.poly_trades fetch      list closed events, save each result market's trades (about 5 minutes)
    python -m models.intl.market.poly_trades table      write data/markets/poly_trades/{trades,prices}.csv.gz and unmatched.csv
    python -m models.intl.market.poly_trades check      against the other sources in data/markets/{test,odi}/prices.csv.gz

Why: Polymarket's price history (/v2/prices-history, read by collect.py, odi.py and models/ipl/market) keeps five-minute
buckets for about two months and three-hour or twelve-hour ones after that, so for older matches it has no price near the
start. Its trade feed (/v2/trades) keeps every fill to the second for three years. The earliest match here is an ODI of August
2024, which leaves the feed in August 2027; the three Tests of 2022 in the sources report were already past it.

What a row of prices.csv.gz is: one match at one state (STATES, the names of odi.py). A market's price there is the mean of
its latest trades, weighted by dollars, going back until they add up to MIN_USD, so that a one-dollar trade does not set it.
  p_team1      the chance of `team1`, 1 - price where the trade was in the other side. In a two-sided market a tie, a no
               result or (one Test structure) a draw pays both sides half, as in odi.py
  p_draw       Tests with three Yes/No markets only; then the three prices are divided by their sum (`overround` + 1), and
               a sum further than MAX_SUM_GAP from 1 is three prices of different times, not a price: no row
  age_min      minutes since the latest trade; for a Test, since that of the stalest of the three. Older than MAX_AGE: no row
  after_toss   on post_toss rows, whether every market traded after the toss, 30 minutes before the start. Where it is False
               the price is a pre-toss one
  oldest_min   minutes since the oldest trade the price is made of. On a post_toss row above 20, some of its dollars are from
               before the toss even where after_toss is True
  n_hour, usd  trades in the last hour; dollars paid from the market's opening to the state
A trade is at the bid or the offer, not between them, so a price can be off by half a spread either way.

A market is keyed to ESPN's fixture (its id is Cricsheet's) by the two sides and a start within a day, or takes the match
the tracked Test and ODI tables already gave it. `start` is ESPN's, or the market's own where that is up to TOSS_LISTED
earlier (a listing at the toss) or ESPN has none. Polymarket's can be hours out: four late for Rajasthan v Punjab of 18 May
2025, five early for Sri Lanka v England of January 2026, a day early for a postponed match.
Two markets on one match: the one with more dollars before the start is kept.

Trades are kept without the wallets that made them. Only those before the start are tracked (data/markets/poly_trades).
"""
# %% imports
import gzip
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from models.intl.market import collect as c
from models.intl.market import odi as o
from models.intl.market import starts as st
from models.ipl.market import closing_file
from models.ipl.market.prices import team_in
from models.ipl.team import TEAM_ALIASES

TRADES = "https://data-api.polymarket.com/v2/trades"
RAW = c.ROOT / "data" / "raw" / "markets" / "poly_trades"
OUT = c.ROOT / "data" / "markets" / "poly_trades"
STATES = {"h24": timedelta(hours=-24), "pre_news": timedelta(hours=-3), "post_toss": timedelta(minutes=-10)}
MAX_AGE = 360          # minutes: when the latest trade is older than this there is no price
MIN_USD = 25.0         # dollars of trades behind a market's price
MAX_SUM_GAP = 0.05     # three Yes/No prices may sum to this much more or less than 1
TOSS_BEFORE = timedelta(minutes=30)        # the toss before the start
TOSS_LISTED = timedelta(minutes=60)        # a market's start this much before ESPN's is a listing at the toss
WINDOW = timedelta(hours=24)       # between the market's start and ESPN's for one fixture
IPL_2025 = ("2025-03-20", "2025-06-10")   # IPL 2026 has Pinnacle, Betfair and Kalshi (models/ipl/market)
WORKERS = 4
COLS = ["match_id", "fmt", "state", "event", "team1", "team2", "start", "market_start", "espn_start", "price_ts", "age_min",
        "oldest_min", "after_toss", "p_team1", "p_draw", "p_team2", "overround", "n_hour", "usd", "market_won"]


# %% which markets


def franchise(text):
    t = team_in(text or "")
    return t[0] if len(t) == 1 else None


def franchises(outcomes, title):
    """The two outcomes as IPL franchises, or None. Until mid-April 2025 an outcome was the city ("Chennai", "Hyderabad "),
    so each is looked up among the two franchises the title names."""
    pair = team_in(title or "")
    names = {t: [t] + [k for k, v in TEAM_ALIASES.items() if v == t] for t in pair}
    out = [[t for t in pair if x.strip() and any(x.strip().lower() in n.lower() for n in names[t])] for x in outcomes]
    return [h[0] for h in out] if len(pair) == 2 and len(out) == 2 and all(len(h) == 1 for h in out) and out[0] != out[1] else None


def begins(ev, mk):
    """collect.poly_start, and the older rules text it does not read: 'scheduled to begin August 7, 2024, 5:00 AM ET'."""
    t = c.poly_start(ev, mk)
    if t is None:
        g = re.search(r"begin (?:on )?(\w+ \d{1,2}, \d{4}),? (?:at )?(\d{1,2}:\d{2} [AP]M) ET", mk.get("description") or "")
        if g:
            t = datetime.strptime(" ".join(g.groups()), "%B %d, %Y %I:%M %p").replace(tzinfo=ZoneInfo("America/New_York"))
    return None if t is None else pd.Timestamp(t).tz_convert("UTC")


def result_market(ev):
    """(fmt, side A, side B, {leg: market}) for a Test, an ODI between Test nations or an IPL 2025 match, else None. The
    legs are a, b and draw for three Yes/No markets, and ab for one market with the two sides as outcomes."""
    t = c.poly_test(ev)
    if t:
        a, b, kind = t
        ms = ev["markets"]
        if kind == "two_way_half":
            return "test", a, b, {"ab": ms[0]}
        by = {(m.get("groupItemTitle") or "").strip(): m for m in ms}
        legs = {"draw" if k.lower() == "draw" else {a: "a", b: "b"}.get(c.nation(k)): m for k, m in by.items()}
        return ("test", a, b, legs) if set(legs) == {"a", "b", "draw"} else None
    t = o.poly_odi(ev)
    if t:
        return "odi", t[0], t[1], {"ab": t[2]}
    ms = ev.get("markets") or []
    if len(ms) == 1:
        sides = franchises(json.loads(ms[0].get("outcomes") or "[]"), ev.get("title"))
        when = begins(ev, ms[0])
        if sides and when is not None \
                and pd.Timestamp(IPL_2025[0], tz="UTC") <= when <= pd.Timestamp(IPL_2025[1], tz="UTC"):
            return "ipl", sides[0], sides[1], {"ab": ms[0]}
    return None


# %% capture


def market_trades(condition):
    """Every fill of one market, newest first: [epoch seconds, outcome index, price, size]. The wallets are dropped."""
    rows, cursor = [], None
    while True:
        r = c.get(TRADES, {"condition": condition, "cursor": cursor, "limit": None if cursor else 1000})
        rows += [[t["timestamp"], t["outcome_index"], t["price"], t["size"]] for t in r.get("data", [])]
        cursor = (r.get("pagination") or {}).get("next_cursor")
        if not cursor:
            return rows


def raw(name):
    return RAW / f"{name}.json.gz"


def fetch():
    """Save each result market's trades once the event is closed. A saved event is not asked for again."""
    todo = [e for e in c.poly_events(("true",)) if e.get("closed") and result_market(e) and not raw(f"event_{e['id']}").exists()]

    def one(ev):
        legs = result_market(ev)[3]
        c.save("", f"event_{ev['id']}", TRADES, {"event": ev, "trades": {k: market_trades(m["conditionId"]) for k, m in legs.items()}},
               root=RAW)

    with ThreadPoolExecutor(WORKERS) as ex:
        list(ex.map(one, todo))
    print(f"poly_trades: {len(todo)} events saved")


def panels(days):
    """ESPN's score panels for these dates, saved under RAW; a date that fails is reported and left for the next run."""
    def one(d):
        p = raw(f"panel_{d:%Y%m%d}")
        if not p.exists():
            url = f"{st.API}/scorepanel?dates={d:%Y%m%d}"
            try:
                c.save("", p.name[:-len(".json.gz")], url, st.get(url), root=RAW)
            except RuntimeError as e:
                print("warn:", e, file=sys.stderr)
                return None
        return c.load(p)["payload"]

    with ThreadPoolExecutor(WORKERS) as ex:
        return [x for x in ex.map(one, days) if x is not None]


def fixtures(payloads):
    """match_id, fmt, a, b, start of the Tests, ODIs and IPL matches in ESPN's panels."""
    rows = []
    for payload in payloads:
        for mid, fmt, when, name, *_ in st.events(payload):
            ab = o.pair(name)
            if ab:
                rows.append((mid, fmt, *ab, pd.Timestamp(when)))
        for s in payload.get("scores") or []:
            named = (s.get("leagues") or [{}])[0].get("name") == "Indian Premier League"
            for ev in s.get("events", []):
                if not named and "Indian Premier League" not in (ev.get("description") or ""):
                    continue
                ab = team_in(ev.get("name") or "")
                if ev.get("id") and ev.get("date") and len(ab) == 2:
                    rows.append((str(ev["id"]), "ipl", *ab, pd.Timestamp(ev["date"])))
    return pd.DataFrame(rows, columns=["match_id", "fmt", "a", "b", "start"]).drop_duplicates("match_id")


def with_cricsheet(fx, m):
    """`fx` and the IPL 2025 matches of Cricsheet's table `m` (closing_file.matches) that ESPN's panels lack. Cricsheet has
    the day, not the hour, so `start` is noon and `day_only` tells table() to keep the market's own start."""
    m = m[pd.to_datetime(m["date"]).between(*IPL_2025) & ~m["match_id"].astype(str).isin(fx["match_id"])]
    add = pd.DataFrame(dict(match_id=m["match_id"].astype(str), fmt="ipl", a=[franchise(x) for x in m["team1"]],
                            b=[franchise(x) for x in m["team2"]], start=pd.to_datetime(m["date"], utc=True) + timedelta(hours=12),
                            day_only=True))
    return pd.concat([fx.assign(day_only=False), add], ignore_index=True) if len(add) else fx


# %% trades -> prices


def first_ball(listed, espn):
    """The time to treat as the first ball, from the market's start and ESPN's (NaT if none)."""
    return listed if pd.isna(espn) or timedelta(0) <= espn - listed <= TOSS_LISTED else espn


def leg_trades(rows, start):
    """One market's fills before `start` as ts, price of its first outcome, size, dollars; oldest first. `rows` come newest
    first, and several can share a second."""
    d = pd.DataFrame(rows[::-1], columns=["t", "outcome", "paid", "size"])
    d["ts"] = pd.to_datetime(d["t"], unit="s", utc=True)
    d = d[(d["ts"] < start) & (d["paid"] > 0) & (d["paid"] < 1)].sort_values("ts", kind="stable")
    return d.assign(price=np.where(d["outcome"] == 0, d["paid"], 1 - d["paid"]), usd=d["paid"] * d["size"])[["ts", "price", "size", "usd"]]


def recent(d):
    """(dollar-weighted mean price, time of the oldest) of the latest trades of `d` that add up to MIN_USD; None if all of them
    do not."""
    back = d.iloc[::-1]
    total = back["usd"].cumsum().to_numpy()
    if not len(d) or total[-1] < MIN_USD:
        return None
    n = int(np.argmax(total >= MIN_USD)) + 1
    return float(np.average(back["price"].iloc[:n], weights=back["usd"].iloc[:n])), back["ts"].iloc[n - 1]


def read(legs, when, toss):
    """The market at `when` from {leg: leg_trades}, or None if a leg has no price there."""
    px, last, first, n, usd = {}, [], [], 0, 0.0
    for k, d in legs.items():
        d = d[d["ts"] <= when]
        got = recent(d[d["ts"] >= when - timedelta(minutes=MAX_AGE)])
        if got is None:
            return None
        px[k] = got[0]
        first.append(got[1])
        last.append(d["ts"].iloc[-1])
        n, usd = n + int((d["ts"] > when - timedelta(hours=1)).sum()), usd + d["usd"].sum()
    if "ab" in legs:
        out = dict(p_team1=px["ab"], p_team2=1 - px["ab"], p_draw=np.nan, overround=0.0)
    else:
        s = sum(px.values())
        if abs(s - 1) > MAX_SUM_GAP:
            return None
        out = dict(p_team1=px["a"] / s, p_team2=px["b"] / s, p_draw=px["draw"] / s, overround=s - 1)
    ts = min(last)
    return dict(out, price_ts=ts, age_min=round((when - ts).total_seconds() / 60, 1),
                oldest_min=round((when - min(first)).total_seconds() / 60, 1), after_toss=bool(ts >= toss), n_hour=n,
                usd=round(usd, 2))


def winner(a, b, legs):
    """The side the market paid; 'draw' for a drawn Test; None if it paid half each or is not settled."""
    paid = {k: [float(x) for x in json.loads(m.get("outcomePrices") or "[]")] for k, m in legs.items()}
    if "ab" in paid:
        return {(1.0, 0.0): a, (0.0, 1.0): b}.get(tuple(paid["ab"]))
    yes = [k for k, v in paid.items() if v and v[0] == 1.0]
    return {"a": a, "b": b, "draw": "draw"}[yes[0]] if len(yes) == 1 else None


def tracked():
    """{market id: match id} of the Test and ODI price tables: they key a postponed match, which its start does not."""
    out = {}
    for fmt in ("test", "odi"):
        p = pd.read_csv(c.ROOT / "data" / "markets" / fmt / "prices.csv.gz", dtype=str)
        p = p[p["source"] == "polymarket"]
        out |= dict(zip(p["market_id"], p["match_id"]))
    return out


def key(event, fmt, a, b, start, fx, known):
    """(match_id, ESPN's start or NaT) or (None, NaT)."""
    if str(event) in known:
        mid = known[str(event)]
        f = fx[fx["match_id"] == mid]
        return mid, (f["start"].iloc[0] if len(f) else pd.NaT)
    f = fx[(fx["fmt"] == fmt) & np.array([{x, y} == {a, b} for x, y in zip(fx["a"], fx["b"])], dtype=bool)]
    f = f[(f["start"] - start).abs() <= WINDOW]
    if not len(f):
        return None, pd.NaT
    r = f.loc[(f["start"] - start).abs().idxmin()]
    return r["match_id"], (pd.NaT if r.get("day_only", False) else r["start"])


def table(records, fx, known, espn=None):
    """(prices, trades, unmatched) from saved captures {event, trades}. `espn` maps match ids to starts the panels lack."""
    rows, kept, unmatched, espn = [], [], [], espn or {}
    for rec in records:
        ev = rec["event"]
        fmt, a, b, legs = result_market(ev)
        listed = begins(ev, next(iter(legs.values())))
        mid, first = key(ev["id"], fmt, a, b, listed, fx, known)
        if mid is None:
            unmatched.append((ev["id"], fmt, a, b, listed, ev["title"]))
            continue
        first = espn.get(mid, pd.NaT) if pd.isna(first) else first
        start = first_ball(listed, first)
        d = {k: leg_trades(rec["trades"][k], start) for k in legs}
        for k, x in d.items():
            if len(x):
                kept.append(x.assign(match_id=mid, event=ev["id"], leg=k))
        for state, off in STATES.items():
            q = read(d, start + off, start - TOSS_BEFORE)
            if q:
                rows.append(dict(q, match_id=mid, fmt=fmt, state=state, event=ev["id"], team1=a, team2=b, start=start,
                                 market_start=listed, espn_start=first, market_won=winner(a, b, legs)))
    p = pd.DataFrame(rows, columns=COLS)
    top = p.groupby(["match_id", "event"])["usd"].max().reset_index().sort_values("usd").drop_duplicates("match_id", keep="last")
    p = p[p["event"].isin(top["event"])].sort_values(["start", "match_id", "state"]).reset_index(drop=True)
    t = pd.concat(kept, ignore_index=True)[["match_id", "event", "leg", "ts", "price", "size"]] if kept else pd.DataFrame(columns=["event"])
    t = t[t["event"].isin(p["event"])].reset_index(drop=True)
    return p, t, pd.DataFrame(unmatched, columns=["event", "fmt", "a", "b", "start", "title"])


def build():
    recs = [c.load(p)["payload"] for p in sorted(RAW.glob("event_*.json.gz"))]
    days = set()
    for r in recs:
        t = begins(r["event"], next(iter(result_market(r["event"])[3].values())))
        days |= {(t + k * WINDOW).normalize() for k in (-1, 0, 1)}   # a panel does not list every series every day
    p, t, u = table(recs, with_cricsheet(fixtures(panels(sorted(days))), closing_file.matches()), tracked(), st.load())
    OUT.mkdir(parents=True, exist_ok=True)
    for name, d in (("prices.csv.gz", p), ("trades.csv.gz", t)):
        (OUT / name).write_bytes(gzip.compress(d.to_csv(index=False, float_format="%.6g").encode(), mtime=0))
    u.to_csv(OUT / "unmatched.csv", index=False)
    print(f"{len(p)} rows, {p['match_id'].nunique()} matches, {len(t)} trades, {len(u)} markets with no fixture")
    print(p.groupby(["fmt", "state"])["match_id"].nunique().unstack().to_string())
    print("after the toss:", p[(p["state"] == "post_toss") & p["after_toss"]].groupby("fmt").size().to_dict())


# %% against the other sources


def check():
    """Median gap to the median of the other sources at the same match and state, beside that of the bucketed history."""
    p = pd.read_csv(OUT / "prices.csv.gz", dtype={"match_id": str})
    for fmt, col, names in (("test", "p_team1", {"h24": "h24", "close": "post_toss"}),
                            ("odi", "p_team1_half", {k: k for k in STATES})):
        q = pd.read_csv(c.ROOT / "data" / "markets" / fmt / "prices.csv.gz", dtype={"match_id": str})
        q = q[q["state"].isin(names) & q[col].notna()].assign(state=lambda d: d["state"].map(names))
        ref = q[q["source"] != "polymarket"].groupby(["match_id", "state"])[[col]].median().rename(columns={col: "ref"})
        ref["home"] = q.groupby(["match_id", "state"])["team1"].first()
        ref["bucket"] = q[q["source"] == "polymarket"].groupby(["match_id", "state"])[col].first()
        m = p[p["fmt"] == fmt].merge(ref.reset_index(), on=["match_id", "state"])
        if fmt == "test":
            m = m[m["p_draw"].notna()]
        m["trade"] = np.where(m["team1"] == m["home"], m["p_team1"], m["p_team2"])
        m = m.dropna(subset=["trade", "bucket", "ref"])
        for label, x in (("all", m), ("before September 2026", m[m["start"] < "2026-09"])):
            g = x.assign(trades=(x["trade"] - x["ref"]).abs(), buckets=(x["bucket"] - x["ref"]).abs()).groupby("state")
            print(f"{fmt}, {label}\n{g[['trades', 'buckets']].median().round(4).assign(matches=g.size()).to_string()}")


if __name__ == "__main__":
    {"fetch": fetch, "table": build, "check": check}[sys.argv[1]]()
