"""Weekly capture of cricket prediction-market prices (Polymarket, Kalshi; Tests, ODIs, IPL) into a tracked,
append-only store. No key is needed. .github/workflows/cricket-market-capture.yml runs it.

Why: Polymarket serves coarser history for a closed event as it ages (5-minute buckets for about two months, then
30 minutes, then 3 hours; reports/cricket-odds-sources-2026-12-20.md). A price not saved in time cannot be rebuilt.

The store, data/markets/captures/:
  shards/<UTC stamp>.tar   one per run that captured something. Members are gzipped JSON, {"fetched_at", "url",
                           "payload"}, in the layout the collectors write (collect.py, odi.py, models/ipl/market):
                             test/<source>/event_<id>.json.gz, odi/<source>/event_<id>.json.gz,
                             ipl/polymarket/market_<id>.json.gz, ipl/kalshi/event_<ticker>.json.gz
                           A shard is written once and never opened for writing again.
  manifest.csv             one line per stored member, appended only: member, sport, source, key, final, sha256 (of
                           the member's bytes), content (hash of what the capture holds, fetch time left out),
                           bytes, fetched_at, shard.
The Test and ODI captures made before this module (data/markets/{test,odi}/raw_captures.tar) are indexed in the
manifest under their own path and are not copied.

A capture is final when the market has closed (Polymarket) or settled (Kalshi). A closed Polymarket market whose
history came back empty is not final: it is asked for again while it is listed. A final member is never fetched
again. A market still open is stored again only when its prices or its status changed, as a new member in a new
shard; the latest row of a member in the manifest is the current one.

One run: list Polymarket's open cricket events and those closed with an end date inside the look-back (75 days;
Polymarket sets the end date a week after the match), list Kalshi's cricket series, and fetch every Test, ODI
(between Test nations) and IPL result market that is not held as final. A source that stays rate limited is left
for the next run: nothing about it is written, so the next run starts where this one stopped. A request backs off
for about three minutes, and none is made once the run's minutes are used. A broken connection or a bad answer
costs one market, not the run. What was fetched is always written.

python -m models.intl.market.capture run [--minutes=40] [--lookback=75] [--only=polymarket,kalshi] [--sports=test,odi,ipl] [--store=DIR]
python -m models.intl.market.capture verify [--store=DIR]     every stored member against its manifest hash
python -m models.intl.market.capture status [--store=DIR]     counts and bytes held
python -m models.intl.market.capture check                    exit 1 if the last run could not list a source
python -m models.intl.market.capture restore [--force]        unpack the current members into data/raw/markets/
"""
# %% imports
import csv
import gzip
import hashlib
import http.client
import io
import json
import os
import re
import sys
import tarfile
import time
import urllib.error
import zlib
from datetime import datetime, timedelta, timezone

from models.intl.config import ROOT
from models.intl.market import collect as c
from models.intl.market import odi

STORE = ROOT / "data" / "markets" / "captures"
BASE = {s: ROOT / "data" / "markets" / s / "raw_captures.tar" for s in ("test", "odi")}
RAW_OUT = ROOT / "data" / "raw" / "markets"
LAST_RUN = RAW_OUT / "capture" / "last_run.json"       # git-ignored: what the last run did
FIELDS = ["member", "sport", "source", "key", "final", "sha256", "content", "bytes", "fetched_at", "shard"]
SPORTS = ("test", "odi", "ipl")
KALSHI_SERIES = {"test": c.KALSHI_SERIES, "odi": odi.KALSHI_SERIES, "ipl": ("KXIPLGAME",)}
POLY_TAGS = ("cricket", "ipl")
LOOKBACK_DAYS = 75           # closed Polymarket events are listed this far back (by end date)
IPL_PRE, IPL_POST = 2 * 86400, 6 * 3600    # the IPL collector's Polymarket window around the first ball
GIVE_UP_AFTER = 2            # failures in a row before a source is left for the next run
TRIES = 6                    # per request: about three minutes of back-off on 429, then the request has failed
READ_TRIES = 3               # per request: a connection that breaks while the answer is read is asked again
# what one request can raise besides RuntimeError (collect.get gave up): a refusal (HTTPError), a broken connection
# or a bad gzip body (OSError), a short or malformed answer (HTTPException, EOFError, zlib.error, ValueError)
NET_ERRORS = (OSError, http.client.HTTPException, EOFError, zlib.error)
NOT_IPL = re.compile(r"\bwomen|\bwpl\b", re.I)    # the Women's Premier League shares three franchise names


