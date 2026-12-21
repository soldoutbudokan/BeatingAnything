"""The weekly market capture: append-only store, idempotent runs, resume after rate limits (a fake network)."""
import gzip
import hashlib
import http.client
import io
import json
import tarfile
import tempfile
import time
import unittest
from pathlib import Path

try:
    from models.intl.market import capture as cap
except ImportError:
    cap = None

NOW = int(time.time())
ISO = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
GAME = lambda t: time.strftime("%Y-%m-%d %H:%M:%S+00", time.gmtime(t))


def poly_test_event(i, start, closed=True):
    mk = lambda j, name: {"id": f"{i}{j}", "groupItemTitle": name, "clobTokenIds": json.dumps([f"t{i}{j}y", f"t{i}{j}n"]),
                          "gameStartTime": GAME(start), "closed": closed}
    return {"id": str(i), "title": "Test Match: Australia vs England", "closed": closed,
            "markets": [mk(1, "Australia"), mk(2, "England"), mk(3, "Draw")]}


def poly_odi_event(i, start, closed=True):
    return {"id": str(i), "title": "India Tour of New Zealand ODIs: New Zealand vs India", "closed": closed,
            "markets": [{"id": f"{i}1", "outcomes": json.dumps(["New Zealand", "India"]), "sportsMarketType": "moneyline",
                         "clobTokenIds": json.dumps([f"o{i}a", f"o{i}b"]), "gameStartTime": GAME(start), "closed": closed}]}


def poly_ipl_event(i, start, closed=True):
    return {"id": str(i), "title": "Indian Premier League: Mumbai Indians vs Chennai Super Kings", "closed": closed,
            "markets": [{"id": f"{i}1", "outcomes": json.dumps(["Mumbai Indians", "Chennai Super Kings"]),
                         "clobTokenIds": json.dumps([f"i{i}a", f"i{i}b"]), "gameStartTime": GAME(start), "closed": closed}]}


def kalshi_event(ticker, title):
    return {"event_ticker": ticker, "title": title}


class Net:
    """Stands in for collect.get. Counts requests by kind; `fail` names the kinds that are rate limited."""

    def __init__(self, poly=(), kalshi=None, settled=True):
        self.poly, self.kalshi, self.settled = list(poly), kalshi or {}, settled
        self.calls, self.fail, self.price = [], set(), 0.5

    def kind(self, url):
        for k in ("keyset", "prices-history", "candlesticks", "historical/markets", "/markets", "/events"):
            if k in url:
                return k
        return url

    def __call__(self, url, params=None, tries=10):
        params = {k: v for k, v in (params or {}).items() if v is not None}
        k = self.kind(url)
        self.calls.append((k, params))
        if k in self.fail:
            raise RuntimeError(f"gave up on {url}")
        if k == "keyset":
            want = params["closed"] == "true"
            return {"events": [e for e in self.poly if bool(e["closed"]) == want] if params["tag_slug"] == "cricket" else []}
        if k == "prices-history":
            return {"data": [{"timestamp": params["start"], "price": self.price, "resolution_seconds": 300}]}
        if k == "/events":
            return {"events": self.kalshi.get(params["series_ticker"], []) if "status" not in params else []}
        if k == "/markets":
            st = "finalized" if self.settled else "active"
            return {"markets": [{"ticker": f"{params['event_ticker']}-{s}", "status": st, "result": "yes" if self.settled and s == "A" else "",
                                 "yes_sub_title": s, "rules_primary": getattr(self, "rules", ""), "open_time": ISO(NOW - 9 * 86400), "close_time": ISO(NOW - 86400),
                                 "expected_expiration_time": ISO(NOW - 5 * 86400)} for s in "AB"]}
        if k == "candlesticks":
            return {"candlesticks": [{"end_period_ts": params["end_ts"], "price": {"close": str(self.price)}}]}
        raise AssertionError(url)

    def count(self, kind):
        return sum(k == kind for k, _ in self.calls)


