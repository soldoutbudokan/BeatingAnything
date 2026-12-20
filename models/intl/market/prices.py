"""Normalise captured Test markets to one pre-match price per match, source and information state, keyed to the
cricsheet match id.

Sources and how a price is read (checked against live responses on 2026-12-11):
  kalshi      KXCRICKETTESTMATCH (Dec 2025 - Jan 2026) and KXTESTMATCH from 25 July 2026: three binary contracts,
              side A, side B and Tie or Draw/Tie. KXCRICKETTESTMATCH in May 2026 and KXTESTMATCH from 27 May to
              3 July 2026: two contracts, and a draw settles both at $0.50. A leg's price is the mid of its
              one-minute candle's closing bid and ask when both are quoted, else the last trade.
  polymarket  Since June 2025: one event with three Yes/No markets (side A, side B, Draw). A leg's price is the
              Yes token's book midpoint per bucket from data-api.polymarket.com/v2/prices-history (one to five
              minute buckets for recent Tests, three to twelve hours for 2025), dated at the bucket's end. Two
              earlier Tests (Jan and Jun 2025) were one two-outcome market that settles 50-50 on a draw.
  pinnacle,   Through OddsPapi from January 2026: decimal odds on the two sides only. The draw is not carried,
  betfair     so only the two-way price is available. Betfair prices are the best back price and its size.
  bookmakers  Through OddsPapi from January 2026, the source named by its OddsPapi slug (collect.oddspapi_books).
              Market 273 is the three-way result with the draw (Ladbrokes, Coral, Betsson, William Hill,
              PointsBet, DraftKings, BetOnline): read like three binary contracts priced 1 / odds. Market 271 is
              one of two things. At DNB_BOOKS it is draw no bet: the stake comes back on a draw, 1 / odds of the two
              sides sum to more than 1 and their proportional split is P(side 1 | decided). At the others (the Kambi
              books Unibet, BetRivers, Proline+ and LeoVegas, Paddy Power, ...) it is a three-way book with the
              draw not carried, as at Pinnacle. One row per bookmaker: the three-way market when it has a price at
              the state, else market 271. Books that copy one odds feed are grouped in FEEDS.

Margin removal is proportional (each implied probability divided by their sum). For a three-way book that gives
p_team1, p_team2, p_draw; the two-way price is p_team1 / (p_team1 + p_team2), which for the books with no draw
is the same proportional split of the two sides. Where a draw settles 50-50 the market prices
P(team1 wins) + P(draw) / 2, kept as p_team1_half (also filled for three-way books). raw_* are the prices before
margin removal: the leg mid for the prediction markets, 1 / decimal odds for the bookmakers and Betfair.

python -m models.intl.market.prices          (writes data/markets/test/prices.csv.gz and unmatched.csv)
python -m models.intl.market.prices current  (latest forward snapshot -> data/markets/test/current.csv)
"""
# %% imports
import json
import re
from datetime import timedelta

import numpy as np
import pandas as pd

from models.intl.config import ROOT
from models.intl.market import starts as st
from models.intl.market.collect import (NATIONS, ODDSPAPI_RESULT, RAW, kalshi_start, load, nation, oddspapi_test, poly_start,
                                        poly_test, sides)

OUT = ROOT / "data" / "markets" / "test"
MATCHES = ROOT / "data" / "processed" / "intl" / "test" / "matches.parquet"
SCHEDULE = ROOT / "docs" / "models" / "test" / "data" / "schedule.json"
# information states: the price at or before scheduled start + offset
STATES = {"close": timedelta(0), "h24": timedelta(hours=-24)}
# a leg whose last recorded change is older than this at the state time is missing. Kalshi candles and Pinnacle
# records exist only when the book changes, and a withdrawn quote is recorded, so a standing quote can be old;
# the exchange and Polymarket series tick often, so a long gap there means no market.
MAX_STALE = {"kalshi": timedelta(hours=24), "pinnacle": timedelta(hours=48), "betfair": timedelta(hours=12),
             "polymarket": timedelta(hours=12)}
