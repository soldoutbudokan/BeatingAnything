"""Raw capture of men's Test match-result markets: Kalshi and Polymarket (public read endpoints, no key) and, through
OddsPapi (free plan, key in ODDSPAPIKEY), Pinnacle and Betfair Exchange. Pinnacle's guest API is read for the
forward snapshot only.

Every response is saved verbatim with its fetch time under data/raw/markets/test/<source>/ so the normaliser
(prices.py) can change without re-fetching. What each source held on 2026-12-11 is in the docstring of prices.py
and in reports/cricket-test-market-coverage-2026-12-11.md.

A Test is three-way. Kalshi lists binary contracts per side plus a draw contract, except from May to early July
2026 when a draw settled both side contracts at $0.50. Polymarket lists three Yes/No markets in one event (side A,
side B, "Draw") since June 2025; its two earlier Test markets settle 50-50 on a draw. OddsPapi's history for
Pinnacle and Betfair Exchange holds the two sides of the three-way book without the draw.

OddsPapi requests are logged (without the key) to data/raw/markets/test/oddspapi/requests.jsonl; every response is
saved and never fetched again. Counted requests stop at ODDSPAPI_BUDGET.

python -m models.intl.market.collect kalshi|polymarket|oddspapi|oddspapi-books [--refresh]
python -m models.intl.market.collect snapshot [OddsPapi fixture ids | all] [--only=kalshi,polymarket,pinnacle,oddspapi]
python -m models.intl.market.collect archive|restore      (tracked copy at data/markets/test/raw_captures.tar)
"""
# %% imports
import gzip
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from beating.power import PINNACLE, PINNACLE_KEY   # guest API and the public key of its web client
from models.intl.config import ROOT

RAW = ROOT / "data" / "raw" / "markets" / "test"
KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
POLY_HISTORY = "https://data-api.polymarket.com/v2/prices-history"
ODDSPAPI = "https://api.oddspapi.io/v4"
KALSHI_SERIES = ("KXCRICKETTESTMATCH", "KXTESTMATCH")   # Dec 2025 - May 2026, then May 2026 on
POLY_SEARCH = ("cricket test", "test match", "world test championship", "test series")
ODDSPAPI_SPORT = 27                # cricket
ODDSPAPI_BOOKS = ("pinnacle", "betfair-ex")
# market 271 is the match winner: outcome 271 is participant 1, 272 participant 2. For Tests neither Pinnacle nor
# Betfair Exchange carries the draw through OddsPapi (outcome 273 returns 404), so these are two sides of a
# three-way book with the draw missing.
ODDSPAPI_RESULT = ("271", ("271", "272"))
ODDSPAPI_COOLDOWN = 5.2            # seconds between /historical-odds requests
ODDSPAPI_BUDGET = 40               # counted requests this module may make in total
# fixtures by sport are served ten days at a time: these windows cover every Test start from January to
# December 2026 (cricsheet dates, Kalshi and Polymarket listings) with the gaps between Test periods left out
ODDSPAPI_WINDOWS = ("2026-01-03", "2026-05-07", "2026-05-26", "2026-06-05", "2026-06-16", "2026-06-27", "2026-07-24",
                    "2026-08-12", "2026-08-21", "2026-09-08", "2026-10-08", "2026-10-17", "2026-10-26", "2026-11-04",
                    "2026-11-14", "2026-11-26", "2026-12-08")
PAUSE = 1.0                        # seconds between other requests (Kalshi answers 429 under a faster pace)
CANDLE_SPAN = 2 * 86400            # seconds of one-minute candles per Kalshi request
PRE = 4 * 86400                    # price history kept from this long before the start ...
KALSHI_PRE = 25 * 3600             # (Kalshi: this long)
POST = 3600                        # ... to this long after it

# Test-playing men's sides as cricsheet names them, and the spellings the markets use
NATIONS = ["Afghanistan", "Australia", "Bangladesh", "England", "India", "Ireland", "New Zealand", "Pakistan",
           "South Africa", "Sri Lanka", "West Indies", "Zimbabwe"]
