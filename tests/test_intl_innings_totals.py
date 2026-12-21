"""Kalshi Test innings totals: what a contract settles on, the pre-toss price rule, the simulator's threshold chance,
the scores and a collector that resumes (synthetic contracts; the IPL one is a real Kalshi contract, trimmed)."""
import tempfile
import unittest
import urllib.error
from pathlib import Path
from statistics import NormalDist

import numpy as np

try:
    import pandas as pd
    from models.intl.market import collect as c, innings_totals as it
except ImportError:
    it = None

IPL = {"event_ticker": "KXIPLTEAMTOTAL-26MAY311000RCBGT", "ticker": "KXIPLTEAMTOTAL-26MAY311000RCBGT-RCB230",
       "title": "Will Royal Challengers Bengaluru score over 229.5 runs?", "floor_strike": 229.5, "strike_type": "greater",
       "yes_sub_title": "Royal Challengers Bengaluru over 229.5 runs scored", "status": "finalized", "result": "no",
       "settlement_value_dollars": "0.0000", "volume_fp": "1677.94", "open_time": "2026-05-31T04:00:00Z",
       "close_time": "2026-05-31T18:04:26Z",
       "rules_primary": "If the total runs scored by  Royal Challengers Bengaluru is above 229.5 in the  Royal Challengers "
                        "Bengaluru vs  Gujarat Titans IPL cricket match originally scheduled for May 31, 2026 at 10:00 AM EDT, "
                        "then the market resolves to Yes."}
EVENT = {"event_ticker": "KXTESTINNINGTOTAL-26NOV260300SAENG", "title": "South Africa vs England: First Innings Total Runs"}


def contract(team="England", thr=349.5, result="yes", value="1.0000", kind="greater", inn="first innings", **kw):
    m = {"event_ticker": EVENT["event_ticker"], "ticker": f"{EVENT['event_ticker']}-{team[:3].upper()}{int(thr + 0.5)}",
         "title": f"Will {team} score over {thr} runs in their {inn}?", "yes_sub_title": f"{team} over {thr} runs scored",
         "strike_type": kind, "status": "finalized", "result": result, "settlement_value_dollars": value, "volume_fp": "10.00",
         "open_time": "2026-11-24T08:00:00Z", "close_time": "2026-11-30T08:00:00Z",
         "rules_primary": f"If the total runs scored by {team} in its {inn} is above {thr} in the South Africa vs England Test "
                          "cricket match originally scheduled for Nov 26, 2026 at 3:00 AM EST, then the market resolves to Yes."}
    m["floor_strike" if kind.startswith("greater") else "cap_strike"] = thr
    m.update(kw)
    return m


def candle(ts, bid, ask):
    return {"end_period_ts": int(pd.Timestamp(ts).timestamp()), "yes_bid": {"close_dollars": str(bid)},
            "yes_ask": {"close_dollars": str(ask)}, "price": {"close_dollars": str(bid)}, "volume_fp": "1"}


@unittest.skipIf(it is None, "model dependencies not installed")
class Parse(unittest.TestCase):
    def test_a_real_team_total_contract(self):
        r = it.parse(IPL, {"title": "Royal Challengers Bengaluru vs Gujarat Titans: Team Total Runs"})
        self.assertEqual((r["team_raw"], r["threshold"], r["direction"], r["over"]), ("Royal Challengers Bengaluru", 229.5, "over", 0.0))
        self.assertIsNone(r["team"])                      # not a Test nation
        self.assertIsNone(r["innings"])                   # a T20 total names no innings
        self.assertIn("not two Test nations", r["note"])
        self.assertIn("innings not stated", r["note"])

    def test_a_test_contract(self):
        r = it.parse(contract(), EVENT)
        self.assertEqual((r["a"], r["b"], r["team"], r["scope"], r["innings"], r["threshold"], r["over"], r["note"]),
                         ("South Africa", "England", "England", "team", 1, 349.5, 1.0, ""))

    def test_second_innings_is_read_and_not_confused(self):
        r = it.parse(contract(inn="second innings"), dict(EVENT, title="South Africa vs England: Innings Total Runs"))
        self.assertEqual(r["innings"], 2)

    def test_under_and_at_least(self):
        r = it.parse(contract(kind="less", result="yes"), EVENT)
        self.assertEqual((r["direction"], r["over"]), ("under", 0.0))   # yes on "under" means the total was not over
        r = it.parse(contract(kind="greater_or_equal", thr=350), EVENT)
        self.assertEqual(r["threshold"], 349.5)

    def test_fair_price_settlement_is_void(self):
        r = it.parse(contract(result="", value="0.4300"), EVENT)
        self.assertTrue(np.isnan(r["over"]))
        self.assertIn("void", r["note"])

    def test_open_contract_has_no_outcome(self):
        r = it.parse(contract(status="active", result="", value=""), EVENT)
        self.assertTrue(np.isnan(r["over"]))
        self.assertEqual(r["note"], "")

    def test_a_sides_and_lions(self):
        r = it.parse(contract(), dict(EVENT, title="South Africa A vs England Lions: First Innings Total Runs"))
        self.assertIn("not two Test nations", r["note"])