BOOK_STALE = timedelta(hours=12)    # the other bookmakers: OddsPapi polls some of them only a few times a day
IMPLIED_AB = (0.45, 1.06)           # sane range for 1/odds_1 + 1/odds_2 when the draw is not quoted
BOOK_THREE = (1.0, 1.20)            # sane range for the three 1/odds of a bookmaker's three-way market
BOOK_DNB = (1.0, 1.12)              # and for the two 1/odds of a draw-no-bet market
# bookmakers whose market 271 is draw no bet: their two 1/odds sum to 1.02-1.09 on every 2026 fixture, whatever the
# draw's price. At the rest the sum follows 1 - P(draw): 0.46 to 1.03 (profile of 20 December 2026)
DNB_BOOKS = ("draftkings", "betsson", "dafabet", "pointsbet.com.au", "1xbet", "888sport", "bovada.lv", "williamhill-nj")
# bookmakers that copy one odds feed: margin-free two-way prices within a median of 0.0015 of each other at fixed
# times before the start (0.0000 to 0.0013 inside these groups; 0.0021 or more between any other pair)
FEEDS = {**{b: "kambi" for b in ("unibet", "unibet.com.au", "betrivers", "prolineplus", "leovegas", "betmgm.co.uk", "tabtouch")},
         "ladbrokes": "entain", "coral": "entain"}
# legs of a market that pays 1 in total must sum to within this of 1. Outside it the legs come from dead or
# forming books (three midpoints of 0.50, say) and rescaling them would invent a price
MAX_INCOHERENT = 0.10
COLS = ["match_id", "source", "state", "market_id", "structure", "team1", "team2", "start", "price_ts", "age_min",
        "p_team1", "p_team2", "p_draw", "p_team1_two_way", "p_team1_half", "raw_team1", "raw_team2", "raw_draw",
        "overround", "spread", "liquidity",
        "liquidity_unit", "volume_total", "volume_unit"]


# %% per-source series: one frame per market with ts and a price per leg ("a", "b", "d")


def kalshi_candle(c):
    """(ts, price, spread, volume) from one Kalshi candle, or None. The price is the mid of the closing bid and ask
    when both are quoted, else the last trade. Historical candles use close / volume, live ones close_dollars /
    volume_fp."""
    f = lambda d: None if d in (None, "") else float(d)
    close = lambda x: f((c.get(x) or {}).get("close", (c.get(x) or {}).get("close_dollars")))
    bid, ask, last = close("yes_bid"), close("yes_ask"), close("price")
    two = bid is not None and ask is not None and 0 < bid < ask < 1
    px = (bid + ask) / 2 if two else last
    if px is None:
        return None
    return (pd.Timestamp(c["end_period_ts"], unit="s", tz="UTC"), px, ask - bid if two else np.nan,
            float(c.get("volume") or c.get("volume_fp") or 0))


def kalshi_markets():
    """(meta, legs) per Kalshi Test event. legs: leg -> frame of ts, price, spread, volume."""
    out = []
    for p in sorted((RAW / "kalshi").glob("event_*.json.gz")):
        rec = load(p)["payload"]
        ev = rec["event"]
        ab = sides(ev.get("title"))
        if not ab or not rec["markets"]:
            continue
        legs, vol = {}, 0.0
        for m in rec["markets"]:
            mk = m["market"]
            who = (mk.get("yes_sub_title") or "").strip()
            leg = "d" if who.lower().startswith(("draw", "tie")) else {ab[0]: "a", ab[1]: "b"}.get(nation(who))
            if leg is None:
                continue
            vol += float(mk.get("volume_fp") or mk.get("volume") or 0)
            rows = [r for r in map(kalshi_candle, m["candlesticks"]) if r]
            legs[leg] = pd.DataFrame(rows, columns=["ts", "price", "spread", "volume"])
        start = kalshi_start(ev, rec["markets"][0]["market"])
        structure = "three_binary" if "d" in legs else "two_way_half"
        out.append(dict(source="kalshi", market_id=ev["event_ticker"], a=ab[0], b=ab[1], start=pd.Timestamp(start),
                        structure=structure, legs=legs, volume_total=vol, volume_unit="contracts"))
    return out


