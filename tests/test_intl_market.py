"""Test match market prices: margin removal, three-way handling, match keying and staleness (synthetic responses)."""
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

try:
    from models.intl.market.collect import ODDSPAPI_BOOK_GROUPS, kalshi_start, nation, poly_test, sides
    from models.intl.market.prices import (COLS, DNB_BOOKS, FEEDS, kalshi_candle, key, load_prices, normalise, odds_series,
                                           poly_series, price)
except ImportError:
    price = None

START = pd.Timestamp("2026-08-19 10:00", tz="UTC")


def leg(points):
    """A leg series from [(hours before start, price)]."""
    return pd.DataFrame({"ts": [START - timedelta(hours=h) for h, _ in points], "price": [p for _, p in points],
                         "spread": 0.02, "volume": 10.0, "limit": 100.0})


def market(source, structure, legs, a="England", b="Pakistan", start=START, **more):
    return dict(dict(source=source, market_id="m", a=a, b=b, start=start, structure=structure, legs=legs,
                     volume_total=1000.0, volume_unit="contracts"), **more)


def history(book, outcome, rows):
    """An OddsPapi historical-odds response for one outcome: rows = [(createdAt, odds, active)]."""
    players = [{"createdAt": t, "price": o, "limit": 50.0, "active": a, "exchangeMeta": None} for t, o, a in rows]
    return {"bookmakers": {book: {"markets": {"271": {"outcomes": {outcome: {"players": {"0": players}}}}}}}}


@unittest.skipIf(price is None, "model dependencies not installed")
class ThreeWay(unittest.TestCase):
    def test_three_binary_margin_removed_proportionally(self):
        m = market("kalshi", "three_binary", {"a": leg([(2, 0.50)]), "b": leg([(2, 0.30)]), "d": leg([(2, 0.25)])})
        q = price(m, START)
        self.assertAlmostEqual(q["overround"], 0.05)
        self.assertAlmostEqual(q["p_a"] + q["p_b"] + q["p_d"], 1.0)
        self.assertAlmostEqual(q["p_a"], 0.50 / 1.05)
        self.assertAlmostEqual(q["p_two"], 0.50 / 0.80)                    # A / (A + B), draw left out
        self.assertAlmostEqual(q["p_half"], (0.50 + 0.25 / 2) / 1.05)     # what a draw-settles-50-50 market prices

    def test_missing_draw_leg_is_no_price(self):
        m = market("kalshi", "three_binary", {"a": leg([(2, 0.5)]), "b": leg([(2, 0.3)])})
        self.assertIsNone(price(m, START))

    def test_draw_half_market(self):
        m = market("kalshi", "two_way_half", {"a": leg([(1, 0.62)]), "b": leg([(1, 0.40)])})
        q = price(m, START)
        self.assertAlmostEqual(q["p_half"], 0.62 / 1.02)
        self.assertTrue(np.isnan(q["p_two"]) and np.isnan(q["p_a"]))

    def test_book_without_draw_gives_two_way_only(self):
        r = [history("pinnacle", "271", [("2026-08-18T10:00:00Z", 2.0, True)]),
             history("pinnacle", "272", [("2026-08-18T10:00:00Z", 3.0, True)])]
        legs = {k: odds_series(x, "pinnacle", o).assign(price=lambda d: 1 / d["odds"], spread=np.nan, volume=np.nan)
                for k, x, o in zip("ab", r, ("271", "272"))}
        q = price(market("pinnacle", "two_sides_no_draw", legs), START)
        self.assertAlmostEqual(q["p_two"], 0.5 / (0.5 + 1 / 3))
        self.assertTrue(np.isnan(q["p_d"]))
        self.assertEqual(q["liquidity"], 50.0)

    def test_exchange_book_being_formed_is_not_a_price(self):
        m = market("betfair", "two_sides_no_draw", {"a": leg([(1, 1 / 1.33)]), "b": leg([(1, 1 / 1.33)])})
        self.assertIsNone(price(m, START))

    def test_legs_that_do_not_sum_to_one_are_not_a_price(self):
        dead = market("polymarket", "three_binary", {"a": leg([(2, 0.505)]), "b": leg([(2, 0.495)]), "d": leg([(2, 0.505)])})
        self.assertIsNone(price(dead, START))                       # three midpoints of 0.50: no book, sum 1.505
        thin = market("polymarket", "three_binary", {"a": leg([(2, 0.225)]), "b": leg([(2, 0.34)]), "d": leg([(2, 0.125)])})
        self.assertIsNone(price(thin, START))                       # sum 0.69
        wide = market("kalshi", "three_binary", {"a": leg([(2, 0.755)]), "b": leg([(2, 0.235)]), "d": leg([(2, 0.085)])})
        self.assertAlmostEqual(price(wide, START)["overround"], 0.075)   # a wide but real book is kept