def own(shard):
    """True for a shard of this store; False for an earlier tar indexed in place."""
    return shard.startswith("shards/")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def content_hash(obj):
    return sha(json.dumps(obj, sort_keys=True).encode())[:16]


# %% the store: an append-only manifest over write-once shards


class Store:
    def __init__(self, root=None):
        self.root = root or STORE
        self.manifest = self.root / "manifest.csv"
        self.shards = self.root / "shards"
        self.rows = []
        if self.manifest.exists():
            with open(self.manifest, newline="") as f:
                self.rows = list(csv.DictReader(f))
        self.last = {r["member"]: r for r in self.rows}    # the latest row of each member
        self.staged = {}                                   # member -> (bytes, row), written by commit()

    def is_final(self, member):
        return self.last.get(member, {}).get("final") == "1" or (member in self.staged and self.staged[member][1]["final"] == "1")

    def same(self, member, content):
        return self.last.get(member, {}).get("content") == content

    def stage(self, member, key, final, url, payload, content):
        sport, source = member.split("/")[:2]
        at = c.now()
        data = gzip.compress(json.dumps({"fetched_at": at, "url": url, "payload": payload}).encode(), mtime=0)
        self.staged[member] = (data, dict(member=member, sport=sport, source=source, key=str(key), final=str(int(final)),
                                          sha256=sha(data), content=content, bytes=str(len(data)), fetched_at=at))

    def append(self, rows):
        """Add lines to the end of the manifest. Earlier lines are never touched."""
        if not rows:
            return
        self.root.mkdir(parents=True, exist_ok=True)
        buf = io.StringIO()
        w = csv.DictWriter(buf, FIELDS, lineterminator="\n")
        if not self.manifest.exists() or self.manifest.stat().st_size == 0:
            w.writeheader()
        w.writerows(rows)
        with open(self.manifest, "a", newline="") as f:
            f.write(buf.getvalue())
        self.rows += rows
        self.last.update({r["member"]: r for r in rows})

    def commit(self, stamp=None):
        """Write what is staged as one new shard, then add its lines to the manifest. Returns the shard's path, or
        None when nothing is staged. An existing shard is never opened: a name already taken is an error."""
        if not self.staged:
            return None
        stamp = stamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.shards.mkdir(parents=True, exist_ok=True)
        path, tmp = self.shards / f"{stamp}.tar", self.shards / f".{stamp}.tar.tmp"
        if path.exists():
            raise FileExistsError(f"{path} exists; shards are written once")
        with tarfile.open(tmp, "w") as tar:
            for member in sorted(self.staged):
                data = self.staged[member][0]
                info = tarfile.TarInfo(member)
                info.size, info.mtime, info.mode = len(data), int(time.time()), 0o644
                tar.addfile(info, io.BytesIO(data))
        os.link(tmp, path)       # fails if the name was taken meanwhile; a rename would overwrite
        os.unlink(tmp)
        rel = path.relative_to(self.root).as_posix()
        self.append([dict(row, shard=rel) for _, row in (self.staged[m] for m in sorted(self.staged))])
        self.staged = {}
        return path

    def shard_path(self, row):
        return self.root / row["shard"] if own(row["shard"]) else ROOT / row["shard"]   # ROOT / absolute = absolute

    def seed(self, base=None):
        """Index the Kalshi and Polymarket event captures of the earlier tracked tars. A member already indexed is
        skipped unless the tar now holds different bytes for it (the tar is rebuilt by collect.archive)."""
        rows = []
        for sport, path in (BASE if base is None else base).items():
            if not path.exists():
                continue
            rel = path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else str(path)
            with tarfile.open(path) as tar:
                for m in tar.getmembers():
                    parts = m.name.split("/")
                    if not (m.isfile() and len(parts) == 3 and parts[1] in ("kalshi", "polymarket")
                            and parts[2].startswith("event_") and parts[2].endswith(".json.gz")):
                        continue
                    data = tar.extractfile(m).read()
                    had = self.last.get(m.name)
                    if had and (had["sha256"] == sha(data) or own(had["shard"])):
                        continue
                    rec = json.loads(gzip.decompress(data))
                    p = rec["payload"]
                    if parts[1] == "kalshi":
                        final, key = bool(p.get("settled")), p["event"]["event_ticker"]
                        content = kalshi_content(p["markets"])
                    else:   # a Test capture from the retired CLOB endpoint is fetched once more, as collect.py does
                        final = bool(p["event"].get("closed")) and (sport != "test" or p.get("history_source") == c.POLY_HISTORY)
                        key, content = p["event"]["id"], poly_content(p["history"], p["event"].get("closed"))
                    rows.append(dict(member=m.name, sport=sport, source=parts[1], key=str(key), final=str(int(final)),
                                     sha256=sha(data), content=content, bytes=str(len(data)),
                                     fetched_at=rec.get("fetched_at", ""), shard=rel))
        self.append(rows)
        return len(rows)

    def read(self, row):
        with tarfile.open(self.shard_path(row)) as tar:
            return tar.extractfile(tar.getmember(row["member"])).read()