def poly_series(rows):
    """One token's price series from data-api v2 prices-history rows. Each row is the book midpoint of a bucket
    that starts at `timestamp` and lasts `resolution_seconds`; it is dated at the bucket's end, so it is never read
    before it was known. The row with resolution 0 at the requested end is the price now (the settlement value
    for a closed market), not history, and is dropped."""
    rows = [x for x in rows if x.get("resolution_seconds")]
    return pd.DataFrame({"ts": pd.to_datetime([x["timestamp"] + x["resolution_seconds"] for x in rows], unit="s", utc=True),
                         "price": [float(x["price"]) for x in rows], "spread": np.nan, "volume": np.nan})


def poly_markets():
    out = []
    for p in sorted((RAW / "polymarket").glob("event_*.json.gz")):
        rec = load(p)["payload"]
        ev = rec["event"]
        t = poly_test(ev)
        if not t or not rec.get("start"):
            continue
        a, b, structure = t
        legs = {}
        for mk in ev["markets"]:
            toks = json.loads(mk.get("clobTokenIds") or "[]")
            outs = json.loads(mk.get("outcomes") or "[]")
            if structure == "three_binary":
                item = (mk.get("groupItemTitle") or "").strip()
                leg = "d" if item.lower() == "draw" else {a: "a", b: "b"}.get(nation(item))
                pairs = [(leg, toks[outs.index("Yes")])] if leg and "Yes" in outs else []
            else:
                pairs = [({a: "a", b: "b"}.get(nation(o)), tk) for o, tk in zip(outs, toks)]
            for leg, tk in pairs:
                legs[leg] = poly_series(rec["history"].get(tk, []))
        out.append(dict(source="polymarket", market_id=str(ev["id"]), a=a, b=b, start=pd.Timestamp(rec["start"]),
                        structure=structure, legs=legs, volume_total=float(ev.get("volume") or 0), volume_unit="usd"))
    return out


def odds_series(resp, book, outcome, market=ODDSPAPI_RESULT[0]):
    """One outcome's decimal odds over time from an OddsPapi historical-odds response: ts, odds (NaN while the
    quote is withdrawn), limit."""
    o = ((resp or {}).get("bookmakers", {}).get(book, {}).get("markets", {}).get(market, {})
         .get("outcomes", {}).get(outcome, {}))
    rows = o.get("players", {}).get("0", [])
    if not rows:
        return pd.DataFrame(columns=["ts", "odds", "limit"])
    d = pd.DataFrame(rows)
    d["ts"] = pd.to_datetime(d["createdAt"], utc=True, format="ISO8601")
    d["odds"] = d["price"].astype(float).where(d["active"].astype(bool) & (d["price"].astype(float) > 1))
    return d.sort_values("ts", kind="stable").drop_duplicates("ts", keep="last")[["ts", "odds", "limit"]]


def history_file(name):
    """A saved OddsPapi history: the final capture if there is one, else the latest forward snapshot."""
    f = RAW / "oddspapi" / f"{name}.json.gz"
    snaps = sorted((RAW / "oddspapi" / "snapshots").glob(f"*_{name}.json.gz"))
    f = f if f.exists() else (snaps[-1] if snaps else None)
    return load(f)["payload"] if f else None