@unittest.skipIf(cap is None, "model dependencies not installed")
class Capture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.keep = (cap.c.get, cap.c.PAUSE)
        cap.c.PAUSE = 0
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(lambda: setattr(cap.c, "get", self.keep[0]))
        self.addCleanup(lambda: setattr(cap.c, "PAUSE", self.keep[1]))
        self.n = 0

    def run_once(self, net, **kw):
        cap.c.get = net
        self.n += 1
        return cap.run(cap.Store(self.dir / "store"), stamp=f"run{self.n}", base={}, last_run=self.dir / "last.json", **kw)

    def files(self):
        root = self.dir / "store"
        return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}

    def test_a_second_run_adds_nothing_it_already_has(self):
        net = Net(poly=[poly_test_event(1, NOW - 9 * 86400), poly_odi_event(2, NOW - 8 * 86400), poly_ipl_event(3, NOW - 7 * 86400),
                        {"id": "9", "title": "Big Bash League: Melbourne Stars vs Brisbane Heat", "closed": True, "markets": []}],
                  kalshi={"KXTESTMATCH": [kalshi_event("KXTESTMATCH-26NOV261700INDNZ", "Test Match: India vs New Zealand"),
                                          kalshi_event("KXTESTMATCH-26NOV261700INDAW", "Test Match: India A vs New Zealand A")],
                          "KXODIMATCH": [kalshi_event("KXODIMATCH-26NOV261700INDNZ", "India vs New Zealand ODI")],
                          "KXIPLGAME": [kalshi_event("KXIPLGAME-26MAY291000RRGT", "Rajasthan Royals vs Gujarat Titans")]})
        a = self.run_once(net)
        self.assertEqual(a["shard"], "shards/run1.tar")
        self.assertEqual(a["sources"]["polymarket"]["stored_final"], 3)   # the Big Bash event is not a job
        self.assertEqual(a["sources"]["kalshi"]["stored_final"], 3)       # the A-team Test is not wanted
        before, fetched = self.files(), (net.count("prices-history"), net.count("candlesticks"))
        b = self.run_once(net)
        self.assertIsNone(b["shard"])
        self.assertEqual(self.files(), before)                            # same files, same bytes
        self.assertEqual((net.count("prices-history"), net.count("candlesticks")), fetched)   # nothing fetched again
        self.assertEqual(b["sources"]["polymarket"]["held_final"], 3)
        self.assertEqual(b["sources"]["kalshi"]["held_final"], 3)
        st = cap.Store(self.dir / "store")
        self.assertEqual(cap.verify(st), ([], []))
        members = sorted(r["member"] for r in st.rows)
        self.assertEqual(members, ["ipl/kalshi/event_KXIPLGAME-26MAY291000RRGT.json.gz", "ipl/polymarket/market_31.json.gz",
                                   "odi/kalshi/event_KXODIMATCH-26NOV261700INDNZ.json.gz", "odi/polymarket/event_2.json.gz",
                                   "test/kalshi/event_KXTESTMATCH-26NOV261700INDNZ.json.gz", "test/polymarket/event_1.json.gz"])

    def test_an_open_market_is_stored_again_only_when_it_changed_and_never_in_place(self):
        net = Net(poly=[poly_odi_event(2, NOW - 3600, closed=False)])
        a = self.run_once(net, only=("polymarket",))
        self.assertEqual(a["sources"]["polymarket"]["stored_open"], 1)
        first = self.files()
        b = self.run_once(net, only=("polymarket",))                      # same prices: nothing written
        self.assertEqual((b["shard"], b["sources"]["polymarket"]["open_unchanged"]), (None, 1))
        self.assertEqual(self.files(), first)
        net.price, net.poly = 0.7, [poly_odi_event(2, NOW - 3600, closed=True)]
        c3 = self.run_once(net, only=("polymarket",))
        self.assertEqual((c3["shard"], c3["sources"]["polymarket"]["stored_final"]), ("shards/run3.tar", 1))
        after = self.files()
        self.assertEqual(after["shards/run1.tar"], first["shards/run1.tar"])          # the first shard is untouched
        st = cap.Store(self.dir / "store")
        self.assertEqual([r["shard"] for r in st.rows], ["shards/run1.tar", "shards/run3.tar"])
        self.assertEqual(st.last["odi/polymarket/event_2.json.gz"]["final"], "1")
        rec = json.loads(gzip.decompress(st.read(st.last["odi/polymarket/event_2.json.gz"])))
        self.assertEqual(rec["payload"]["history"]["o2a"][0]["price"], 0.7)
        old = json.loads(gzip.decompress(st.read(st.rows[0])))
        self.assertEqual(old["payload"]["history"]["o2a"][0]["price"], 0.5)           # the earlier capture is still there

    def test_the_manifest_only_grows(self):
        net = Net(poly=[poly_test_event(1, NOW - 9 * 86400)])
        self.run_once(net, only=("polymarket",))
        m1 = (self.dir / "store" / "manifest.csv").read_bytes()
        net.poly.append(poly_test_event(4, NOW - 8 * 86400))
        self.run_once(net, only=("polymarket",))
        m2 = (self.dir / "store" / "manifest.csv").read_bytes()
        self.assertTrue(m2.startswith(m1) and len(m2) > len(m1))
        self.assertEqual(m2.count(b"member,sport"), 1)                    # one header

    def test_a_rate_limited_source_is_left_for_the_next_run(self):
        evs = [poly_test_event(i, NOW - 9 * 86400) for i in (1, 2, 3, 4)]
        net = Net(poly=evs, kalshi={"KXTESTMATCH": [kalshi_event("KXTESTMATCH-26NOV261700INDNZ", "Test Match: India vs New Zealand")]})
        net.fail = {"prices-history"}
        a = self.run_once(net, sports=("test",))
        p = a["sources"]["polymarket"]
        self.assertEqual((p["failed"], p["left_for_next_run"], p["stored_final"]), (cap.GIVE_UP_AFTER, 4 - cap.GIVE_UP_AFTER, 0))
        self.assertEqual(a["sources"]["kalshi"]["stored_final"], 1)       # the other source is still captured
        net.fail = set()
        b = self.run_once(net, sports=("test",))
        self.assertEqual(b["sources"]["polymarket"]["stored_final"], 4)
        self.assertEqual(b["sources"]["kalshi"]["held_final"], 1)
        self.assertEqual(cap.verify(cap.Store(self.dir / "store")), ([], []))

    def test_a_run_out_of_time_makes_no_request_and_puts_the_collectors_get_back(self):
        net = Net(poly=[poly_test_event(1, NOW - 9 * 86400)],
                  kalshi={"KXTESTMATCH": [kalshi_event("KXTESTMATCH-26NOV261700INDNZ", "Test Match: India vs New Zealand")]})
        a = self.run_once(net, minutes=-1, sports=("test",))
        self.assertEqual(net.calls, [])
        self.assertIn("out of time", a["sources"]["polymarket"]["listing_failed"])
        self.assertIn("out of time", a["sources"]["kalshi"]["listing_failed"])
        self.assertIsNone(a["shard"])
        self.assertIs(cap.c.get, net)
        b = self.run_once(net, sports=("test",))                          # the next run takes everything
        self.assertEqual((b["sources"]["polymarket"]["stored_final"], b["sources"]["kalshi"]["stored_final"]), (1, 1))

    def test_requests_back_off_for_minutes_not_for_the_whole_run(self):
        tries = []

        def get(url, params=None, tries_=None, **kw):
            tries.append(kw.get("tries", tries_))
            return {"events": []}

        cap.c.get = get
        cap.run(cap.Store(self.dir / "store"), base={}, only=("polymarket",), last_run=self.dir / "last.json")
        self.assertTrue(tries and all(t == cap.TRIES for t in tries))

    def test_a_failed_listing_is_reported_and_stores_nothing(self):
        net = Net(poly=[poly_test_event(1, NOW - 9 * 86400)])
        net.fail = {"keyset"}
        a = self.run_once(net, only=("polymarket",))
        self.assertTrue(a["sources"]["polymarket"]["listing_failed"])
        self.assertIsNone(a["shard"])
        self.assertFalse((self.dir / "store" / "manifest.csv").exists())

    def test_what_was_fetched_is_kept_when_the_run_is_interrupted(self):
        net = Net(poly=[poly_test_event(1, NOW - 9 * 86400), poly_test_event(2, NOW - 9 * 86400)])
        real = cap.poly_capture
        seen = []

        def stop_on_second(ev, kind, mk=None, now=None):
            seen.append(ev["id"])
            if len(seen) == 2:
                raise KeyboardInterrupt
            return real(ev, kind, mk, now)

        cap.poly_capture = stop_on_second
        self.addCleanup(lambda: setattr(cap, "poly_capture", real))
        with self.assertRaises(KeyboardInterrupt):
            self.run_once(net, only=("polymarket",))
        st = cap.Store(self.dir / "store")
        self.assertEqual([r["member"] for r in st.rows], ["test/polymarket/event_1.json.gz"])
        self.assertEqual(cap.verify(st), ([], []))

    def breaking(self, net, kind, errors):
        """`net`, but the n-th request of `kind` raises errors[n] (None: answer as usual; the last one repeats)."""
        seen = []

        def get(url, params=None, tries=10):
            if net.kind(url) == kind:
                seen.append(url)
                e = errors[min(len(seen), len(errors)) - 1]
                if e is not None:
                    net.calls.append((kind, dict(params or {})))
                    raise e
            return net(url, params, tries)

        return get

    def test_a_connection_broken_once_is_asked_again_and_costs_nothing(self):
        for err in (ConnectionResetError("reset by peer"), http.client.IncompleteRead(b""), http.client.RemoteDisconnected("closed"),
                    EOFError("short gzip body"), gzip.BadGzipFile("not gzip")):
            with self.subTest(type(err).__name__), tempfile.TemporaryDirectory() as d:
                net = Net(poly=[poly_test_event(1, NOW - 9 * 86400), poly_odi_event(2, NOW - 8 * 86400)],
                          kalshi={"KXTESTMATCH": [kalshi_event("KXTESTMATCH-26NOV261700INDNZ", "Test Match: India vs New Zealand")]})
                cap.c.get = self.breaking(net, "prices-history", [None, None, err, None])
                a = cap.run(cap.Store(Path(d) / "store"), stamp="r1", base={}, last_run=Path(d) / "last.json")
                p = a["sources"]["polymarket"]
                self.assertEqual((p["stored_final"], p["failed"], a["sources"]["kalshi"]["stored_final"]), (2, 0, 1))
                self.assertEqual(cap.verify(cap.Store(Path(d) / "store")), ([], []))

    def test_a_connection_that_stays_broken_costs_that_source_only_and_the_run_ends_normally(self):
        net = Net(poly=[poly_test_event(i, NOW - 9 * 86400) for i in (1, 2, 3, 4)],
                  kalshi={"KXTESTMATCH": [kalshi_event("KXTESTMATCH-26NOV261700INDNZ", "Test Match: India vs New Zealand")]})
        get = self.breaking(net, "prices-history", [None] * 6 + [ConnectionResetError("reset by peer")])
        a = self.run_once(get, sports=("test",))                          # the first event is whole, then every read breaks
        p = a["sources"]["polymarket"]
        self.assertEqual((p["stored_final"], p["failed"], p["left_for_next_run"]), (1, cap.GIVE_UP_AFTER, 3 - cap.GIVE_UP_AFTER))
        self.assertEqual(net.count("prices-history"), 6 + cap.GIVE_UP_AFTER * cap.READ_TRIES)
        self.assertEqual(a["sources"]["kalshi"]["stored_final"], 1)       # the other source is still captured
        self.assertEqual(a["shard"], "shards/run1.tar")
        b = self.run_once(net, sports=("test",))                          # the next run takes the rest
        self.assertEqual((b["sources"]["polymarket"]["held_final"], b["sources"]["polymarket"]["stored_final"]), (1, 3))

    def test_a_refusal_or_an_odd_answer_costs_one_market(self):
        import urllib.error
        # a refusal and a malformed answer are not asked again; a read error is, READ_TRIES times
        for err, n in ((urllib.error.HTTPError("u", 403, "Forbidden", {}, None), 1), (json.JSONDecodeError("bad", "x", 0), 1),
                       (OSError("odd"), cap.READ_TRIES)):
            with self.subTest(type(err).__name__), tempfile.TemporaryDirectory() as d:
                net = Net(poly=[poly_test_event(i, NOW - 9 * 86400) for i in (1, 2, 3)])
                cap.c.get = self.breaking(net, "prices-history", [None] * 6 + [err] * n + [None])
                a = cap.run(cap.Store(Path(d) / "store"), stamp="r1", base={}, only=("polymarket",), last_run=Path(d) / "last.json")
                p = a["sources"]["polymarket"]
                self.assertEqual((p["stored_final"], p["failed"], p["left_for_next_run"]), (2, 1, 0))

    def test_a_listing_that_breaks_is_a_failed_listing_not_a_failed_run(self):
        net = Net(poly=[poly_test_event(1, NOW - 9 * 86400)],
                  kalshi={"KXTESTMATCH": [kalshi_event("KXTESTMATCH-26NOV261700INDNZ", "Test Match: India vs New Zealand")]})
        a = self.run_once(self.breaking(net, "keyset", [http.client.IncompleteRead(b"")]), sports=("test",))
        self.assertIn("IncompleteRead", a["sources"]["polymarket"]["listing_failed"])
        self.assertEqual(a["sources"]["kalshi"]["stored_final"], 1)

    def test_a_closed_polymarket_event_with_an_empty_history_is_not_final(self):
        net = Net(poly=[poly_test_event(1, NOW - 9 * 86400), poly_ipl_event(3, NOW - 7 * 86400)])
        empty = lambda url, params=None, tries=10: {"data": []} if "prices-history" in url else net(url, params, tries)
        a = self.run_once(empty, only=("polymarket",))
        self.assertEqual((a["sources"]["polymarket"]["stored_final"], a["sources"]["polymarket"]["stored_open"]), (0, 2))
        b = self.run_once(empty, only=("polymarket",))                    # still empty: asked again, nothing stored
        self.assertEqual((b["sources"]["polymarket"]["open_unchanged"], b["shard"]), (2, None))
        d = self.run_once(net, only=("polymarket",))                      # the history is served now
        self.assertEqual((d["sources"]["polymarket"]["stored_final"], d["sources"]["polymarket"]["held_final"]), (2, 0))
        st = cap.Store(self.dir / "store")
        self.assertEqual([r["final"] for r in st.rows], ["0", "0", "1", "1"])
        self.assertEqual(cap.verify(st), ([], []))

    def test_an_unsettled_kalshi_event_is_not_stored_before_its_window_opens(self):
        tick = lambda t: time.strftime("%y%b%d%H%M", time.gmtime(t)).upper()
        far, near = f"KXIPLGAME-{tick(NOW + 7 * 86400)}RRGT", f"KXTESTMATCH-{tick(NOW + 12 * 3600)}INDNZ"
        net = Net(kalshi={"KXIPLGAME": [kalshi_event(far, "Rajasthan Royals vs Gujarat Titans")],
                          "KXTESTMATCH": [kalshi_event(near, "Test Match: India vs New Zealand"),
                                          kalshi_event("KXTESTMATCH-NODATE", "Test Match: Australia vs England")]}, settled=False)
        net.rules = "originally scheduled for " + time.strftime("%b %d, %Y at %I:%M %p", time.gmtime(NOW + 9 * 86400)) + " EST"
        a = self.run_once(net, only=("kalshi",))
        k = a["sources"]["kalshi"]
        self.assertEqual((k["not_open_yet"], k["stored_open"]), (2, 1))   # only the Test that starts in 12 hours
        self.assertEqual([r["member"] for r in cap.Store(self.dir / "store").rows], [f"test/kalshi/event_{near}.json.gz"])
        self.assertFalse([p for kind, p in net.calls if kind == "/markets" and p["event_ticker"] == far])   # no request for it
        net.price = 0.6
        b = self.run_once(net, only=("kalshi",))
        self.assertEqual((b["sources"]["kalshi"]["not_open_yet"], b["sources"]["kalshi"]["stored_open"]), (2, 1))
        net.settled = True                                                # a settled event is taken whatever its date
        d = self.run_once(net, only=("kalshi",), sports=("test",))
        self.assertEqual(d["sources"]["kalshi"]["stored_final"], 2)

    def test_a_womens_league_fixture_is_not_an_ipl_match(self):
        mk = [{"id": "9", "gameStartTime": GAME(NOW), "clobTokenIds": json.dumps(["a", "b"])}]
        for title in ("Mumbai Indians Women vs Delhi Capitals Women", "WPL: Mumbai Indians vs Delhi Capitals",
                      "Women's Premier League: Royal Challengers Bengaluru vs Mumbai Indians"):
            self.assertEqual(cap.poly_jobs({"id": "1", "title": title, "markets": mk}), [], title)
        jobs = cap.poly_jobs({"id": "1", "title": "Indian Premier League: Mumbai Indians vs Delhi Capitals", "markets": mk})
        self.assertEqual([j[0] for j in jobs], ["ipl/polymarket/market_9.json.gz"])

    def test_a_market_whose_window_has_not_opened_is_not_stored(self):
        net = Net(poly=[poly_test_event(1, NOW + 30 * 86400, closed=False)])
        a = self.run_once(net, only=("polymarket",))
        self.assertEqual((a["sources"]["polymarket"]["not_open_yet"], a["shard"]), (1, None))
        self.assertEqual(net.count("prices-history"), 0)

    def test_a_shard_is_never_overwritten(self):
        st = cap.Store(self.dir / "store")
        st.stage("test/polymarket/event_1.json.gz", "1", True, "u", {"x": 1}, "c1")
        path = st.commit("same")
        before = path.read_bytes()
        st.stage("test/polymarket/event_2.json.gz", "2", True, "u", {"x": 2}, "c2")
        with self.assertRaises(FileExistsError):
            st.commit("same")
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(len(cap.Store(self.dir / "store").rows), 1)

    def test_verify_finds_a_changed_member(self):
        st = cap.Store(self.dir / "store")
        st.stage("test/polymarket/event_1.json.gz", "1", True, "u", {"x": 1}, "c1")
        path = st.commit("s1")
        self.assertEqual(cap.verify(cap.Store(self.dir / "store")), ([], []))
        with tarfile.open(path, "w") as tar:          # rewrite the shard with other bytes
            info = tarfile.TarInfo("test/polymarket/event_1.json.gz")
            info.size = 3
            tar.addfile(info, io.BytesIO(b"abc"))
        errors, _ = cap.verify(cap.Store(self.dir / "store"))
        self.assertEqual(len(errors), 1)
        self.assertIn("differs", errors[0])

    def test_earlier_tars_are_indexed_in_place_and_their_final_members_are_not_fetched(self):
        ev = poly_test_event(1, NOW - 9 * 86400)
        rec = {"fetched_at": "2026-12-11T00:00:00+00:00", "url": "u",
               "payload": {"event": ev, "start": None, "history": {"t11y": []}, "history_source": cap.c.POLY_HISTORY}}
        data = gzip.compress(json.dumps(rec).encode())
        base = self.dir / "raw_captures.tar"
        with tarfile.open(base, "w") as tar:
            for name in ("test/polymarket/event_1.json.gz", "test/polymarket/events.json.gz", "test/oddspapi/history_x.json.gz"):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        st = cap.Store(self.dir / "store")
        self.assertEqual(st.seed({"test": base}), 1)                      # only the event capture is indexed
        self.assertEqual(cap.Store(self.dir / "store").seed({"test": base}), 0)   # and only once
        net = Net(poly=[ev])
        cap.c.get = net
        out = cap.run(cap.Store(self.dir / "store"), base={"test": base}, only=("polymarket",), last_run=self.dir / "last.json")
        self.assertEqual((out["sources"]["polymarket"]["held_final"], out["shard"], net.count("prices-history")), (1, None, 0))
        self.assertFalse((self.dir / "store" / "shards").exists())        # nothing was copied
        st = cap.Store(self.dir / "store")
        self.assertEqual(cap.verify(st), ([], []))
        self.assertEqual(st.read(st.rows[0]), data)

    def test_restore_writes_the_layout_the_price_builders_read(self):
        net = Net(poly=[poly_test_event(1, NOW - 9 * 86400), poly_ipl_event(3, NOW - 7 * 86400)],
                  kalshi={"KXIPLGAME": [kalshi_event("KXIPLGAME-26MAY291000RRGT", "Rajasthan Royals vs Gujarat Titans")]})
        self.run_once(net)
        out = self.dir / "raw"
        n = cap.restore(cap.Store(self.dir / "store"), out)
        self.assertEqual(n, 4)
        self.assertEqual(cap.restore(cap.Store(self.dir / "store"), out), 0)          # existing files are kept
        self.assertIn("history", cap.c.load(out / "test" / "polymarket" / "event_1.json.gz")["payload"])
        ipl = json.loads((out / "polymarket" / "market_31.json").read_text())["payload"]
        self.assertEqual(sorted(ipl), ["event", "history", "history_source", "market"])
        k = json.loads((out / "kalshi" / "market_KXIPLGAME-26MAY291000RRGT-A.json").read_text())["payload"]
        self.assertEqual(sorted(k), ["candlesticks", "event", "market", "settled"])

    def test_ipl_kalshi_candles_are_read_around_the_ipl_start(self):
        net = Net(kalshi={"KXIPLGAME": [kalshi_event("KXIPLGAME-26MAY291000RRGT", "Rajasthan Royals vs Gujarat Titans")]})
        self.run_once(net, only=("kalshi",), sports=("ipl",))
        ends = [p["end_ts"] for k, p in net.calls if k == "candlesticks"]
        # 10:00 US Eastern on 29 May 2026 is 14:00 UTC; the window ends an hour after it, capped at the close
        start = 1780063200
        self.assertTrue(all(e == min(start + cap.c.POST, NOW - 86400) for e in ends))
        self.assertEqual(cap.c.kalshi_start.__module__, "models.intl.market.collect")   # the Test rule is put back


