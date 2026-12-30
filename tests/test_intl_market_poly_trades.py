"""Prices from Polymarket's trade records (synthetic events and fixtures)."""
import json
import unittest

import pandas as pd

try:
    from models.intl.market import poly_trades as pt
except ImportError:
    pt = None

START = pd.Timestamp("2025-05-18 10:00", tz="UTC")


def at(minutes):
    """Epoch seconds, `minutes` before START."""
    return int(START.timestamp()) - 60 * minutes


def ipl(eid="1", listed="2025-05-18 14:00:00+00", outcomes=("Rajasthan Royals", "Punjab Kings"), paid=("0", "1")):
    return {"id": eid, "title": " vs. ".join(outcomes), "closed": True,
            "markets": [{"outcomes": json.dumps(outcomes), "outcomePrices": json.dumps(paid), "gameStartTime": listed}]}


def test_event():
    mk = lambda name, yes: {"groupItemTitle": name, "outcomes": '["Yes", "No"]', "outcomePrices": json.dumps(yes),
                            "gameStartTime": "2025-05-18 10:00:00+00"}
    return {"id": "7", "title": "Test Match: England vs India", "closed": True,
            "markets": [mk("India", ["0", "1"]), mk("Draw", ["0", "1"]), mk("England", ["1", "0"])]}


FX = pd.DataFrame([("99", "ipl", "Rajasthan Royals", "Punjab Kings", START), ("50", "test", "England", "India", START)],
                  columns=["match_id", "fmt", "a", "b", "start"])


@unittest.skipIf(pt is None, "model dependencies not installed")
class PolyTrades(unittest.TestCase):
    def test_reads_the_last_trade_before_the_real_start(self):
        # listed four hours late: the 0.05 traded during the match must not be read
        rows = [[at(-60), 0, 0.05, 100], [at(5), 0, 0.30, 10], [at(20), 1, 0.60, 30], [at(40), 0, 0.50, 10]]
        p, t, u = pt.table([{"event": ipl(), "trades": {"ab": rows}}], FX, {})
        r = p.set_index("state").loc["post_toss"]
        self.assertEqual((r.match_id, r.start), ("99", START))
        self.assertAlmostEqual(r.p_team1, 0.40)                          # 1 - 0.60, bought on the other side
        self.assertAlmostEqual(r.p_vwap, (0.40 * 30 + 0.50 * 10) / 40)
        self.assertEqual((r.n_hour, r.age_min, r.market_won), (2, 10.0, "Punjab Kings"))
        self.assertAlmostEqual(r.usd, 0.60 * 30 + 0.50 * 10)
        self.assertEqual(len(t), 3)                                      # the trade at five minutes is kept, the one in play is not
        self.assertEqual(len(u), 0)

    def test_an_old_trade_is_not_a_price(self):
        p, _, _ = pt.table([{"event": ipl(), "trades": {"ab": [[at(10 + pt.MAX_AGE + 1), 0, 0.5, 10]]}}], FX, {})
        self.assertNotIn("post_toss", set(p.state))
        self.assertIn("pre_news", set(p.state))

    def test_three_way_test(self):
        tr = {"a": [[at(30), 0, 0.45, 10]], "b": [[at(90), 1, 0.65, 10]], "draw": [[at(20), 0, 0.30, 10]]}
        p, _, _ = pt.table([{"event": test_event(), "trades": tr}], FX, {})
        r = p.set_index("state").loc["post_toss"]
        self.assertEqual((r.team1, r.team2, r.market_won), ("England", "India", "England"))
        self.assertAlmostEqual(r.overround, 0.10)
        self.assertAlmostEqual(r.p_team1 + r.p_team2 + r.p_draw, 1)
        self.assertAlmostEqual(r.p_team2, 0.35 / 1.10)
        self.assertEqual(r.age_min, 80.0)                                # the stalest leg
        self.assertTrue(pd.isna(r.p_vwap))                               # one leg has no trade in the hour
        del tr["draw"][0]
        self.assertEqual(len(pt.table([{"event": test_event(), "trades": tr}], FX, {})[0]), 0)

    def test_two_markets_on_one_match(self):
        small, big = [[at(30), 0, 0.50, 1]], [[at(30), 0, 0.40, 500]]
        p, _, _ = pt.table([{"event": ipl("1"), "trades": {"ab": big}}, {"event": ipl("2"), "trades": {"ab": small}}], FX, {})
        self.assertEqual(set(p.event), {"1"})

    def test_keys(self):
        p, _, u = pt.table([{"event": ipl(listed="2025-05-21 14:00:00+00"), "trades": {"ab": []}}], FX, {})
        self.assertEqual((len(p), len(u)), (0, 1))
        self.assertEqual(pt.key("8", "odi", "England", "India", START, FX, {"8": "77"})[0], "77")   # the tracked table's match

    def test_which_events(self):
        self.assertEqual(pt.result_market(ipl())[:3], ("ipl", "Rajasthan Royals", "Punjab Kings"))
        self.assertIsNone(pt.result_market(ipl(outcomes=("Yes", "No"))))
        self.assertEqual(pt.franchises(["Kolkata ", "Bangalore"], "Royal Challengers Bangalore vs. Kolkata Knight Riders"),
                         ["Kolkata Knight Riders", "Royal Challengers Bengaluru"])       # cities, not in the title's order
        self.assertIsNone(pt.franchises(["Kolkata", "Kolkata"], "Royal Challengers Bangalore vs. Kolkata Knight Riders"))
        self.assertIsNone(pt.result_market(ipl(listed="2026-05-18 14:00:00+00")))
        old = {"description": "scheduled to begin August 7, 2024, 5:00 AM ET."}
        self.assertEqual(pt.begins({"markets": [old]}, old), pd.Timestamp("2024-08-07 09:00", tz="UTC"))


if __name__ == "__main__":
    unittest.main()