@unittest.skipIf(price is None, "model dependencies not installed")
class Bookmakers(unittest.TestCase):
    def book(self, structure, legs, source="draftkings", market_id="f/273"):
        return market(source, structure, legs, market_id=market_id, book=True)

    def test_three_way_book_keeps_a_bookmaker_margin(self):
        legs = {"a": leg([(2, 1 / 1.76)]), "d": leg([(2, 1 / 4.75)]), "b": leg([(2, 1 / 3.15)])}   # sums to 1.096
        q = price(self.book("three_binary", legs), START)
        self.assertAlmostEqual(q["overround"], 1 / 1.76 + 1 / 4.75 + 1 / 3.15 - 1)
        self.assertAlmostEqual(q["p_a"] + q["p_b"] + q["p_d"], 1.0)
        self.assertAlmostEqual(q["p_two"], (1 / 1.76) / (1 / 1.76 + 1 / 3.15))
        self.assertEqual(q["liquidity"], 100.0)
        wide = {"a": leg([(2, 1 / 1.60)]), "d": leg([(2, 1 / 4.2)]), "b": leg([(2, 1 / 3.6)])}     # 1.141, a William Hill margin
        self.assertAlmostEqual(price(self.book("three_binary", wide), START)["overround"], 1 / 1.6 + 1 / 4.2 + 1 / 3.6 - 1)
        self.assertIsNone(price(market("kalshi", "three_binary", wide), START))          # the same sum is no price on an exchange
        dead = {"a": leg([(2, 0.5)]), "d": leg([(2, 0.4)]), "b": leg([(2, 0.4)])}        # 1.30: not a book
        self.assertIsNone(price(self.book("three_binary", dead), START))

    def test_draw_no_bet_is_the_two_way_price(self):
        legs = {"a": leg([(2, 1 / 1.45)]), "b": leg([(2, 1 / 2.55)])}                    # sums to 1.082
        q = price(self.book("draw_no_bet", legs, market_id="f/271"), START)
        self.assertAlmostEqual(q["p_two"], (1 / 1.45) / (1 / 1.45 + 1 / 2.55))
        self.assertAlmostEqual(q["overround"], 1 / 1.45 + 1 / 2.55 - 1)
        self.assertTrue(np.isnan(q["p_d"]) and np.isnan(q["p_a"]))
        low = {"a": leg([(2, 0.50)]), "b": leg([(2, 0.40)])}                             # 0.90 cannot be draw no bet
        self.assertIsNone(price(self.book("draw_no_bet", low, market_id="f/271"), START))
        self.assertIsNotNone(price(self.book("two_sides_no_draw", low, "unibet", "f/271"), START))

    def test_twelve_hours_stale_for_a_bookmaker(self):
        legs = {"a": leg([(13, 0.5)]), "b": leg([(13, 0.4)])}
        self.assertIsNone(price(self.book("two_sides_no_draw", legs, "unibet", "f/271"), START))
        legs = {"a": leg([(11, 0.5)]), "b": leg([(11, 0.4)])}
        self.assertIsNotNone(price(self.book("two_sides_no_draw", legs, "unibet", "f/271"), START))

    def test_one_row_per_bookmaker_three_way_first(self):
        fx = pd.DataFrame({"match_id": ["1"], "date": pd.to_datetime(["2026-08-19"]), "team1": ["Pakistan"], "team2": ["England"],
                           "winner": None, "result": None})
        three = {"a": leg([(30, 0.55), (2, 0.56)]), "d": leg([(30, 0.20), (2, 0.20)]), "b": leg([(30, 0.31), (2, 0.30)])}
        dnb = {"a": leg([(30, 0.67), (2, 0.68)]), "b": leg([(30, 0.39), (2, 0.38)])}
        late = {k: v.iloc[1:] for k, v in three.items()}                                  # the three-way opens after h24
        t, _ = normalise([self.book("draw_no_bet", dnb, market_id="f/271"), self.book("three_binary", late)], fx)
        self.assertEqual(len(t), 2)
        self.assertEqual(t.set_index("state")["structure"].to_dict(), {"close": "three_binary", "h24": "draw_no_bet"})
        self.assertEqual(t["liquidity_unit"].unique().tolist(), ["max stake at price"])
        self.assertAlmostEqual(t.set_index("state").loc["h24", "p_team1_two_way"], 1 - 0.67 / (0.67 + 0.39))

    def test_book_lists_are_consistent(self):
        captured = {b for g in ODDSPAPI_BOOK_GROUPS for b in g}
        self.assertTrue(set(DNB_BOOKS) <= captured)
        self.assertTrue(set(FEEDS) <= captured)
        self.assertTrue(all(len(g) <= 3 for g in ODDSPAPI_BOOK_GROUPS))                  # the API's limit per request
        self.assertEqual(len(captured), sum(len(g) for g in ODDSPAPI_BOOK_GROUPS))