def oddspapi_markets():
    out = []
    fixtures = {}
    for p in sorted((RAW / "oddspapi").glob("fixtures_27_*.json.gz")):
        for fx in load(p)["payload"]:
            if oddspapi_test(fx):
                fixtures[fx["fixtureId"]] = fx
    for fid, fx in fixtures.items():
        a, b = oddspapi_test(fx)
        for book, src in (("pinnacle", "pinnacle"), ("betfair-ex", "betfair")):
            names = [f"history_{fid}_pinnacle"] * 2 if book == "pinnacle" else [f"history_{fid}_betfair-ex_{o}"
                                                                                 for o in ODDSPAPI_RESULT[1]]
            resp = [history_file(n) for n in names]
            legs = {}
            for leg, o, r in zip("ab", ODDSPAPI_RESULT[1], resp):
                s = odds_series(r, book, o)
                legs[leg] = pd.DataFrame({"ts": s["ts"], "price": 1 / s["odds"], "spread": np.nan, "volume": np.nan,
                                          "limit": s["limit"].astype(float)})
            if all(len(x) for x in legs.values()):
                out.append(dict(source=src, market_id=fid, a=a, b=b, start=pd.Timestamp(fx["startTime"]),
                                structure="two_sides_no_draw", legs=legs, volume_total=np.nan, volume_unit=None))
    return out


BOOK_MARKETS = (("273", {"a": "273", "d": "274", "b": "275"}), ("271", {"a": "271", "b": "272"}))


def book_markets():
    """The other bookmakers' result markets from the group captures (collect.oddspapi_books): per fixture and
    bookmaker the three-way market 273 and market 271, each where every leg has a record."""
    out = []
    fixtures = {}
    for p in sorted((RAW / "oddspapi").glob("fixtures_*.json.gz")):
        for fx in load(p)["payload"] or []:
            if oddspapi_test(fx):
                fixtures[fx["fixtureId"]] = fx
    for p in sorted((RAW / "oddspapi" / "books").glob("history_*.json.gz")):
        fid = p.name.split("_")[1]
        resp = load(p)["payload"] or {}
        if fid not in fixtures or "bookmakers" not in resp:
            continue
        a, b = oddspapi_test(fixtures[fid])
        for book in resp["bookmakers"]:
            for market, outs in BOOK_MARKETS:
                structure = "three_binary" if market == "273" else "draw_no_bet" if book in DNB_BOOKS else "two_sides_no_draw"
                legs = {}
                for leg, o in outs.items():
                    s = odds_series(resp, book, o, market)
                    legs[leg] = pd.DataFrame({"ts": s["ts"], "price": 1 / s["odds"], "spread": np.nan, "volume": np.nan,
                                              "limit": pd.to_numeric(s["limit"], errors="coerce")})
                if all(len(x) for x in legs.values()):
                    out.append(dict(source=book, market_id=f"{fid}/{market}", a=a, b=b,
                                    start=pd.Timestamp(fixtures[fid]["startTime"]), structure=structure, legs=legs,
                                    volume_total=np.nan, volume_unit=None, book=True))
    return out


def all_markets():
    return kalshi_markets() + poly_markets() + oddspapi_markets() + book_markets()


# %% price at an information state, margin removed


def leg_at(leg, when, max_stale):
    """Last row of a leg at or before `when`, or None if there is none, it is older than max_stale or withdrawn."""
    s = leg[leg["ts"] <= when]
    if not len(s) or when - s["ts"].iloc[-1] > max_stale or pd.isna(s["price"].iloc[-1]):
        return None
    return s.iloc[-1]


def total_range(m):
    """Sane range for the sum of a market's raw leg prices."""
    if m["structure"] == "two_sides_no_draw":
        return IMPLIED_AB   # an exchange book being formed (both sides at 1.33, say) is not a price
    if m["structure"] == "draw_no_bet":
        return BOOK_DNB
    return BOOK_THREE if m.get("book") else (1 - MAX_INCOHERENT, 1 + MAX_INCOHERENT)