@unittest.skipIf(it is None, "model dependencies not installed")
class Price(unittest.TestCase):
    def setUp(self):
        self.q = it.quotes([candle("2026-11-26T03:00Z", 0.40, 0.44), candle("2026-11-26T04:30Z", 0.50, 0.54),
                            candle("2026-11-26T05:30Z", 0.10, 0.90), {"end_period_ts": 1, "price": {"close_dollars": "0.3"}}])

    def test_last_two_sided_quote_before_the_time(self):
        p, s, age = it.price_at(self.q, pd.Timestamp("2026-11-26T05:00Z"))
        self.assertAlmostEqual(p, 0.52)
        self.assertAlmostEqual(s, 0.04)
        self.assertAlmostEqual(age, 30.0)

    def test_a_wide_quote_is_not_a_price(self):
        p, s, _ = it.price_at(self.q, pd.Timestamp("2026-11-26T06:00Z"))
        self.assertTrue(np.isnan(p))
        self.assertAlmostEqual(s, 0.80)

    def test_a_stale_quote_or_none(self):
        self.assertTrue(np.isnan(it.price_at(self.q, pd.Timestamp("2026-11-27T05:00Z"))[0]))
        self.assertTrue(np.isnan(it.price_at(self.q, pd.Timestamp("2026-11-25T05:00Z"))[0]))

    def test_trade_only_candles_are_dropped(self):
        self.assertEqual(len(self.q), 3)


@unittest.skipIf(it is None, "model dependencies not installed")
class Chance(unittest.TestCase):
    def test_a_normal_is_recovered(self):
        nd = NormalDist(320, 110)
        q = [nd.inv_cdf(lv) for lv in it.LEVELS]
        for t in (49.5, 199.5, 320, 449.5, 640):          # inside the quantiles and out in both tails
            self.assertAlmostEqual(float(it.p_over(t, q)[0]), 1 - nd.cdf(t), places=6)

    def test_the_stored_quantiles_are_hit(self):
        q = [131, 224, 327, 437, 607]
        for lv, v in zip(it.LEVELS, q):
            self.assertAlmostEqual(float(it.p_over(v, q)[0]), 1 - lv, places=4)
        p = it.p_over(np.arange(0, 900, 10), np.tile(q, (90, 1)))
        self.assertTrue((np.diff(p) < 0).all())           # falls with the threshold

    def test_ladder_normal(self):
        nd = NormalDist(300, 90)
        t = [249.5, 299.5, 349.5]
        mu, sd = it.ladder_normal(t, [1 - nd.cdf(x) for x in t])
        self.assertAlmostEqual(mu, 300, places=3)
        self.assertAlmostEqual(sd, 90, places=3)
        self.assertIsNone(it.ladder_normal([299.5], [0.5]))
        self.assertIsNone(it.ladder_normal([249.5, 349.5], [0.3, 0.6]))   # rising with the threshold: not a ladder

    def test_team_and_match_scope(self):
        fc = pd.DataFrame([dict(match_id="9", team="England", q05=131, q25=224, q50=327, q75=437, q95=607),
                           dict(match_id="9", team="South Africa", q05=100, q25=180, q50=260, q75=350, q95=500)])
        row = lambda **k: dict(dict(match_id="9", team="England", a="South Africa", b="England", scope="team", innings=1, threshold=327.0), **k)
        t = pd.DataFrame([row(), row(scope="match", team=None), row(innings=2), row(match_id=None), row(team="India")])
        p, approx = it.sim_chance(t, fc)
        self.assertAlmostEqual(p[0], 0.5, places=4)
        self.assertTrue(0.3 < p[1] < 0.5 and approx[1] and not approx[0])   # the even mixture of the two sides
        self.assertTrue(np.isnan(p[2:]).all())