@unittest.skipIf(price is None, "model dependencies not installed")
class Staleness(unittest.TestCase):
    def test_price_never_after_the_state(self):
        m = market("kalshi", "two_way_half", {"a": leg([(30, 0.5), (20, 0.6), (-1, 0.9)]),
                                              "b": leg([(30, 0.5), (20, 0.4), (-1, 0.1)])})
        self.assertAlmostEqual(price(m, START)["p_half"], 0.6)
        self.assertAlmostEqual(price(m, START - timedelta(hours=24))["p_half"], 0.5)

    def test_limit_depends_on_source(self):
        legs = {"a": leg([(30, 0.5)]), "b": leg([(30, 0.4)])}
        self.assertIsNone(price(market("betfair", "two_sides_no_draw", legs), START))       # 12 hours
        self.assertIsNotNone(price(market("pinnacle", "two_sides_no_draw", legs), START))   # 48 hours: a standing quote
        self.assertIsNone(price(market("pinnacle", "two_sides_no_draw", legs), START, timedelta(hours=6)))

    def test_withdrawn_quote_is_missing(self):
        s = odds_series(history("betfair-ex", "271", [("2026-08-19T08:00:00Z", 2.0, True),
                                                      ("2026-08-19T09:00:00Z", 2.1, False)]), "betfair-ex", "271")
        legs = {"a": s.assign(price=1 / s["odds"], spread=np.nan, volume=np.nan), "b": leg([(3, 0.4)])}
        self.assertIsNone(price(market("betfair", "two_sides_no_draw", legs), START))
        self.assertIsNotNone(price(market("betfair", "two_sides_no_draw", legs), START - timedelta(hours=1.5)))