ALIASES = {"SA": "South Africa", "NZ": "New Zealand", "WI": "West Indies", "SL": "Sri Lanka", "Eng": "England",
           "Aus": "Australia", "Ind": "India", "Pak": "Pakistan", "Ban": "Bangladesh", "Zim": "Zimbabwe",
           "Ire": "Ireland", "Afg": "Afghanistan"}
NOT_SENIOR = re.compile(r"\bwomen\b|\bunder-?\s?19|\bu-?19\b|\byouth\b|\b[a-z ]+ a\b|\blions\b|\bxi\b|\bemerging\b|"
                        r"unofficial|\bA Team\b|\bwolves\b|\bacademy\b", re.I)


def nation(text):
    """Canonical Test nation for an outcome or side name, or None (A sides, women, U19 and XIs are None)."""
    t = (text or "").strip().rstrip(".").strip()
    for n in NATIONS:
        if t.lower() == n.lower():
            return n
    return ALIASES.get(t)


def sides(title):
    """The two nations in a title such as 'Test Match: Australia vs New Zealand'; None unless both are senior."""
    if NOT_SENIOR.search(title or ""):
        return None
    t = (title or "").split(":")[-1]
    t = re.sub(r"\(.*?\)|-\s*\d\w* Test.*$|\bTest( Match)?\b", "", t, flags=re.I)
    parts = re.split(r"\s+vs?\.?\s+", t.strip(), flags=re.I)
    if len(parts) != 2:
        return None
    a, b = nation(parts[0]), nation(parts[1])
    return (a, b) if a and b and a != b else None


# %% http and storage


def get(url, params=None, tries=10):
    """JSON from a public endpoint, backing off on 429 and server errors."""
    if params:
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    req = urllib.request.Request(url, headers={"User-Agent": "research-client", "Accept": "application/json",
                                               "Accept-Encoding": "gzip"})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                body = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
            time.sleep(PAUSE)
            return json.loads(body)
        except urllib.error.HTTPError as e:
            if e.code != 429 and e.code < 500:
                raise
            print(f"{e.code} {url.split('?')[0]} (try {attempt + 1})", file=sys.stderr, flush=True)
            time.sleep(min(3.0 * 2 ** attempt, 90))   # Kalshi's public limit is shared with anything else on this IP
        except (urllib.error.URLError, TimeoutError):
            time.sleep(min(3.0 * 2 ** attempt, 90))
    raise RuntimeError(f"gave up on {url}")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save(source, name, url, payload, gz=True, root=None):
    d = (root or RAW) / source
    (d / name).parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"fetched_at": now(), "url": url, "payload": payload})
    p = d / (f"{name}.json.gz" if gz else f"{name}.json")
    p.write_bytes(gzip.compress(text.encode())) if gz else p.write_text(text)
    return p


def load(path):
    """A saved capture, gzipped or not."""
    return json.loads(gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_text())


def epoch(iso):
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


# %% Kalshi: events (every status) -> markets (live or historical) -> one-minute candles to the first ball


def kalshi_start(ev, mk):
    """Scheduled start (UTC) from the event ticker's US Eastern time (KXTESTMATCH-26NOV261700INDNZ), else from the
    rules text ('originally scheduled for Nov 26, 2026 at 5:00 PM EST'). None if neither gives a time."""
    from zoneinfo import ZoneInfo
    et = ZoneInfo("America/New_York")
    m = re.match(r"^[A-Z0-9]+-(\d{2}[A-Z]{3}\d{2})(\d{4})[A-Z]", ev["event_ticker"])
    if m:
        t = datetime.strptime(m.group(1) + m.group(2), "%y%b%d%H%M")
        return t.replace(tzinfo=et).astimezone(timezone.utc)
    m = re.search(r"scheduled for (\w+) (\d{1,2}), (\d{4}) at (\d{1,2}:\d{2}) ?([AP]M)", mk.get("rules_primary") or "")
    if m:
        text = f"{m.group(1)[:3]} {m.group(2)} {m.group(3)} {m.group(4)} {m.group(5)}"
        return datetime.strptime(text, "%b %d %Y %I:%M %p").replace(tzinfo=et).astimezone(timezone.utc)
    # the four December 2025 - January 2026 events give only a date; their expected expiration is the first ball plus
    # three hours (checked against the Adelaide, Melbourne, Sydney and Mount Maunganui start times)
    if mk.get("expected_expiration_time"):
        t = datetime.fromisoformat(mk["expected_expiration_time"].replace("Z", "+00:00")) - timedelta(hours=3)
        d = re.match(r"^[A-Z0-9]+-(\d{2}[A-Z]{3}\d{2})", ev["event_ticker"])
        if d and abs((t.replace(tzinfo=None) - datetime.strptime(d.group(1), "%y%b%d")).days) <= 1:
            return t
    return None