def verify(store):
    """Problems found re-reading the store: (errors, warnings). Every shard member must match its manifest hash; a
    member of an earlier tar is checked on its latest row only, and a difference there is a warning."""
    errors, warnings = [], []
    by_shard = {}
    for r in store.rows:
        by_shard.setdefault(r["shard"], []).append(r)
    for shard, rows in by_shard.items():
        path = store.shard_path(rows[0])
        mine = own(shard)
        if not path.exists():
            (errors if mine else warnings).append(f"{shard}: missing")
            continue
        with tarfile.open(path) as tar:
            names = {m.name: m for m in tar.getmembers()}
            for r in rows:
                if not mine and store.last[r["member"]] is not r:
                    continue
                if r["member"] not in names:
                    (errors if mine else warnings).append(f"{shard}: {r['member']} missing")
                elif sha(tar.extractfile(names[r["member"]]).read()) != r["sha256"]:
                    (errors if mine else warnings).append(f"{shard}: {r['member']} differs from the manifest")
            if mine and set(names) - {r["member"] for r in rows}:
                errors.append(f"{shard}: members not in the manifest")
    if store.shards.exists():
        for p in sorted(store.shards.glob("*.tar")):
            if p.relative_to(store.root).as_posix() not in by_shard:
                warnings.append(f"{p.name}: not in the manifest (a run stopped between the shard and the manifest)")
    return errors, warnings


# %% Polymarket: one listing for the three formats, then the price history of each market not held as final


def poly_content(history, closed):
    return content_hash({"history": history, "closed": bool(closed)})


def poly_listing(since):
    """Open events and events closed with an end date on or after `since` (ISO), under the cricket and ipl tags."""
    events, seen = [], set()
    for tag in POLY_TAGS:
        for extra in ({"closed": "false"}, {"closed": "true", "end_date_min": since}):
            cursor = None
            while True:
                r = c.get(f"{c.GAMMA}/events/keyset", {"tag_slug": tag, "limit": 50, "after_cursor": cursor, **extra})
                new = [e for e in r.get("events", []) if e["id"] not in seen]
                seen.update(e["id"] for e in new)
                events += new
                cursor = r.get("next_cursor")
                if not cursor or not r.get("events"):
                    break
    return events


def ipl_names():
    from models.ipl.team import SHORT, TEAM_ALIASES
    return [n.lower() for n in set(SHORT) | set(TEAM_ALIASES)]


def poly_jobs(ev, sports=SPORTS, franchises=None):
    """What to capture from one listed event: (member, key, kind, market or None). An event is a Test, an ODI or an
    IPL fixture (one job per market with a start time; two franchise names in a title that is not a women's
    fixture), or nothing."""
    if "test" in sports and c.poly_test(ev):
        return [(f"test/polymarket/event_{ev['id']}.json.gz", ev["id"], "test", None)]
    if "odi" in sports and odi.poly_odi(ev):
        return [(f"odi/polymarket/event_{ev['id']}.json.gz", ev["id"], "odi", None)]
    title = f" {ev.get('title', '')} ".lower()
    if "ipl" in sports and not NOT_IPL.search(title) and sum(n in title for n in (franchises if franchises is not None else ipl_names())) >= 2:
        return [(f"ipl/polymarket/market_{mk['id']}.json.gz", mk["id"], "ipl", mk) for mk in ev.get("markets") or []
                if mk.get("gameStartTime") and mk.get("clobTokenIds")]
    return []