@unittest.skipIf(price is None, "model dependencies not installed")
class Keying(unittest.TestCase):
    fx = pd.DataFrame({"match_id": ["1", "2", "3"], "date": pd.to_datetime(["2026-08-19", "2026-08-27", "2026-11-27"]),
                       "team1": ["Pakistan", "England", "New Zealand"], "team2": ["England", "Pakistan", "India"],
                       "winner": None, "result": None})

    def test_by_teams_and_date(self):
        self.assertEqual(key(market("kalshi", "x", {}), self.fx).match_id, "1")
        self.assertEqual(key(market("kalshi", "x", {}, start=START + timedelta(days=8)), self.fx).match_id, "2")
        self.assertIsNone(key(market("kalshi", "x", {}, start=START + timedelta(days=4)), self.fx))
        # Christchurch first ball is the evening before in UTC
        nz = market("kalshi", "x", {}, a="India", b="New Zealand", start=pd.Timestamp("2026-11-26 22:00", tz="UTC"))
        self.assertEqual(key(nz, self.fx).match_id, "3")

    def test_orientation_follows_cricsheet(self):
        m = market("kalshi", "three_binary", {"a": leg([(2, 0.60)]), "b": leg([(2, 0.20)]), "d": leg([(2, 0.20)])})
        t, u = normalise([m], self.fx)
        c = t[t["state"] == "close"].iloc[0]
        self.assertEqual((c.match_id, c.team1), ("1", "Pakistan"))
        self.assertAlmostEqual(c.p_team1, 0.20)
        self.assertAlmostEqual(c.p_team2, 0.60)
        self.assertAlmostEqual(c.p_team1_two_way, 0.25)
        self.assertEqual(list(t.columns), COLS)
        self.assertEqual(len(u), 0)

    def test_close_is_never_read_after_the_scheduled_start(self):
        # the market lists its start an hour late: its last tick before that is from the first session
        late = START + timedelta(hours=1)
        legs = {"a": leg([(2, 0.60), (-0.5, 0.30)]), "b": leg([(2, 0.20), (-0.5, 0.40)]), "d": leg([(2, 0.20), (-0.5, 0.30)])}
        own, _ = normalise([market("kalshi", "three_binary", legs, start=late)], self.fx, {})
        self.assertAlmostEqual(own[own["state"] == "close"].iloc[0].p_team2, 0.30)
        t, _ = normalise([market("kalshi", "three_binary", legs, start=late)], self.fx, {"1": START})
        c = t[t["state"] == "close"].iloc[0]
        self.assertAlmostEqual(c.p_team2, 0.60)
        self.assertEqual(c.start, START)
        # a scheduled start later than the market's own changes nothing
        t, _ = normalise([market("kalshi", "three_binary", legs)], self.fx, {"1": late})
        self.assertAlmostEqual(t[t["state"] == "close"].iloc[0].p_team2, 0.60)

    def test_unmatched_reported(self):
        t, u = normalise([market("kalshi", "x", {}, a="Afghanistan", b="Zimbabwe")], self.fx)
        self.assertEqual((len(t), len(u)), (0, 1))

    def test_round_trip(self):
        m = market("kalshi", "three_binary", {"a": leg([(30, 0.6), (2, 0.6)]), "b": leg([(30, 0.2), (2, 0.2)]),
                                              "d": leg([(30, 0.2), (2, 0.2)])})
        t, _ = normalise([m], self.fx)
        with tempfile.TemporaryDirectory() as d:
            t.to_csv(Path(d) / "p.csv.gz", index=False)
            c = load_prices("close", Path(d) / "p.csv.gz")
            self.assertEqual(c["match_id"].tolist(), ["1"])
            self.assertEqual(len(load_prices(None, Path(d) / "p.csv.gz")), 2)


