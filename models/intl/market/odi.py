"""Men's ODI result markets between Test nations: raw capture (Kalshi, Polymarket) and a price table keyed to
cricsheet.

Nothing scores these yet: the ODI model has no match-level walk-forward. They are captured now because Polymarket
serves coarser history for a closed event as it ages (five-minute buckets became thirty within two months, see
collect.py), and a price that was not saved cannot be rebuilt.

An ODI market is two-way. Polymarket lists one "moneyline" market per match with the two sides as outcomes; a tie
with no super over, an abandonment or a no result settles it 50-50. Since 2026 an event may also carry a toss
market and a "match completed" market, saved with it. Kalshi lists one contract per side (series
KXCRICKETODIMATCH to May 2026, KXODIMATCH after); the rules text of each contract is saved with its candles.

Raw responses: data/raw/markets/odi/<source>/ (gitignored); tracked copy data/markets/odi/raw_captures.tar.
Prices: data/markets/odi/prices.csv.gz, one row per match, source and state, with the price of cricsheet's team1
where a result that is not a win pays half (`p_team1_half`):

  h24        24 hours before the scheduled start
  pre_news   3 hours before: teams and toss not known
  post_toss  10 minutes before: toss made, XIs named

`age_min` is the quote's age at the state. A quote with a bid-ask spread above 0.10 has no row. Polymarket's buckets are three to twelve hours for events before
September 2026 (captured 20 December 2026), so their post_toss row is that morning's price, not a post-toss one.

A market is keyed to cricsheet by its two sides and listed start, or for a postponed match by when its winner
was declared (`keyed_by`, see `key`). `market_won` is the winner the market paid, checked against cricsheet's.

`start` is the earlier of the market's own start and ESPN's scheduled one for the keyed match (starts.py), so no
state is read after either; `market_start` and `espn_start` keep the two. For a postponed match that is the
original date, so its prices are a day or more old. Kalshi's older events carry a date only
and the time inferred from their expiration was seven hours late for one match. Where the market's start is the
early one (Polymarket, five hours for three Sri Lanka v England ODIs) the post_toss row is a pre-toss price.

python -m models.intl.market.odi kalshi|polymarket [--refresh]
python -m models.intl.market.odi prices
python -m models.intl.market.odi archive|restore
"""
# %% imports
import json
import re
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

from models.intl.config import ROOT
from models.intl.market import collect as c
from models.intl.market import prices as px
from models.intl.market import starts as st

RAW = ROOT / "data" / "raw" / "markets" / "odi"
OUT = ROOT / "data" / "markets" / "odi"
MATCHES = ROOT / "data" / "processed" / "intl" / "odi" / "matches.parquet"
KALSHI_SERIES = ("KXCRICKETODIMATCH", "KXODIMATCH")
STATES = {"h24": timedelta(hours=-24), "pre_news": timedelta(hours=-3), "post_toss": timedelta(minutes=-10)}
MAX_SPREAD = 0.10        # a wider bid-ask is not a price: one thin Kalshi market stood at 0.05 bid, 0.95 offered
ODI_TEXT = re.compile(r"\bodis?\b|one[- ]day international", re.I)
NOT_ODI = re.compile(r"\bt20|twenty20|\btest\b|\bsixes\b|\bt10\b|hundred|warm-?up|top batter|toss|completed", re.I)
COLS = ["match_id", "source", "state", "market_id", "team1", "team2", "start", "price_ts", "age_min", "p_team1_half",
        "raw_team1", "raw_team2", "overround", "spread", "liquidity", "liquidity_unit", "volume_total", "volume_unit",
        "market_start", "espn_start", "keyed_by", "market_won"]


# %% which events are men's ODIs between Test nations


def pair(text):
    """The two Test nations named in a title, in order of appearance; None unless there are exactly two and the
    title is a senior men's fixture."""
    if c.NOT_SENIOR.search(text or ""):
        return None
    t = f" {text} "
    found = sorted((t.find(n), n) for n in c.NATIONS if n in t)
    return (found[0][1], found[1][1]) if len(found) == 2 else None