def kalshi_events(series=None):
    events, seen = [], set()
    for st in series or KALSHI_SERIES:
        for status in (None, "settled", "closed", "open", "unopened"):   # the unfiltered list omits some settled events
            cursor = None
            while True:
                r = get(f"{KALSHI}/events", {"series_ticker": st, "status": status, "limit": 200, "cursor": cursor})
                for e in r.get("events", []):
                    if e["event_ticker"] not in seen:
                        seen.add(e["event_ticker"])
                        events.append(e)
                cursor = r.get("cursor")
                if not cursor or not r.get("events"):
                    break
    return events


def kalshi(refresh=False):
    p = RAW / "kalshi" / "events.json.gz"
    if p.exists() and not refresh and time.time() - p.stat().st_mtime < 6 * 3600:
        events = load(p)["payload"]   # listed within six hours: the public limit is tight, so reuse it
    else:
        events = kalshi_events()
        save("kalshi", "events", f"{KALSHI}/events?series_ticker={'|'.join(KALSHI_SERIES)}", events)
    tests = [e for e in events if sides(e.get("title"))]
    n = 0
    for ev in tests:
        et = ev["event_ticker"]
        path = RAW / "kalshi" / f"event_{et}.json.gz"
        if path.exists() and not refresh and load(path)["payload"]["settled"]:
            continue
        try:
            out, hist = kalshi_event(ev)
        except RuntimeError as e:   # rate limited past the back-off: leave it for the next run
            print(f"kalshi {et}: {e}")
            continue
        settled = bool(out) and all(m["market"].get("status") in ("finalized", "settled") for m in out)
        save("kalshi", f"event_{et}", f"{KALSHI}/markets?event_ticker={et}",
             {"event": ev, "historical": bool(hist), "settled": settled, "markets": out})
        n += 1
    print(f"kalshi: {len(events)} events, {len(tests)} men's Tests, {n} captured")


def kalshi_event(ev):
    """Markets of one event with one-minute candles from 25 hours before the start to an hour after."""
    et = ev["event_ticker"]
    live = get(f"{KALSHI}/markets", {"event_ticker": et, "limit": 200}).get("markets", [])
    hist = [] if live else get(f"{KALSHI}/historical/markets", {"event_ticker": et, "limit": 200}).get("markets", [])
    out = []
    for mk in live or hist:
        series = et.split("-")[0]
        base = (f"{KALSHI}/historical/markets/{mk['ticker']}/candlesticks" if hist
                else f"{KALSHI}/series/{series}/markets/{mk['ticker']}/candlesticks")
        start = kalshi_start(ev, mk)
        a = epoch(mk["open_time"])
        end = min(epoch(mk["close_time"]), int(time.time()),
                  int(start.timestamp()) + POST if start else epoch(mk["close_time"]))
        # one request per contract: the day before the first ball (the public rate limit is tight); the first
        # captures kept up to five days
        a = max(a, end - KALSHI_PRE - POST)
        candles = []
        while a < end:
            b = min(a + CANDLE_SPAN, end)
            candles += get(base, {"start_ts": a, "end_ts": b, "period_interval": 1}).get("candlesticks", [])
            a = b + 60
        out.append({"market": mk, "candles_url": base, "candlesticks": candles})
    return out, hist


# %% Polymarket: cricket tag and search -> Test events -> CLOB minute price history per outcome token