def poly_capture(ev, kind, mk=None, now=None):
    """(payload, final, content) for one job in the collector's own layout, or None when its window has not opened
    (or an ODI has no start time, which odi.py skips too). An answer with no price at all is never final: an empty
    answer taken as final would never be asked for again, and the fine history would be lost."""
    now = int(now or time.time())
    url = f"{c.POLY_HISTORY}?token_id=<each outcome token>&start&end"
    if kind == "ipl":
        start = c.epoch(mk["gameStartTime"].replace(" ", "T").replace("+00", "+00:00").replace("+00:00:00", "+00:00"))
        if start - IPL_PRE >= now:
            return None
        hist = {tok: c.poly_history(tok, start - IPL_PRE, min(start + IPL_POST, now)) for tok in json.loads(mk["clobTokenIds"])}
        payload = {"market": mk, "event": {k: v for k, v in ev.items() if k != "markets"}, "history": hist,
                   "history_source": c.POLY_HISTORY}
        return payload, bool(mk.get("closed")) and any(hist.values()), poly_content(hist, mk.get("closed")), url
    ms = ev["markets"]
    start = c.poly_start(ev, odi.poly_odi(ev)[2] if kind == "odi" else ms[0])
    if start is None and kind == "odi":
        return None
    toks = [tok for m in ms for tok in json.loads(m.get("clobTokenIds") or "[]")]
    if start is None:
        hist = {tok: c.poly_history(tok) for tok in toks}
    else:
        a, b = int(start.timestamp()) - c.PRE, min(int(start.timestamp()) + c.POST, now)
        if a >= now:
            return None
        hist = {tok: c.poly_history(tok, a, b) for tok in toks}
    payload = {"event": ev, "start": start.isoformat() if start else None, "history": hist, "history_source": c.POLY_HISTORY}
    return payload, bool(ev.get("closed")) and any(hist.values()), poly_content(hist, ev.get("closed")), url


# %% Kalshi: the series of each format, then one-minute candles of each event not held as final


def kalshi_content(markets):
    return content_hash([[m["market"].get("ticker"), m["market"].get("status"), m["market"].get("result"), m["candlesticks"]]
                         for m in markets])


def kalshi_wanted(sport, ev):
    if sport == "test":
        return bool(c.sides(ev.get("title")))
    if sport == "odi":
        return bool(odi.pair(ev.get("title")))
    return True     # KXIPLGAME holds IPL fixtures only


def ipl_kalshi_start(ev, mk):
    from models.ipl.market.prices import kalshi_start
    return kalshi_start(mk, ev).to_pydatetime()


TICKER_TIME = re.compile(r"^[A-Z0-9]+-\d{2}[A-Z]{3}\d{6}[A-Z]")    # KXTESTMATCH-26NOV261700INDNZ: both start rules read it


def kalshi_start_of(ev, mk, sport):
    return ipl_kalshi_start(ev, mk) if sport == "ipl" else c.kalshi_start(ev, mk)


def kalshi_event(ev, sport):
    """collect.kalshi_event (markets, and candles from 25 hours before the start to an hour after), with the IPL
    start rule for IPL events."""
    if sport != "ipl":
        return c.kalshi_event(ev)
    keep = c.kalshi_start
    c.kalshi_start = ipl_kalshi_start
    try:
        return c.kalshi_event(ev)
    finally:
        c.kalshi_start = keep


def kalshi_capture(ev, sport, now=None):
    """(payload, final, content, url), or None when the event has no market or no candle yet, or is unsettled and
    its window (from 25 hours before the start) has not opened: until then collect.kalshi_event returns the last
    26 hours of trading, which no price builder reads and which would be stored again every week."""
    now = int(now or time.time())
    early = lambda mk: (lambda s: bool(s) and now < int(s.timestamp()) - c.KALSHI_PRE)(kalshi_start_of(ev, mk, sport))
    if TICKER_TIME.match(ev["event_ticker"]) and early({}):   # the start is in the ticker: no request is needed
        return None
    out, hist = kalshi_event(ev, sport)
    settled = bool(out) and all(m["market"].get("status") in ("finalized", "settled") for m in out)
    if not out or (not settled and not any(m["candlesticks"] for m in out)):
        return None
    if not settled and all(early(m["market"]) for m in out):
        return None
    payload = {"event": ev, "historical": bool(hist), "settled": settled, "markets": out}
    return payload, settled, kalshi_content(out), f"{c.KALSHI}/markets?event_ticker={ev['event_ticker']}"


# %% one run