@unittest.skipIf(it is None, "model dependencies not installed")
class Published(unittest.TestCase):
    def test_the_last_sheet_before_the_start_is_used(self):
        def sheet(built, q, status="pre", **kw):
            return {"generated_utc": built, "fixtures": [dict({"id": "7", "date": "2026-11-26", "start_utc": "2026-11-26T08:00Z",
                    "status": status, "A": "South Africa", "B": "England", "lineups": {"B": {"source": "announced"}},
                    "proj": {"A": {"t1_mean": 300.0, "t1_q": q}, "B": {"t1_mean": 310.0, "t1_q": [x + 10 for x in q]}}}, **kw)]}
        d = it.published([sheet("2026-11-25T09:00:00Z", [100, 200, 300, 400, 500]), sheet("2026-11-25T21:00:00Z", [110, 210, 310, 410, 510]),
                          sheet("2026-11-26T04:00:00Z", [9, 9, 9, 9, 9], toss={"winner": "England"}),   # toss known: left out
                          sheet("2026-11-26T06:00:00Z", [5, 6, 7, 8, 9]),     # after the price time (05:00), before the start
                          sheet("2026-11-26T09:00:00Z", [1, 2, 3, 4, 5]), sheet("2026-11-27T09:00:00Z", [1, 2, 3, 4, 5], "post")])
        self.assertEqual(len(d), 2)
        r = d[d.team == "England"].iloc[0]
        self.assertEqual((r.match_id, r.q50, r.source, r.xi), ("7", 320.0, "published", "announced"))

    def test_the_published_forecast_comes_before_the_walk_forward_one(self):
        row = lambda mid, src, q50: dict(match_id=mid, team="England", source=src, q05=100, q25=200, q50=q50, q75=400, q95=500)
        w = pd.DataFrame([row("7", "walkforward", 300), row("8", "walkforward", 301)])
        p = pd.DataFrame([row("7", "published", 310), row("9", "published", 311)])
        f = it.forecasts("published", w, p).set_index("match_id")
        self.assertEqual((f.source["7"], f.q50["7"], f.source["8"], f.source["9"], len(f)), ("published", 310, "walkforward", "published", 3))
        f = it.forecasts("walkforward", w, p).set_index("match_id")
        self.assertEqual((f.source["7"], f.q50["7"], len(f)), ("walkforward", 300, 3))


@unittest.skipIf(it is None, "model dependencies not installed")
class Score(unittest.TestCase):
    def table(self, n_tests, sim_sd=110.0, mkt_sd=80.0, seed=3):
        rng, rows, fc = np.random.default_rng(seed), [], []
        for i in range(n_tests):
            mu = 300 + 10 * rng.standard_normal()
            y = mu + mkt_sd * rng.standard_normal()
            fc.append(dict(match_id=str(i), team="England", **{k: NormalDist(mu, sim_sd).inv_cdf(lv) for k, lv in zip(it.QCOLS, it.LEVELS)}))
            for thr in (249.5, 299.5, 349.5):
                rows.append(dict(match_id=str(i), team="England", a="South Africa", b="England", scope="team", innings=1,
                                 threshold=thr, over=float(y > thr), p_h3=1 - NormalDist(mu, mkt_sd).cdf(thr)))
        return pd.DataFrame(rows), pd.DataFrame(fc)

    def test_sources_are_counted_and_the_walk_forward_reading_is_apart(self):
        t, fc = self.table(6)
        fc["source"] = ["published"] * 4 + ["walkforward"] * 2
        out = it.score(t, fc, n=200, fc_walkforward=fc.assign(source="walkforward"))
        self.assertEqual(out["by_source"], {"published": 12, "walkforward": 6})
        self.assertEqual((out["published_only"]["tests"], out["walkforward_secondary"]["tests"]), (4, 6))
        self.assertIn("knows the XI", out["walkforward_secondary"]["note"])

    def test_no_markets(self):
        out = it.score(pd.DataFrame(columns=it.COLS), pd.DataFrame())
        self.assertEqual((out["contracts"], out["tests"], out["verdict"]), (0, 0, "no markets"))

    def test_too_few_tests_is_a_record(self):
        out = it.score(*self.table(5), n=200)
        self.assertEqual((out["tests"], out["scored"]), (5, 15))
        self.assertIn("a record, not a test", out["verdict"])

    def test_a_wider_simulator_is_called_wider(self):
        out = it.score(*self.table(60), n=400)
        w = out["log_sd_ratio"]
        self.assertAlmostEqual(w["value"], np.log(110 / 80), places=3)
        self.assertGreater(w["lo"], 0)
        self.assertIn("simulator wider", out["verdict"])
        self.assertEqual(out["brier"]["diff"]["groups"], 60)

    def test_cluster_boot_keeps_tests_together(self):
        x = np.array([1.0, 1.0, 1.0, 1.0, -1.0, -1.0, -1.0, -1.0])
        whole = it.cluster_boot(x, [0, 0, 0, 0, 1, 1, 1, 1], n=500)
        apart = it.cluster_boot(x, np.arange(8), n=500)
        self.assertEqual((whole["lo"], whole["hi"]), (-1.0, 1.0))   # two Tests: the mean can be anything
        self.assertLess(apart["hi"] - apart["lo"], 2.0)