def price(m, when, max_stale=None):
    """Normalised price of market `m` (from all_markets) at `when`, oriented to its own sides a, b. None if any
    needed leg is missing or stale."""
    max_stale = max_stale or MAX_STALE.get(m["source"], BOOK_STALE)
    need = {"three_binary": "abd", "two_way_half": "ab", "two_sides_no_draw": "ab", "draw_no_bet": "ab"}[m["structure"]]
    rows = {k: leg_at(m["legs"].get(k, pd.DataFrame(columns=["ts", "price"])), when, max_stale) for k in need}
    if any(r is None for r in rows.values()):
        return None
    raw = {k: float(r["price"]) for k, r in rows.items()}
    total = sum(raw.values())
    lo, hi = total_range(m)
    if not lo <= total <= hi:
        return None   # dead or forming books: rescaling their legs would invent a price
    ts = min(r["ts"] for r in rows.values())
    out = dict(price_ts=max(r["ts"] for r in rows.values()), age_min=(when - ts).total_seconds() / 60,
               p_a=np.nan, p_b=np.nan, p_d=np.nan, p_two=np.nan, p_half=np.nan, overround=total - 1,
               spread=np.nanmean([r.get("spread", np.nan) for r in rows.values()]) if any(
                   pd.notna(r.get("spread", np.nan)) for r in rows.values()) else np.nan,
               liquidity=np.nan, volume_pre=np.nan, raw_a=raw["a"], raw_b=raw["b"], raw_d=raw.get("d", np.nan))
    if m["structure"] == "three_binary":
        p = {k: v / total for k, v in raw.items()}
        out.update(p_a=p["a"], p_b=p["b"], p_d=p["d"], p_two=p["a"] / (p["a"] + p["b"]), p_half=p["a"] + p["d"] / 2)
    elif m["structure"] == "two_way_half":
        out.update(p_half=raw["a"] / total)
    elif m["structure"] == "draw_no_bet":
        out.update(p_two=raw["a"] / total)
    else:
        out.update(p_two=raw["a"] / total, overround=np.nan)
        out["implied_ab"] = total
    if m["structure"] in ("two_sides_no_draw", "draw_no_bet") or m.get("book"):   # OddsPapi: the stake limit or back size
        out["liquidity"] = min(float(r["limit"]) for r in rows.values())
    if m["source"] == "kalshi":
        out["volume_pre"] = sum(float(l.loc[l["ts"] <= when, "volume"].sum()) for l in m["legs"].values())
    return out


# %% match keying


def fixtures():
    """cricsheet Tests plus the upcoming ESPN fixtures (same match ids), one row each: match_id, date, team1, team2."""
    d = pd.read_parquet(MATCHES, columns=["match_id", "date", "team1", "team2", "winner", "result"])
    d["date"] = pd.to_datetime(d["date"])
    if SCHEDULE.exists():
        fx = json.loads(SCHEDULE.read_text())["fixtures"]
        up = pd.DataFrame([{"match_id": str(f["id"]), "date": pd.Timestamp(f["date"]), "team1": f["A"], "team2": f["B"],
                            "winner": None, "result": None} for f in fx if f.get("A") in NATIONS and f.get("B") in NATIONS])
        d = pd.concat([d, up[~up["match_id"].isin(d["match_id"])]], ignore_index=True)
    return d


def key(m, fx, days=1.5):
    """cricsheet row for a market: same pair of sides and a start within `days` of the cricsheet date (whose date is
    local, so a start the evening before in UTC still matches). None if no or several candidates."""
    pair = {m["a"], m["b"]}
    c = fx[fx.apply(lambda r: {r.team1, r.team2} == pair, axis=1)]
    day = m["start"].tz_convert(None) if m["start"].tzinfo else m["start"]
    gap = (c["date"] + timedelta(hours=12) - day).abs()
    c = c[gap <= timedelta(days=days)]
    return c.iloc[0] if len(c) == 1 else None