def run(store=None, minutes=40, lookback=LOOKBACK_DAYS, only=("polymarket", "kalshi"), sports=SPORTS, stamp=None,
        base=None, last_run=None):
    """Capture what is new, write one shard, append the manifest. Returns the run's summary."""
    store = store or Store()
    deadline = time.time() + 60 * minutes
    out = {"started": c.now(), "seeded": store.seed(base), "sources": {}}
    plain_get = c.get

    def bounded_get(url, params=None, tries=TRIES):
        """collect.get with a shorter back-off, and no request at all once the run's time is up."""
        for n in range(READ_TRIES):
            if time.time() > deadline:
                raise RuntimeError(f"out of time before {url.split('?')[0]}")
            try:
                return plain_get(url, params, tries=min(tries, TRIES))
            except urllib.error.HTTPError:      # a refusal (403, 404): asking again does not help
                raise
            except NET_ERRORS as e:             # the connection broke while the answer was read, or a bad body
                print(f"{type(e).__name__} {url.split('?')[0]} (read {n + 1})", file=sys.stderr, flush=True)
                err = e
                time.sleep(min(3.0 * 2 ** n, 30) * bool(c.PAUSE))
        raise RuntimeError(f"gave up on {url.split('?')[0]}: {type(err).__name__} {str(err)[:120]}")

    def attempt(src, jobs):
        """jobs: (member, key, fetch). Fetches each member not held as final until the time runs out or the source
        fails GIVE_UP_AFTER times in a row."""
        s = out["sources"][src]
        streak = 0
        for member, key, fetch in jobs:
            s["wanted"] += 1
            if store.is_final(member):
                s["held_final"] += 1
                continue
            if time.time() > deadline or streak >= GIVE_UP_AFTER:
                s["left_for_next_run"] += 1
                continue
            try:
                got = fetch()
                streak = 0
            except (RuntimeError, ValueError, KeyError, TypeError, *NET_ERRORS) as e:
                # RuntimeError: rate limited, or a broken connection, past the back-off. Anything else: one odd market
                streak += isinstance(e, RuntimeError)
                s["failed"] += 1
                print(f"{src} {member}: {type(e).__name__} {str(e)[:160]}", file=sys.stderr, flush=True)
                continue
            if got is None:
                s["not_open_yet"] += 1
                continue
            payload, final, content, url = got
            if not final and store.same(member, content):
                s["open_unchanged"] += 1
                continue
            store.stage(member, key, final, url, payload, content)
            s["stored_final" if final else "stored_open"] += 1

    blank = lambda: dict(listed=0, wanted=0, held_final=0, stored_final=0, stored_open=0, open_unchanged=0,
                         not_open_yet=0, failed=0, left_for_next_run=0, listing_failed=False)
    c.get = bounded_get     # the collectors' own functions (kalshi_event, poly_history) call collect.get
    try:
        if "polymarket" in only:
            s = out["sources"]["polymarket"] = blank()
            since = (datetime.now(timezone.utc) - timedelta(days=lookback)).strftime("%Y-%m-%dT00:00:00Z")
            try:
                events = poly_listing(since)
                s["listed"] = len(events)
                names = ipl_names() if "ipl" in sports else []
                jobs = [(member, key, (lambda ev=ev, kind=kind, mk=mk: poly_capture(ev, kind, mk)))
                        for ev in events for member, key, kind, mk in poly_jobs(ev, sports, names)]
            except (RuntimeError, ValueError, *NET_ERRORS) as e:
                s["listing_failed"], jobs = f"{type(e).__name__} {str(e)[:160]}", []
            attempt("polymarket", jobs)
        if "kalshi" in only:
            s = out["sources"]["kalshi"] = blank()
            for sport in sports:
                try:
                    events = c.kalshi_events(KALSHI_SERIES[sport])
                except (RuntimeError, ValueError, *NET_ERRORS) as e:
                    s["listing_failed"] = f"{sport}: {type(e).__name__} {str(e)[:160]}"
                    continue
                s["listed"] += len(events)
                attempt("kalshi", [(f"{sport}/kalshi/event_{ev['event_ticker']}.json.gz", ev["event_ticker"],
                                    (lambda ev=ev, sport=sport: kalshi_capture(ev, sport)))
                                   for ev in events if kalshi_wanted(sport, ev)])
    finally:   # whatever was fetched is kept, also when the run is interrupted
        c.get = plain_get
        shard = store.commit(stamp)
        out["shard"] = shard.relative_to(store.root).as_posix() if shard else None
        out["shard_bytes"] = shard.stat().st_size if shard else 0
        out["finished"] = c.now()
        last_run = last_run or LAST_RUN
        last_run.parent.mkdir(parents=True, exist_ok=True)
        last_run.write_text(json.dumps(out, indent=1))
    return out