def poly_events(closed=("true", "false")):
    """Every event under the cricket tag (keyset paging) and every search hit for the Test queries."""
    events, seen = [], set()

    def add(rows):
        new = [e for e in rows if e["id"] not in seen]
        seen.update(e["id"] for e in new)
        events.extend(new)
        return new

    for c in closed:
        cursor = None
        while True:
            r = get(f"{GAMMA}/events/keyset", {"tag_slug": "cricket", "closed": c, "limit": 50, "after_cursor": cursor})
            new = add(r.get("events", []))
            cursor = r.get("next_cursor")
            if not cursor or not new:
                break
    for q in POLY_SEARCH:
        for status in ("closed", "active") if "true" in closed else ("active",):
            page = 1
            while True:
                r = get(f"{GAMMA}/public-search", {"q": q, "events_status": status, "limit_per_type": 50, "page": page})
                add(r.get("events") or [])
                if not (r.get("pagination") or {}).get("hasMore") or page >= 10:
                    break
                page += 1
    return events


def poly_test(ev):
    """(side A, side B, structure) for a senior men's Test result event, else None. Structure is 'three_binary'
    (one Yes/No market per side and the draw) or 'two_way_half' (one market; a draw settles 50-50)."""
    title = ev.get("title") or ""
    if NOT_SENIOR.search(title) or re.search(r"more markets|top batter|toss|series winner|winner of", title, re.I):
        return None
    ms = ev.get("markets") or []
    items = [(m.get("groupItemTitle") or "").strip() for m in ms]
    if len(ms) == 3 and sum(i.lower() == "draw" for i in items) == 1:
        teams = [nation(i) for i in items if i.lower() != "draw"]
        if all(teams) and teams[0] != teams[1]:
            ab = sides(title)
            return (*(ab or teams), "three_binary")
    if len(ms) == 1:
        outs = json.loads(ms[0].get("outcomes") or "[]")
        text = (title + " " + (ms[0].get("description") or "")).lower()
        if len(outs) == 2 and all(nation(o) for o in outs) and re.search(r"\btest\b", text):
            return nation(outs[0]), nation(outs[1]), "two_way_half"
    return None


def poly_start(ev, mk):
    """Scheduled start (UTC): gameStartTime, else 'scheduled to begin June 11, 2025, at 5:30 AM ET' in the rules."""
    from zoneinfo import ZoneInfo
    for m in [mk] + (ev.get("markets") or []):
        if m.get("gameStartTime"):
            return datetime.fromisoformat(m["gameStartTime"].replace(" ", "T").replace("+00", "+00:00"))
    for text in [mk.get("description") or ""] + [m.get("description") or "" for m in ev.get("markets") or []]:
        g = re.search(r"begin (?:on )?(\w+ \d{1,2}, \d{4}),? at (\d{1,2}:\d{2}) ?([AP]M) ?(ET|UTC|GMT)", text)
        if g:
            t = datetime.strptime(f"{g.group(1)} {g.group(2)} {g.group(3)}", "%B %d, %Y %I:%M %p")
            tz = ZoneInfo("America/New_York") if g.group(4) == "ET" else timezone.utc
            return t.replace(tzinfo=tz).astimezone(timezone.utc)
    if ev.get("startTime"):
        return datetime.fromisoformat(ev["startTime"].replace("Z", "+00:00"))
    return None


def poly_history(token, start=None, end=None):
    """Price history of one outcome token from data-api.polymarket.com/v2/prices-history (the CLOB endpoint was
    retired in 2026). Rows are {timestamp, price, resolution_seconds}: the book midpoint per bucket, buckets of
    one to five minutes for recent markets and three to twelve hours for 2025 ones. Paged by cursor."""
    p = {"token_id": token, **({"start": start, "end": end} if start else {"interval": "max"})}
    rows, cursor = [], None
    while True:
        r = get(POLY_HISTORY, dict(p, cursor=cursor))
        rows += r.get("data", [])
        cursor = (r.get("pagination") or {}).get("next_cursor")
        if not cursor or not (r.get("pagination") or {}).get("has_more"):
            return rows