def poly_odi(ev, name=c.nation):
    """(side A, side B, result market) for a Polymarket men's ODI between Test nations, else None. Sides are the
    result market's outcomes in its own order. `name` turns an outcome into a side: another one admits other sides."""
    title = ev.get("title") or ""
    ms = [m for m in ev.get("markets") or [] if (m.get("sportsMarketType") or "moneyline") == "moneyline"]
    if len(ms) != 1 or c.NOT_SENIOR.search(title) or NOT_ODI.search(title):
        return None
    mk = ms[0]
    try:
        outs = json.loads(mk.get("outcomes") or "[]")
    except ValueError:
        return None
    sides = [name(o) for o in outs]
    if len(sides) != 2 or not all(sides) or sides[0] == sides[1]:
        return None
    # the format is named in the title, or in the first sentence of the rules ("... in ODI Series Zimbabwe vs Bangladesh")
    text = title + " " + (mk.get("description") or "")[:400]
    if not ODI_TEXT.search(text) or re.search(r"\bt20|twenty20|\btest (match|series)", text, re.I):
        return None
    return sides[0], sides[1], mk


# %% capture


def save(source, name, url, payload):
    return c.save(source, name, url, payload, root=RAW)


def kalshi(refresh=False):
    p = RAW / "kalshi" / "events.json.gz"
    if p.exists() and not refresh and time.time() - p.stat().st_mtime < 6 * 3600:
        events = c.load(p)["payload"]   # the public limit is tight: reuse a listing made within six hours
    else:
        events = c.kalshi_events(KALSHI_SERIES)
        save("kalshi", "events", f"{c.KALSHI}/events?series_ticker={'|'.join(KALSHI_SERIES)}", events)
    odis = [e for e in events if pair(e.get("title"))]
    n = 0
    for ev in odis:
        et = ev["event_ticker"]
        path = RAW / "kalshi" / f"event_{et}.json.gz"
        if path.exists() and not refresh and c.load(path)["payload"]["settled"]:
            continue
        try:
            out, hist = c.kalshi_event(ev)
        except RuntimeError as e:   # rate limited past the back-off: leave it for the next run
            print(f"kalshi {et}: {e}", flush=True)
            continue
        settled = bool(out) and all(m["market"].get("status") in ("finalized", "settled") for m in out)
        save("kalshi", f"event_{et}", f"{c.KALSHI}/markets?event_ticker={et}",
             {"event": ev, "historical": bool(hist), "settled": settled, "markets": out})
        n += 1
    print(f"kalshi: {len(events)} events, {len(odis)} men's ODIs between Test nations, {n} captured")


def polymarket(refresh=False, events=None):
    """`events` is a full cricket listing (collect.poly_events()) when one is already in hand; listing takes
    minutes."""
    p = RAW / "polymarket" / "events.json.gz"
    if events is not None or refresh or not p.exists():
        odis = [e for e in (events if events is not None else c.poly_events()) if poly_odi(e)]
        save("polymarket", "events", f"{c.GAMMA}/events/keyset?tag_slug=cricket + /public-search", odis)
    else:
        odis = c.load(p)["payload"]
    n = 0
    for ev in odis:
        path = RAW / "polymarket" / f"event_{ev['id']}.json.gz"
        had = c.load(path)["payload"] if path.exists() else {}
        if had and (had["event"].get("closed") or (ev.get("closed") and not refresh)):
            continue   # a closed event's buckets only get coarser with age: keep the first capture
        start = c.poly_start(ev, poly_odi(ev)[2])
        if start is None:
            continue
        a, b = int(start.timestamp()) - c.PRE, min(int(start.timestamp()) + c.POST, int(time.time()))
        hist = {tok: c.poly_history(tok, a, b) for mk in ev["markets"] for tok in json.loads(mk.get("clobTokenIds") or "[]")}
        save("polymarket", f"event_{ev['id']}", f"{c.POLY_HISTORY}?token_id=<each outcome token>&start&end",
             {"event": ev, "start": start.isoformat(), "history": hist, "history_source": c.POLY_HISTORY})
        n += 1
    print(f"polymarket: {len(odis)} men's ODIs between Test nations, {n} saved")


# %% markets in the form prices.price reads