def status(store):
    """Counts and bytes held, by format and source, and the size of the shards on disk."""
    cur = {}
    for r in store.last.values():
        k = (r["sport"], r["source"])
        d = cur.setdefault(k, dict(members=0, final=0, bytes=0))
        d["members"] += 1
        d["final"] += r["final"] == "1"
        d["bytes"] += int(r["bytes"])
    shards = sorted(store.shards.glob("*.tar")) if store.shards.exists() else []
    return {"current": {"/".join(k): v for k, v in sorted(cur.items())}, "manifest_rows": len(store.rows),
            "shards": len(shards), "shard_bytes": sum(p.stat().st_size for p in shards)}


# %% back to the layout the price builders read


def restore(store=None, out=None, force=False):
    """Write the current copy of every member under data/raw/markets/ where prices.py, odi.py and the IPL price
    builder look. Existing files are kept unless `force`. IPL members become the IPL collector's plain JSON, one
    file per market. Returns the number of files written."""
    store, out, n = store or Store(), out or RAW_OUT, 0

    def write(path, data):
        nonlocal n
        if force or not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            n += 1

    by_shard = {}
    for r in store.last.values():
        by_shard.setdefault(r["shard"], []).append(r)
    for rows in by_shard.values():
        path = store.shard_path(rows[0])
        if not path.exists():
            continue
        with tarfile.open(path) as tar:
            names = {m.name: m for m in tar.getmembers()}
            for r in rows:
                if r["member"] not in names:
                    continue
                data = tar.extractfile(names[r["member"]]).read()
                if r["sport"] != "ipl":
                    write(out / r["member"], data)
                    continue
                rec = json.loads(gzip.decompress(data))
                if r["source"] == "polymarket":
                    write(out / "polymarket" / r["member"].split("/")[-1][:-3], json.dumps(rec).encode())
                else:   # one file per contract: {"market", "event", "settled", "candlesticks"}
                    p = rec["payload"]
                    for m in p["markets"]:
                        one = dict(rec, url=m.get("candles_url"), payload={"market": m["market"], "event": p["event"],
                                                                         "settled": p["settled"], "candlesticks": m["candlesticks"]})
                        write(out / "kalshi" / f"market_{m['market']['ticker']}.json", json.dumps(one).encode())
    return n


# %% run
if __name__ == "__main__":
    from pathlib import Path
    opt = {a.split("=", 1)[0][2:]: a.split("=", 1)[1] for a in sys.argv[2:] if a.startswith("--") and "=" in a}
    st = Store(Path(opt["store"]).resolve() if "store" in opt else None)
    cmd = sys.argv[1]
    if cmd == "run":
        import signal
        signal.signal(signal.SIGTERM, lambda *a: sys.exit(143))   # a cancelled job still writes what it fetched
        r = run(st, minutes=float(opt.get("minutes", 40)), lookback=int(opt.get("lookback", LOOKBACK_DAYS)),
                only=tuple(opt.get("only", "polymarket,kalshi").split(",")), sports=tuple(opt.get("sports", ",".join(SPORTS)).split(",")))
        print(json.dumps(r, indent=1))
    elif cmd == "verify":
        errors, warnings = verify(st)
        for w in warnings:
            print("warning:", w)
        for e in errors:
            print("error:", e)
        print(f"{len(st.rows)} manifest rows, {len(errors)} errors, {len(warnings)} warnings")
        sys.exit(1 if errors else 0)
    elif cmd == "status":
        print(json.dumps(status(st), indent=1))
    elif cmd == "check":
        last = json.loads(LAST_RUN.read_text())
        bad = {k: v["listing_failed"] for k, v in last["sources"].items() if v["listing_failed"]}
        print("listing failed:", bad) if bad else print("every source was listed")
        sys.exit(1 if bad else 0)
    elif cmd == "restore":
        print(f"{restore(st, force='--force' in sys.argv)} files written under {RAW_OUT.relative_to(ROOT)}")
    else:
        sys.exit(__doc__)