def polymarket(refresh=False):
    p = RAW / "polymarket" / "events.json.gz"
    if p.exists() and not refresh:
        tests = load(p)["payload"]   # the event search takes minutes (about 11,000 cricket events)
    else:
        events = poly_events()
        tests = [e for e in events if poly_test(e)]
        save("polymarket", "events", f"{GAMMA}/events/keyset?tag_slug=cricket + /public-search?q={'|'.join(POLY_SEARCH)}",
             tests)   # only the Test events are kept: the full cricket list is about 180 MB
    n = 0
    for ev in tests:
        path = RAW / "polymarket" / f"event_{ev['id']}.json.gz"
        had = load(path)["payload"] if path.exists() else {}
        if had.get("history_source") == POLY_HISTORY and (had["event"].get("closed") or (ev.get("closed") and not refresh)):
            continue   # a closed event's buckets only get coarser with age (5 minutes became 30 in two months): keep the first capture
        ms = ev["markets"]
        start = poly_start(ev, ms[0])
        hist = {}
        for mk in ms:
            for tok in json.loads(mk.get("clobTokenIds") or "[]"):
                if start is None:
                    hist[tok] = poly_history(tok)
                else:
                    a, b = int(start.timestamp()) - PRE, min(int(start.timestamp()) + POST, int(time.time()))
                    hist[tok] = poly_history(tok, a, b)
        save("polymarket", f"event_{ev['id']}", f"{POLY_HISTORY}?token_id=<each outcome token>&start&end",
             {"event": ev, "start": start.isoformat() if start else None, "history": hist,
              "history_source": POLY_HISTORY})
        n += 1
    print(f"polymarket: {len(tests)} men's Tests, {n} saved")


# %% OddsPapi: counted catalogue requests (logged and budgeted), then uncounted historical odds


def oddspapi_log():
    p = RAW / "oddspapi" / "requests.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def oddspapi_get(path, params, counted, name, retry=True):
    """One OddsPapi request: logged without the key, saved verbatim, never repeated once saved."""
    out = RAW / "oddspapi" / f"{name}.json.gz"
    if out.exists():
        return load(out)["payload"]
    if counted and sum(r["counted"] for r in oddspapi_log()) >= ODDSPAPI_BUDGET:
        raise RuntimeError("OddsPapi counted-request budget reached")
    if counted:
        time.sleep(1.5)   # /fixtures has its own short cooldown
    url = f"{ODDSPAPI}/{path}?" + urllib.parse.urlencode(params)
    entry = {"at": now(), "url": url, "counted": counted, "name": name}
    try:
        req = urllib.request.Request(url + "&apiKey=" + urllib.parse.quote(os.environ["ODDSPAPIKEY"]),
                                     headers={"User-Agent": "research-client", "Accept": "application/json",
                                              "Accept-Encoding": "gzip"})
        with urllib.request.urlopen(req, timeout=90) as r:
            body = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            entry["status"] = r.status
        payload = json.loads(body)
    except urllib.error.HTTPError as e:   # the exception's url carries the key: keep only code and body
        body = e.read()
        if body[:2] == b"\x1f\x8b":
            body = gzip.decompress(body)
        entry["status"] = e.code
        entry["error"] = body[:500].decode(errors="replace")
        payload = None
    (RAW / "oddspapi" / "snapshots").mkdir(parents=True, exist_ok=True)
    with open(RAW / "oddspapi" / "requests.jsonl", "a") as f:
        f.write(json.dumps(entry) + "\n")
    if payload is None and entry["status"] == 429 and retry:   # cooldown: wait as told, once
        time.sleep(float(re.search(r'"retryMs":(\d+)', entry["error"]).group(1)) / 1000 + 1.0)
        return oddspapi_get(path, params, counted, name, retry=False)
    if payload is None and entry["status"] == 404 and not counted:
        payload = {"_status": 404, "_error": entry["error"]}   # no odds held: saved so it is not asked again
    if payload is None:
        raise RuntimeError(f"OddsPapi {path} {entry['status']}: {entry['error']}")
    save("oddspapi", name, url, payload)
    return payload


def oddspapi_tournaments():
    """The cricket tournament list (about 100 Test series slugs, most reused across years). Discovery only."""
    return oddspapi_get("tournaments", {"sportId": ODDSPAPI_SPORT}, True, "tournaments_27")


def oddspapi_history(fid, book, outcome=None, stamp=None):
    """Every price change for one fixture at one book (Betfair Exchange: one outcome per request). A fixture not yet
    finished is saved under snapshots/<stamp>_ so that a later run captures it again."""
    p = {"fixtureId": fid, "bookmakers": book}
    if outcome is not None:
        p["outcomeId"] = outcome
    name = (f"snapshots/{stamp}_" if stamp else "") + f"history_{fid}_{book}" + (f"_{outcome}" if outcome is not None else "")
    if (RAW / "oddspapi" / f"{name}.json.gz").exists():
        return load(RAW / "oddspapi" / f"{name}.json.gz")["payload"]
    time.sleep(ODDSPAPI_COOLDOWN)
    return oddspapi_get("historical-odds", p, False, name)