def poly_markets():
    out = []
    for p in sorted((RAW / "polymarket").glob("event_*.json.gz")):
        rec = c.load(p)["payload"]
        ev, t = rec["event"], poly_odi(rec["event"])
        if not t:
            continue
        a, b, mk = t
        toks = json.loads(mk.get("clobTokenIds") or "[]")
        legs = {leg: px.poly_series(rec["history"].get(tok, [])) for leg, tok in zip("ab", toks)}
        paid = [float(x) for x in json.loads(mk.get("outcomePrices") or "[]")] if mk.get("closed") else []
        out.append(dict(source="polymarket", market_id=str(ev["id"]), a=a, b=b, start=pd.Timestamp(rec["start"]),
                        structure="two_way_half", legs=legs, volume_total=float(mk.get("volume") or 0), volume_unit="usd",
                        settled=pd.Timestamp(mk["closedTime"]).tz_convert("UTC") if mk.get("closedTime") else None,
                        won={(1.0, 0.0): a, (0.0, 1.0): b}.get(tuple(paid)) if paid else None))
    return out


def kalshi_markets():
    out = []
    for p in sorted((RAW / "kalshi").glob("event_*.json.gz")):
        rec = c.load(p)["payload"]
        ev, ab = rec["event"], pair(rec["event"].get("title"))
        if not ab or not rec["markets"]:
            continue
        legs, vol, settled, won = {}, 0.0, None, None
        for m in rec["markets"]:
            mk = m["market"]
            side = c.nation((mk.get("yes_sub_title") or "").strip())
            leg = {ab[0]: "a", ab[1]: "b"}.get(side)
            if leg is None:
                continue   # a tie contract, where one is listed, is not a side
            vol += float(mk.get("volume_fp") or mk.get("volume") or 0)
            rows = [r for r in map(px.kalshi_candle, m["candlesticks"]) if r]
            legs[leg] = pd.DataFrame(rows, columns=["ts", "price", "spread", "volume"])
            if mk.get("result") in ("yes", "no"):       # the winner is known when trading stops (close_time)
                settled = pd.Timestamp(mk["close_time"])
                won = side if mk["result"] == "yes" else won
        start = c.kalshi_start(ev, rec["markets"][0]["market"])
        if start is None or set(legs) != {"a", "b"}:
            continue
        out.append(dict(source="kalshi", market_id=ev["event_ticker"], a=ab[0], b=ab[1], start=pd.Timestamp(start),
                        structure="two_way_half", legs=legs, volume_total=vol, volume_unit="contracts", settled=settled, won=won))
    return out


# %% price table


def fixtures():
    d = pd.read_parquet(MATCHES, columns=["match_id", "date", "team1", "team2", "winner", "result"])
    d["date"] = pd.to_datetime(d["date"])
    return d


def key(m, fx, starts):
    """(cricsheet row, how) for an ODI market, or (None, None).

    By start: the two sides and a listed start within 15 hours of noon on the cricsheet date. A first ball is never
    further from it (22:00 UTC the evening before in New Zealand, 18:30 UTC in the Caribbean), and a looser window
    takes the wrong match of a series played every other day.

    By settlement, when the start finds nothing: a postponed match keeps its listed date, so its market is the one
    whose winner was declared within 30 hours of a later start, at most four days after the listed one. Pakistan v
    Sri Lanka of 13 November 2025 was played on the 14th and the game of the 15th on the 16th; keyed by start alone,
    the third game's market landed on the second match."""
    r = px.key(m, fx, days=15 / 24)
    if r is not None:
        return r, "start"
    T = m.get("settled")
    if T is None or pd.isna(T):
        return None, None
    c2 = fx[fx.apply(lambda x: {x.team1, x.team2} == {m["a"], m["b"]}, axis=1)]
    if not len(c2):
        return None, None
    begun = pd.Series([starts.get(str(i), pd.Timestamp(d, tz="UTC") + timedelta(hours=12)) for i, d in zip(c2.match_id, c2["date"])],
                      index=c2.index)
    ok = (begun > m["start"]) & (begun - m["start"] <= timedelta(days=4)) & (begun < T) & (T - begun <= timedelta(hours=30))
    c2 = c2[ok]
    return (c2.iloc[0], "settlement") if len(c2) == 1 else (None, None)