class Workflow(unittest.TestCase):
    """The scheduled job, read as text (no YAML parser in CI)."""

    def setUp(self):
        self.text = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "cricket-market-capture.yml").read_text()

    def test_it_runs_weekly_on_a_public_repo_one_at_a_time(self):
        cron = [ln.split("'")[1].split() for ln in self.text.splitlines() if "cron:" in ln]
        self.assertEqual(len(cron), 1)
        self.assertTrue(cron[0][2] == cron[0][3] == "*" and cron[0][4].isdigit())     # one weekday, every week
        self.assertIn("if: github.event.repository.private == false", self.text)
        self.assertIn("group: cricket-market-capture", self.text)
        self.assertIn("cancel-in-progress: false", self.text)

    def test_it_installs_numpy_and_pandas_only_and_uses_no_secret(self):
        installs = [ln for ln in self.text.splitlines() if "pip install" in ln]
        self.assertEqual(len(installs), 1)
        self.assertIn("^numpy==", installs[0])
        self.assertIn("^pandas==", installs[0])
        for word in ("pyarrow", "numba", "secrets.", "requirements.txt", "ODDSPAPI"):
            self.assertNotIn(word, self.text)

    def test_it_commits_as_a_bot_and_rebases_before_the_push(self):
        t = self.text
        self.assertIn("users.noreply.github.com", t)
        self.assertLess(t.index("git commit"), t.index("git pull --rebase origin main"))
        self.assertLess(t.index("git pull --rebase origin main"), t.index("git push origin HEAD:main"))
        self.assertLess(t.index("capture verify"), t.index("git commit"))             # nothing unverified is published
        self.assertLess(t.index("git push"), t.index("capture check"))
        self.assertNotIn("--force", t)

    def test_a_failed_or_cancelled_run_still_publishes_what_it_wrote(self):
        steps = self.text.split("      - name: ")
        verify = next(s for s in steps if "capture verify" in s)
        publish = next(s for s in steps if "git push" in s)
        self.assertIn("if: always()", verify)
        self.assertIn("id: verify", verify)
        self.assertIn("if: always() && steps.verify.outcome == 'success'", publish)   # but nothing unverified


if __name__ == "__main__":
    unittest.main()