def normalise(markets=None, fx=None, starts=None):
    """Long table (COLS): one row per matched market, source and state; and the unmatched markets. `start` is the
    earlier of the market's own start and ESPN's scheduled one (starts.py; `starts` maps match id to it), so the
    close is never a price from after either."""
    markets = all_markets() if markets is None else markets
    fx = fixtures() if fx is None else fx
    starts = st.load() if starts is None else starts
    rows, unmatched = [], []
    for m in markets:
        r = key(m, fx)
        if r is None:
            unmatched.append(dict(source=m["source"], market_id=m["market_id"], a=m["a"], b=m["b"], start=m["start"]))
            continue
        flip = r.team1 != m["a"]
        start = st.safe(m["start"], r.match_id, starts)
        for state, off in STATES.items():
            q = price(m, start + off)
            if q is None:
                continue
            pa, pb = (q["p_b"], q["p_a"]) if flip else (q["p_a"], q["p_b"])
            two = 1 - q["p_two"] if flip else q["p_two"]
            half = 1 - q["p_half"] if flip else q["p_half"]
            ra, rb = (q["raw_b"], q["raw_a"]) if flip else (q["raw_a"], q["raw_b"])
            rows.append(dict(match_id=r.match_id, source=m["source"], state=state, market_id=m["market_id"],
                             structure=m["structure"], team1=r.team1, team2=r.team2, start=start,
                             price_ts=q["price_ts"], age_min=round(q["age_min"], 1), p_team1=pa, p_team2=pb,
                             p_draw=q["p_d"], p_team1_two_way=two, p_team1_half=half, raw_team1=ra, raw_team2=rb,
                             raw_draw=q["raw_d"], overround=q["overround"],
                             spread=q["spread"],
                             liquidity=(m["volume_total"] if m["source"] == "polymarket" else
                                        q["volume_pre"] if m["source"] == "kalshi" else q["liquidity"]),
                             liquidity_unit={"betfair": "back size at best price (smaller side)",
                                             "kalshi": "contracts traded in the captured window to the price time",
                                             "polymarket": "event volume in USD over its whole life (no pre-match split)"}.get(
                                                 m["source"], "max stake at price"),
                             volume_total=m["volume_total"], volume_unit=m["volume_unit"]))
    out = pd.DataFrame(rows, columns=COLS)
    # one row per bookmaker and state: its three-way market when that has a price, else market 271
    out = out.assign(_o=(out["structure"] != "three_binary").astype(int)).sort_values(["start", "match_id", "source", "state", "_o"])
    second = out["market_id"].astype(str).str.contains("/") & out.duplicated(["match_id", "source", "state"])
    return out[~second].drop(columns="_o").reset_index(drop=True), pd.DataFrame(unmatched)


# %% forward snapshots: the current price of upcoming Tests


def book_mid(bids, asks):
    """Mid of the best bid and ask (price levels as dicts or [price, size] pairs, 0-1 or cents), or None."""
    val = lambda x: float(x["price"] if isinstance(x, dict) else x[0])
    b = max((val(x) for x in bids or []), default=None)
    a = min((val(x) for x in asks or []), default=None)
    if b is not None and b > 1 or a is not None and a > 1:
        b, a = (b / 100 if b is not None else None), (a / 100 if a is not None else None)
    return (b + a) / 2 if b is not None and a is not None and b < a else None


def kalshi_book(ob):
    """Yes mid from a Kalshi order book: yes bids, and yes asks as 1 - no bids."""
    ob = (ob or {}).get("orderbook_fp") or (ob or {}).get("orderbook") or {}
    yes = ob.get("yes_dollars") or ob.get("yes") or []
    no = ob.get("no_dollars") or ob.get("no") or []
    scale = 100 if any(float(x[0]) > 1 for x in yes + no) else 1
    asks = [[1 - float(x[0]) / scale, x[1]] for x in no]
    return book_mid([[float(x[0]) / scale, x[1]] for x in yes], asks)