def table(markets=None, fx=None, starts=None):
    """(prices, unmatched). A price is the first side's raw price over the sum of both: two contracts that pay 1
    between them, so a no result or a tie is half each. `starts` maps a match id to its scheduled start (default:
    the ESPN table); states are read against the earlier of that and the market's own start."""
    markets = kalshi_markets() + poly_markets() if markets is None else markets
    fx = fixtures() if fx is None else fx
    starts = st.load() if starts is None else starts
    rows, unmatched, taken = [], [], set()
    keyed = [(m, *key(m, fx, starts)) for m in markets]
    for m, r, how in sorted(keyed, key=lambda k: k[2] != "start"):   # by start first: a settlement key never displaces one
        if r is None or (m["source"], r.match_id) in taken:
            unmatched.append(dict(source=m["source"], market_id=m["market_id"], a=m["a"], b=m["b"], start=m["start"]))
            continue
        taken.add((m["source"], r.match_id))
        flip = r.team1 != m["a"]
        start = st.safe(m["start"], r.match_id, starts)
        for state, off in STATES.items():
            q = px.price(m, start + off)
            if q is None or (pd.notna(q["spread"]) and q["spread"] > MAX_SPREAD):
                continue
            rows.append(dict(
                match_id=r.match_id, source=m["source"], state=state, market_id=m["market_id"], team1=r.team1,
                team2=r.team2, start=start, market_start=m["start"], espn_start=starts.get(str(r.match_id), pd.NaT),
                keyed_by=how, market_won=m.get("won"),
                price_ts=q["price_ts"], age_min=round(q["age_min"], 1),
                p_team1_half=1 - q["p_half"] if flip else q["p_half"],
                raw_team1=q["raw_b"] if flip else q["raw_a"], raw_team2=q["raw_a"] if flip else q["raw_b"],
                overround=q["overround"], spread=q["spread"],
                liquidity=q["volume_pre"] if m["source"] == "kalshi" else m["volume_total"],
                liquidity_unit=("contracts traded in the captured window to the price time" if m["source"] == "kalshi"
                                else "result market volume in USD over its whole life (no pre-match split)"),
                volume_total=m["volume_total"], volume_unit=m["volume_unit"]))
    out = pd.DataFrame(rows, columns=COLS).sort_values(["start", "match_id", "source", "state"]).reset_index(drop=True)
    return out, pd.DataFrame(unmatched, columns=["source", "market_id", "a", "b", "start"])


def settlement_check(t, fx=None):
    """Keyed markets whose declared winner is not cricsheet's: a wrong key shows up here unless the same side won
    both matches. Returns those rows (one per market)."""
    fx = fixtures() if fx is None else fx
    k = t.drop_duplicates(["match_id", "source", "market_id"]).merge(fx[["match_id", "winner"]], on="match_id")
    k = k[k["market_won"].notna() & k["winner"].notna()]
    return k[k["market_won"] != k["winner"]][["match_id", "source", "market_id", "team1", "team2", "market_won", "winner"]]


def build():
    t, u = table()
    OUT.mkdir(parents=True, exist_ok=True)
    t.to_csv(OUT / "prices.csv.gz", index=False)
    u.to_csv(OUT / "unmatched.csv", index=False)
    print(f"{len(t)} price rows, {t['match_id'].nunique()} ODIs; unmatched markets: {len(u)}")
    print(t.groupby(["source", "state"]).size().unstack(fill_value=0).to_string())
    by = t.drop_duplicates(["match_id", "source"]).groupby(["source", "keyed_by"]).size()
    print("keyed:", by.to_dict())
    bad = settlement_check(t)
    print(f"declared winner differs from cricsheet's on {len(bad)} markets")
    if len(bad):
        print(bad.to_string(index=False))
    return t, u


# %% run
if __name__ == "__main__":
    refresh = "--refresh" in sys.argv
    {"kalshi": lambda: kalshi(refresh), "polymarket": lambda: polymarket(refresh), "prices": build,
     "archive": lambda: c.archive(RAW), "restore": lambda: c.restore(RAW)}[sys.argv[1]]()