def oddspapi_fixtures_window(start):
    """Every cricket fixture starting in the ten days from `start` (the API refuses longer spans by sport)."""
    a = datetime.fromisoformat(start).replace(tzinfo=timezone.utc)
    b = a + timedelta(days=9, hours=23)
    return oddspapi_get("fixtures", {"sportId": ODDSPAPI_SPORT, "from": a.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                     "to": b.strftime("%Y-%m-%dT%H:%M:%SZ")}, True, f"fixtures_27_{start}")


def oddspapi_test(fx):
    """(side 1, side 2) for a senior men's Test fixture, else None."""
    slug = (fx.get("tournamentSlug") or fx.get("tournamentName") or "").lower()
    ab = (nation(fx.get("participant1Name")), nation(fx.get("participant2Name")))
    if not all(ab) or ab[0] == ab[1] or NOT_SENIOR.search(slug.replace("-", " ")):
        return None
    return ab if ("test" in slug or "ashes" in slug) else None


def oddspapi(refresh=False):
    """Ten-day fixture windows covering every 2026 Test start -> Test fixtures -> Pinnacle and Betfair Exchange
    histories (uncounted, five-second cooldown). Betfair needs one request per outcome."""
    n, seen = 0, set()
    for w in ODDSPAPI_WINDOWS:
        for fx in oddspapi_fixtures_window(w):
            if fx["fixtureId"] in seen or not oddspapi_test(fx) or fx.get("statusId") != 2:
                continue   # the free plan serves history for finished fixtures only (403 otherwise)
            seen.add(fx["fixtureId"])
            oddspapi_history(fx["fixtureId"], "pinnacle")
            for o in ODDSPAPI_RESULT[1]:
                oddspapi_history(fx["fixtureId"], "betfair-ex", o)
            n += 1
    # fixtures listed as upcoming in an earlier fixture list and started more than six days ago: finished by now
    for fx in oddspapi_upcoming():
        if fx["fixtureId"] in seen or pd_ts(fx["startTime"]) > datetime.now(timezone.utc) - timedelta(days=6):
            continue
        try:
            oddspapi_history(fx["fixtureId"], "pinnacle")
            for o in ODDSPAPI_RESULT[1]:
                oddspapi_history(fx["fixtureId"], "betfair-ex", o)
            n += 1
        except RuntimeError as e:   # 403 while the fixture is not marked finished
            print(f"{fx['fixtureId']}: {e}")
    counted = sum(r["counted"] for r in oddspapi_log())
    print(f"oddspapi: {n} Test fixtures captured, {counted} counted requests so far")