def three(raw):
    """Proportional margin removal of {'a', 'b', 'd'} raw prices -> dict of probabilities and the two-way price."""
    t = sum(raw.values())
    p = {k: v / t for k, v in raw.items()}
    return dict(p_a=p["a"], p_b=p["b"], p_d=p.get("d", np.nan), p_two=p["a"] / (p["a"] + p["b"]), overround=t - 1)


def current():
    """The latest forward snapshot of each source, one row per upcoming Test and source, oriented to the fixture's
    team1 (cricsheet or ESPN schedule order)."""
    fx = fixtures()
    rows = []

    def add(src, a, b, start, at, q, note=""):
        m = key(dict(a=a, b=b, start=pd.Timestamp(start)), fx)
        if m is None:
            return
        flip = m.team1 != a
        rows.append(dict(match_id=m.match_id, source=src, team1=m.team1, team2=m.team2, start=pd.Timestamp(start),
                         at=pd.Timestamp(at), p_team1=q["p_b" if flip else "p_a"], p_team2=q["p_a" if flip else "p_b"],
                         p_draw=q["p_d"], p_team1_two_way=1 - q["p_two"] if flip else q["p_two"],
                         overround=q["overround"], in_play=pd.Timestamp(at) >= pd.Timestamp(start), note=note))

    snap = lambda src: sorted((RAW / src / "snapshots").glob("2*.json.gz"))
    if snap("kalshi"):
        rec = load(snap("kalshi")[-1])
        for e in rec["payload"]:
            ev = e["event"]
            ab = sides(ev.get("title"))
            raw = {}
            for mk in ev.get("markets", []):
                who = (mk.get("yes_sub_title") or "").strip()
                leg = "d" if who.lower().startswith(("draw", "tie")) else {ab[0]: "a", ab[1]: "b"}.get(nation(who))
                px = kalshi_book(e["orderbooks"].get(mk["ticker"]))
                if leg and px:
                    raw[leg] = px
            if len(raw) == 3:
                add("kalshi", *ab, kalshi_start(ev, ev["markets"][0]), rec["fetched_at"], three(raw), "order book mids")
    if snap("polymarket"):
        rec = load(snap("polymarket")[-1])
        for e in rec["payload"]:
            ev = e["event"]
            a, b, structure = poly_test(ev)
            raw = {}
            for mk in ev["markets"]:
                item = (mk.get("groupItemTitle") or "").strip()
                leg = "d" if item.lower() == "draw" else {a: "a", b: "b"}.get(nation(item))
                tok = json.loads(mk["clobTokenIds"])[json.loads(mk["outcomes"]).index("Yes")] if structure == "three_binary" else None
                px = book_mid(e["books"].get(tok, {}).get("bids"), e["books"].get(tok, {}).get("asks")) if tok else None
                if leg and px:
                    raw[leg] = px
            if len(raw) == 3:
                add("polymarket", a, b, poly_start(ev, ev["markets"][0]), rec["fetched_at"], three(raw), "order book mids")
    odds = sorted((RAW / "oddspapi" / "snapshots").glob("*_odds_*.json.gz"))
    latest = {}
    for p in odds:   # the latest per fixture
        latest[p.name.split("_odds_")[1]] = p
    for p in latest.values():
        rec = load(p)
        d = rec["payload"]
        fxr = {"participant1Name": None}
        names = [f for f in (RAW / "oddspapi").glob("fixtures_*.json.gz")]
        for f in names:
            for x in load(f)["payload"] or []:
                if x["fixtureId"] == d["fixtureId"]:
                    fxr = x
        ab = oddspapi_test(fxr)
        if not ab:
            continue
        bm = d.get("bookmakerOdds") or {}
        for book, src in (("pinnacle", "pinnacle"), ("betfair-ex", "betfair")):
            o = bm.get(book, {}).get("markets", {}).get(ODDSPAPI_RESULT[0], {}).get("outcomes", {})
            pr = [o.get(k, {}).get("players", {}).get("0", {}) for k in ODDSPAPI_RESULT[1]]
            if all(x.get("active") and x.get("price", 0) > 1 for x in pr):
                raw = {"a": 1 / pr[0]["price"], "b": 1 / pr[1]["price"]}
                q = dict(p_a=np.nan, p_b=np.nan, p_d=np.nan, p_two=raw["a"] / (raw["a"] + raw["b"]), overround=np.nan)
                add(src, *ab, d["startTime"], rec["fetched_at"], q,
                    f"two sides only; 1/odds sum {sum(raw.values()):.3f}; size {pr[0].get('limit')}/{pr[1].get('limit')}")
        # market 273 is the three-way result at the books that quote it: median of their margin-free prices
        tw = []
        for book, v in bm.items():
            o = v.get("markets", {}).get("273", {}).get("outcomes", {})
            pr = [o.get(k, {}).get("players", {}).get("0", {}) for k in ("273", "275", "274")]
            if all(x.get("active") and (x.get("price") or 0) > 1 for x in pr):
                tw.append(three({"a": 1 / pr[0]["price"], "b": 1 / pr[1]["price"], "d": 1 / pr[2]["price"]}))
        if tw:
            q = {k: float(np.median([t[k] for t in tw])) for k in tw[0]}
            add("oddspapi_1x2_median", *ab, d["startTime"], rec["fetched_at"], q, f"median of {len(tw)} books")
    return pd.DataFrame(rows)