@unittest.skipIf(price is None, "model dependencies not installed")
class Names(unittest.TestCase):
    def test_senior_men_only(self):
        self.assertEqual(sides("Test Match: South Africa vs Australia"), ("South Africa", "Australia"))
        self.assertEqual(sides("World Test Championship: Australia vs England (Game 3)"), ("Australia", "England"))
        self.assertEqual(sides("Cricket: England vs India - 4th Test Match"), ("England", "India"))
        for t in ("South Africa A vs England Lions", "Germany vs Austria", "CSA Invitation XI vs England",
                  "Women's Test: South Africa Women vs India Women", "Youth Test Match: England Under-19s vs Pakistan Under-19s"):
            self.assertIsNone(sides(t), t)
        self.assertEqual(nation(" England "), "England")
        self.assertIsNone(nation("India A"))

    def test_polymarket_structures(self):
        mk = lambda item: {"groupItemTitle": item, "outcomes": '["Yes", "No"]'}
        ev = {"title": "Test Match: Sri Lanka vs India", "markets": [mk("Sri Lanka"), mk("Draw"), mk("India")]}
        self.assertEqual(poly_test(ev), ("Sri Lanka", "India", "three_binary"))
        old = {"title": "India vs. Australia - 5th Cricket Test Match",
               "markets": [{"outcomes": '["India", "Australia"]', "description": "the 5th Test match"}]}
        self.assertEqual(poly_test(old), ("India", "Australia", "two_way_half"))
        t20 = {"title": "USA vs. India - Cricket T20 World Cup", "markets": [{"outcomes": '["USA", "India"]'}]}
        self.assertIsNone(poly_test(t20))

    def test_kalshi_candle_formats(self):
        hist = {"end_period_ts": 1778120580, "price": {"close": None}, "volume": "3.00",
                "yes_ask": {"close": "0.5700"}, "yes_bid": {"close": "0.4300"}}
        live = {"end_period_ts": 1778120580, "price": {"previous_dollars": "0.41"}, "volume_fp": "0.00",
                "yes_ask": {"close_dollars": "0.4100"}, "yes_bid": {"close_dollars": "0.3500"}}
        one_sided = {"end_period_ts": 1778120580, "price": {"close": "0.52"}, "yes_ask": {"close": "0.6"}}
        self.assertEqual(kalshi_candle(hist)[1:], (0.5, 0.57 - 0.43, 3.0))
        self.assertAlmostEqual(kalshi_candle(live)[1], 0.38)
        self.assertEqual(kalshi_candle(one_sided)[1], 0.52)   # no bid: last trade
        self.assertIsNone(kalshi_candle({"end_period_ts": 1778120580, "yes_ask": {"close": "0.6"}}))

    def test_polymarket_v2_history(self):
        t0 = int(START.timestamp())
        rows = [{"timestamp": t0 - 900, "price": 0.40, "resolution_seconds": 300},
                {"timestamp": t0 - 300, "price": 0.42, "resolution_seconds": 300},   # ends at the first ball
                {"timestamp": t0, "price": 0.55, "resolution_seconds": 300},         # in play
                {"timestamp": t0 + 3600, "price": 1.0, "resolution_seconds": 0}]     # the price now, not history
        s = poly_series(rows)
        self.assertEqual(len(s), 3)
        self.assertEqual(s["ts"].iloc[0], START - timedelta(minutes=10))             # dated at the bucket's end
        legs = {"a": s, "b": s.assign(price=1 - s["price"] - 0.1), "d": s.assign(price=0.1)}
        q = price(market("polymarket", "three_binary", legs), START)
        self.assertAlmostEqual(q["p_a"], 0.42)                                        # never the in-play bucket
        self.assertTrue(price(market("polymarket", "three_binary", legs), START + timedelta(hours=13)) is None)

    def test_kalshi_start(self):
        ev = {"event_ticker": "KXTESTMATCH-26NOV261700INDNZ"}
        self.assertEqual(str(kalshi_start(ev, {})), "2026-11-26 22:00:00+00:00")   # 5 PM EST
        ev = {"event_ticker": "KXCRICKETTESTMATCH-25DEC16ENGAUS"}
        mk = {"rules_primary": "originally scheduled for Dec 16, 2025, then", "expected_expiration_time": "2025-12-17T02:30:00Z"}
        self.assertEqual(str(kalshi_start(ev, mk)), "2025-12-16 23:30:00+00:00")


if __name__ == "__main__":
    unittest.main()