@unittest.skipIf(it is None, "model dependencies not installed")
class Collector(unittest.TestCase):
    def test_a_refused_run_resumes_without_asking_twice(self):
        ev = dict(EVENT)
        mks = [contract(thr=t) for t in (299.5, 349.5, 399.5)]
        calls, fail = [], {"on": 3}
        real_get, real_events = c.get, c.kalshi_events

        def get(url, params=None, tries=10):
            calls.append(url)
            if len(calls) == fail["on"]:
                raise RuntimeError("gave up on " + url)
            if url.endswith("/markets"):
                return {"markets": mks}
            return {"candlesticks": [candle("2026-11-26T04:00Z", 0.40, 0.44)]}

        c.get, c.kalshi_events = get, lambda series: [ev]
        try:
            with tempfile.TemporaryDirectory() as tmp:
                raw = Path(tmp)
                first = it.collect(raw=raw)
                self.assertTrue(first["stopped"])
                self.assertEqual(first["contracts"], 1)        # markets, one contract's candles, then refused
                fail["on"], n = -1, len(calls)
                second = it.collect(raw=raw)
                self.assertIsNone(second["stopped"])
                self.assertEqual((second["contracts"], second["fetched"]), (3, 2))
                self.assertEqual(len(calls) - n, 2)            # only the two contracts it did not hold
                n = len(calls)
                it.collect(raw=raw)
                self.assertEqual(len(calls), n)                # nothing left to ask for
                t = it.table(raw=raw, fx=pd.DataFrame([dict(match_id="77", date=pd.Timestamp("2026-11-26"), team1="South Africa",
                                                            team2="England")]), starts={})
                self.assertEqual(list(t.columns), it.COLS)
                self.assertEqual((len(t), set(t.match_id), set(t.innings)), (3, {"77"}, {1}))
                self.assertAlmostEqual(t.p_h3.iloc[0], 0.42)   # 04:00 UTC is four hours before the 08:00 start
        finally:
            c.get, c.kalshi_events = real_get, real_events


@unittest.skipIf(it is None, "model dependencies not installed")
class Rejected(unittest.TestCase):
    """A request the server rejects outright (collect.get raises any 4xx other than 429 at once)."""

    def run_with(self, reject):
        mks = [contract(thr=t) for t in (299.5, 349.5, 399.5)]
        calls = []
        real_get, real_events = c.get, c.kalshi_events

        def get(url, params=None, tries=10):
            calls.append(url)
            if reject(url):
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            return {"markets": mks} if url.endswith("/markets") else {"candlesticks": [candle("2026-11-26T04:00Z", 0.40, 0.44)]}

        c.get, c.kalshi_events = get, lambda series: [dict(EVENT)]
        try:
            with tempfile.TemporaryDirectory() as tmp:
                done = it.collect(raw=Path(tmp))
                return done, calls, sorted(f.name for f in (Path(tmp) / it.SERIES).iterdir())
        finally:
            c.get, c.kalshi_events = real_get, real_events

    def test_a_rejected_contract_is_recorded_and_the_rest_collected(self):
        tick = contract(thr=349.5)["ticker"]
        done, calls, files = self.run_with(lambda url: tick in url)
        self.assertIsNone(done["stopped"])
        self.assertEqual((done["contracts"], len(done["errors"])), (2, 1))
        self.assertEqual((done["errors"][0]["what"], done["errors"][0]["code"]), (tick, 404))
        self.assertIn("errors.json.gz", files)
        self.assertNotIn(f"candles_{tick}.json.gz", files)

    def test_a_contract_moved_to_the_historical_tier_is_found_there(self):
        done, calls, files = self.run_with(lambda url: "/series/" in url)
        self.assertEqual((done["contracts"], done["errors"]), (3, []))
        self.assertEqual(sum("/historical/markets/" in u for u in calls), 3)


if __name__ == "__main__":
    unittest.main()