def pd_ts(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


# %% OddsPapi: the other bookmakers that keep a Test's result history (found 2026-12-20)
# /historical-odds takes at most three bookmakers a request. Market 273 is the three-way result with the draw
# (outcomes 273 side 1, 274 draw, 275 side 2). Market 271 at these books is either the same book with the draw
# left out (Kambi: Unibet, BetRivers, Proline+, LeoVegas) or a draw-no-bet price (DraftKings, Betsson); prices.py
# tells them apart. Left out: Caesars (the William Hill book again), Fanatics (PointsBet's), the Betfair mirrors
# (Orbit, SharpXch, Piwi247, Fair999), and books with no Test result history (FanDuel, BetMGM, Betway, bwin,
# Stake, Cloudbet, Sky Bet, SBOBET).
ODDSPAPI_BOOK_GROUPS = (("ladbrokes", "betsson", "williamhill-nj"), ("pointsbet.com.au", "coral", "betonline.ag"),
                        ("draftkings", "prolineplus", "betrivers"), ("unibet", "paddypower", "bet365"),
                        ("dafabet", "tabtouch", "1xbet"), ("marathonbet", "bovada.lv", "888sport"),
                        ("betmgm.co.uk", "leovegas", "unibet.com.au"))


def oddspapi_group_history(fid, group):
    """Every price change of one fixture at up to three bookmakers, every market (uncounted, five-second cooldown).
    Saved verbatim under books/; a 404 (none of the three holds odds) is saved too."""
    name = f"books/history_{fid}_{'+'.join(group)}"
    if (RAW / "oddspapi" / f"{name}.json.gz").exists():
        return load(RAW / "oddspapi" / f"{name}.json.gz")["payload"]
    (RAW / "oddspapi" / "books").mkdir(parents=True, exist_ok=True)
    time.sleep(ODDSPAPI_COOLDOWN)
    return oddspapi_get("historical-odds", {"fixtureId": fid, "bookmakers": ",".join(group)}, False, name)


def oddspapi_finished():
    """Finished Test fixtures from every saved fixture list (the latest listing of each fixture wins), plus the
    ones an earlier list showed as upcoming that started more than six days ago."""
    out = {}
    for p in sorted((RAW / "oddspapi").glob("fixtures_*.json.gz"), key=lambda p: load(p)["fetched_at"]):
        for fx in load(p)["payload"] or []:
            if oddspapi_test(fx):
                out[fx["fixtureId"]] = fx
    done = datetime.now(timezone.utc) - timedelta(days=6)
    return sorted((f for f in out.values() if f.get("statusId") == 2 or pd_ts(f["startTime"]) < done),
                  key=lambda f: f["startTime"])


def oddspapi_books(refresh=False, groups=ODDSPAPI_BOOK_GROUPS):
    """The result history of every finished Test fixture at the other bookmakers, three a request."""
    n = 0
    for fx in oddspapi_finished():
        for g in groups:
            try:
                oddspapi_group_history(fx["fixtureId"], g)
                n += 1
            except RuntimeError as e:   # 403 while a fixture is not marked finished, or a restricted bookmaker
                print(f"{fx['fixtureId']} {'+'.join(g)}: {str(e)[:160]}", flush=True)
    print(f"oddspapi books: {n} group histories held")


# %% forward snapshot: current prices for upcoming Tests from every source


def snapshot(refresh=False, odds_fixtures=(), sources=("kalshi", "polymarket", "pinnacle", "oddspapi")):
    """Kalshi and Polymarket open Test markets with their order books, Pinnacle guest prices and, for the OddsPapi
    fixture ids given (or "all"), current OddsPapi odds (one counted request each: the free plan serves history
    only once a fixture is finished). One file per source per run under <source>/snapshots/<stamp>."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    said = []
    if "kalshi" in sources:
        rows = []
        for st in KALSHI_SERIES:
            r = get(f"{KALSHI}/events", {"series_ticker": st, "status": "open", "with_nested_markets": "true", "limit": 200})
            for ev in r.get("events", []):
                if sides(ev.get("title")):
                    books = {m["ticker"]: get(f"{KALSHI}/markets/{m['ticker']}/orderbook") for m in ev.get("markets", [])}
                    rows.append({"event": ev, "orderbooks": books})
        save("kalshi", f"snapshots/{stamp}", f"{KALSHI}/events?status=open&with_nested_markets=true + orderbooks", rows)
        said.append(f"kalshi {len(rows)} open Tests")
    if "polymarket" in sources:
        pe = []
        for ev in poly_events(closed=("false",)):
            if poly_test(ev) and not ev.get("closed"):
                books = {}
                for mk in ev["markets"]:
                    for tok in json.loads(mk.get("clobTokenIds") or "[]"):
                        try:
                            books[tok] = get(f"{CLOB}/book", {"token_id": tok})
                        except urllib.error.HTTPError as e:
                            books[tok] = {"error": e.code}
                pe.append({"event": ev, "books": books})
        save("polymarket", f"snapshots/{stamp}", f"{GAMMA} open Test events + {CLOB}/book", pe)
        said.append(f"polymarket {len(pe)} open Tests")
    if "pinnacle" in sources:
        try:
            d = pinnacle_cricket()
            save("pinnacle", f"snapshots/{stamp}", f"{PINNACLE}/sports/{PINNACLE_CRICKET}/matchups + markets/straight", d)
            said.append(f"pinnacle {len(d['matchups'])} cricket matchups")
        except Exception as e:   # the guest API is best effort
            said.append(f"pinnacle failed: {e}")
    if "oddspapi" in sources and odds_fixtures:   # current odds: a counted request per fixture on the free plan
        n = 0
        for fx in oddspapi_upcoming():
            if fx["fixtureId"] in odds_fixtures or "all" in odds_fixtures:
                oddspapi_get("odds", {"fixtureId": fx["fixtureId"]}, True, f"snapshots/{stamp}_odds_{fx['fixtureId']}")
                n += 1
        said.append(f"oddspapi {n} fixtures")
    print(f"snapshot {stamp}: " + ", ".join(said))
    return stamp


def oddspapi_upcoming(fixtures_from=None):
    """Test fixtures not yet finished, from every saved fixture list. New fixture lists cost counted requests:
    oddspapi_tournament_fixtures(tid) for a series' tournament, at most weekly."""
    out = {}
    for p in sorted((RAW / "oddspapi").glob("fixtures_*.json.gz")):
        for fx in load(p)["payload"] or []:
            if oddspapi_test(fx) and fx.get("statusId") in (0, 1) and fx["fixtureId"] not in out:
                out[fx["fixtureId"]] = fx
    return sorted(out.values(), key=lambda f: f["startTime"])


def oddspapi_tournament_fixtures(tid):
    """Fixtures of one tournament from today on (one counted request, saved with today's date)."""
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    until = (datetime.now(timezone.utc) + timedelta(days=120)).strftime("%Y-%m-%dT00:00:00Z")
    return oddspapi_get("fixtures", {"tournamentId": tid, "from": f"{day}T00:00:00Z", "to": until}, True,
                        f"fixtures_t{tid}_{day}")


PINNACLE_CRICKET = 8   # Pinnacle's sport id for cricket


def pinnacle_cricket():
    """Pinnacle guest API: every cricket matchup and its straight markets (moneyline includes the draw)."""
    h = {"User-Agent": "Mozilla/5.0", "Accept": "application/json", "X-Api-Key": PINNACLE_KEY}

    def pget(path):
        req = urllib.request.Request(f"{PINNACLE}/{path}", headers=h)
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())

    matchups = pget(f"sports/{PINNACLE_CRICKET}/matchups")
    markets = pget(f"sports/{PINNACLE_CRICKET}/markets/straight")
    return {"matchups": matchups, "markets": markets}