# %% interface for the backtest harness

# Costs for a bet simulation, the IPL constants (models/ipl/market/score.py):
#   kalshi      taker fee KALSHI_FEE * price * (1 - price) per contract; buy at the ask = mid + spread / 2.
#   betfair     BETFAIR_COMMISSION on net winnings; the two-way price here is from best back prices already.
#   pinnacle    none beyond the quoted odds (the margin is in the price; back at 1 / implied).
#   polymarket  the history is a midpoint, so buying costs half the spread on top: POLY_HALF_SPREAD (0.5 cent)
#               is the IPL assumption; Test books seen on 11 December had 1 to 2 cent spreads (half: 0.5 to 1).
# Pinnacle and Betfair prices here leave out the draw, and a bet on a side loses if the Test is drawn: a bet
# simulation must compare the model's P(side wins), not its two-way probability, with 1 / odds.
from models.ipl.market.score import BETFAIR_COMMISSION, KALSHI_FEE, POLY_HALF_SPREAD  # noqa: E402,F401


def load_prices(state="close", path=None):
    """The normalised table for one information state, one row per match_id and source. Columns as COLS;
    probabilities oriented to cricsheet team1. state=None returns every state."""
    d = pd.read_csv(path or OUT / "prices.csv.gz", dtype={"match_id": str},
                    parse_dates=["start", "price_ts"])
    return d if state is None else d[d["state"] == state].reset_index(drop=True)


def write():
    OUT.mkdir(parents=True, exist_ok=True)
    table, unmatched = normalise()
    table.to_csv(OUT / "prices.csv.gz", index=False, float_format="%.5f")
    unmatched.to_csv(OUT / "unmatched.csv", index=False)
    return table, unmatched


if __name__ == "__main__":
    if "current" in __import__("sys").argv:
        c = current()
        c.to_csv(OUT / "current.csv", index=False, float_format="%.4f")
        print(c.to_string(index=False))
        raise SystemExit
    t, u = write()
    pd.set_option("display.width", 200)
    c = t[t["state"] == "close"]
    print(c.groupby("source")["match_id"].nunique())
    print(f"unmatched markets: {len(u)}")
    print(u.to_string(index=False) if len(u) else "")