# %% a tracked copy of the raw captures (data/raw is gitignored and this container is ephemeral)


def archive(raw=None):
    """data/raw/markets/<name>/ -> data/markets/<name>/raw_captures.tar (members are already gzipped). The default
    is the Test captures; odi.py passes its own directory."""
    import tarfile
    raw = raw or RAW
    out = ROOT / "data" / "markets" / raw.name / "raw_captures.tar"
    out.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(out, "w") as tar:
        for p in sorted(raw.rglob("*")):
            if p.is_file():
                tar.add(p, arcname=str(p.relative_to(raw.parent)))
    print(f"{out.relative_to(ROOT)}: {out.stat().st_size / 1e6:.1f} MB")


def restore(raw=None):
    """Unpack the tracked copy into data/raw/markets/ (existing files are kept)."""
    import tarfile
    raw = raw or RAW
    with tarfile.open(ROOT / "data" / "markets" / raw.name / "raw_captures.tar") as tar:
        for m in tar.getmembers():
            if m.isfile() and not (raw.parent / m.name).exists():
                tar.extract(m, raw.parent, filter="data")


if __name__ == "__main__":
    if sys.argv[1] == "snapshot":   # snapshot [oddspapi fixture ids | all] [--only=kalshi,polymarket,...]
        only = [a.split("=", 1)[1].split(",") for a in sys.argv[2:] if a.startswith("--only=")]
        snapshot(odds_fixtures=tuple(a for a in sys.argv[2:] if not a.startswith("--")),
                 **({"sources": tuple(only[0])} if only else {}))
    else:
        {"kalshi": kalshi, "polymarket": polymarket, "oddspapi": oddspapi, "oddspapi-books": oddspapi_books,
         "archive": lambda refresh: archive(), "restore": lambda refresh: restore()}[sys.argv[1]](refresh="--refresh" in sys.argv)
