"""ODI market capture: which events are men's ODIs between Test nations, and the price table (synthetic events)."""
import json
import unittest
from datetime import timedelta

import pandas as pd

try:
    from models.intl.market import odi
except ImportError:
    odi = None

START = pd.Timestamp("2026-11-13 02:00", tz="UTC")


def event(title, outcomes, kind="moneyline", description="", extra=()):
    """A Polymarket event with one result market and any extra markets [(sportsMarketType, outcomes)]."""
    mk = lambda k, o, i: {"sportsMarketType": k, "outcomes": json.dumps(o), "description": description,
                          "clobTokenIds": json.dumps([f"t{i}a", f"t{i}b"]), "gameStartTime": "2026-11-13 02:00:00+00",
                          "volume": "5000"}
    return {"id": "1", "title": title, "markets": [mk(kind, outcomes, 0)] + [mk(k, o, i + 1) for i, (k, o) in enumerate(extra)]}


def leg(points):
    """A leg series from [(minutes before start, price)]."""
    return pd.DataFrame({"ts": [START - timedelta(minutes=m) for m, _ in points], "price": [p for _, p in points],
                         "spread": 0.02, "volume": 10.0})


def market(source, legs, a="New Zealand", b="India", start=START):
    return dict(source=source, market_id="m", a=a, b=b, start=start, structure="two_way_half", legs=legs,
                volume_total=1000.0, volume_unit="contracts")


FX = pd.DataFrame({"match_id": ["9", "10"], "date": pd.to_datetime(["2026-11-13", "2026-11-14"]),
                   "team1": ["India", "India"], "team2": ["New Zealand", "New Zealand"], "winner": ["India", "India"],
                   "result": ["win", "win"]})


@unittest.skipIf(odi is None, "model dependencies not installed")
class WhichEvents(unittest.TestCase):
    def test_odi_named_in_the_title(self):
        t = odi.poly_odi(event("India Tour of New Zealand ODIs: New Zealand vs India", ["New Zealand", "India"]))
        self.assertEqual(t[:2], ("New Zealand", "India"))
        self.assertIsNotNone(odi.poly_odi(event("India vs. Sri Lanka - 1st Cricket ODI Match", ["Sri Lanka", "India"])))

    def test_odi_named_only_in_the_rules(self):
        d = "This market refers to the cricket match between England and South Africa in ODI Series England vs South Africa."
        self.assertIsNotNone(odi.poly_odi(event("Cricket: England vs. South Africa (Match 1)", ["England", "South Africa"], description=d)))
        self.assertIsNone(odi.poly_odi(event("Cricket: England vs. South Africa (Match 1)", ["England", "South Africa"])))

    def test_other_formats_and_sides_are_left_out(self):
        no = [event("Australia T20 Series: Australia vs India", ["Australia", "India"], description="an ODI-length warm up"),
              event("ODI Series India Women vs Australia Women", ["India", "Australia"]),
              event("ODI Series Hong Kong vs Kuwait: Hong Kong, China vs Kuwait", ["Hong Kong, China", "Kuwait"]),
              event("ODI Series Zimbabwe A vs Ireland A", ["Zimbabwe", "Ireland"]),
              event("Hong Kong Sixes: India vs Pakistan", ["India", "Pakistan"]),
              event("Asian Games Men: India vs Sri Lanka", ["India", "Sri Lanka"]),
              event("World Test Championship: India vs South Africa", ["India", "South Africa"], description="ODI")]
        for e in no:
            self.assertIsNone(odi.poly_odi(e), e["title"])

    def test_prop_events_are_left_out_and_side_markets_ignored(self):
        props = event("ODI Series Bangladesh vs Pakistan: Bangladesh vs Pakistan - Team Top Batter", ["Yes", "No"],
                      kind="cricket_team_top_batter")
        self.assertIsNone(odi.poly_odi(props))
        more = event("ODI Series Bangladesh vs Pakistan: Bangladesh vs Pakistan - More Markets", ["Bangladesh", "Pakistan"],
                     kind="cricket_toss_winner")
        self.assertIsNone(odi.poly_odi(more))
        full = event("ODI Series Bangladesh vs Pakistan: Bangladesh vs Pakistan", ["Bangladesh", "Pakistan"],
                     extra=[("cricket_toss_winner", ["Bangladesh", "Pakistan"]), ("cricket_completed_match", ["Yes", "No"])])
        self.assertEqual(odi.poly_odi(full)[2]["sportsMarketType"], "moneyline")

    def test_pair_reads_titles_in_order_and_refuses_three_sides(self):
        self.assertEqual(odi.pair("Sri Lanka vs India ODI Match"), ("Sri Lanka", "India"))
        self.assertEqual(odi.pair("West Indies vs India"), ("West Indies", "India"))
        self.assertIsNone(odi.pair("Tri-series: Pakistan, Sri Lanka and Zimbabwe"))
        self.assertIsNone(odi.pair("India Women vs Australia Women"))
        self.assertIsNone(odi.pair("Nepal vs India"))


@unittest.skipIf(odi is None, "model dependencies not installed")
class Table(unittest.TestCase):
    def test_states_and_orientation(self):
        # the market lists New Zealand first; cricsheet has India as team1
        m = market("polymarket", {"a": leg([(2000, 0.40), (300, 0.42), (20, 0.50)]), "b": leg([(2000, 0.60), (300, 0.58), (20, 0.50)])})
        t, u = odi.table([m], FX, {})
        self.assertEqual(len(u), 0)
        got = t.set_index("state")["p_team1_half"]
        self.assertAlmostEqual(got["h24"], 0.60)
        self.assertAlmostEqual(got["pre_news"], 0.58)
        self.assertAlmostEqual(got["post_toss"], 0.50)
        self.assertEqual(set(t["match_id"]), {"9"})      # the match of the 13th, not the one a day later
        self.assertEqual(t["team1"].iloc[0], "India")

    def test_post_toss_price_is_read_before_the_first_ball(self):
        m = market("kalshi", {"a": leg([(60, 0.40), (5, 0.70)]), "b": leg([(60, 0.60), (5, 0.30)])})
        t, _ = odi.table([m], FX, {})
        self.assertAlmostEqual(t.set_index("state")["p_team1_half"]["post_toss"], 0.60)   # the tick five minutes out is not used

    def test_margin_is_shared_and_dead_books_refused(self):
        m = market("kalshi", {"a": leg([(30, 0.63)]), "b": leg([(30, 0.42)])})
        t, _ = odi.table([m], FX, {})
        self.assertAlmostEqual(t["p_team1_half"].iloc[0], 0.42 / 1.05)
        self.assertAlmostEqual(t["overround"].iloc[0], 0.05)
        dead = market("kalshi", {"a": leg([(30, 0.50)]), "b": leg([(30, 0.20)])})
        self.assertEqual(len(odi.table([dead], FX, {})[0]), 0)
        # 0.05 bid, 0.95 offered on both sides: the mids sum to one and mean nothing
        wide = market("kalshi", {"a": leg([(30, 0.50)]).assign(spread=0.90), "b": leg([(30, 0.50)]).assign(spread=0.90)})
        self.assertEqual(len(odi.table([wide], FX, {})[0]), 0)

    def test_a_late_market_start_is_replaced_by_the_scheduled_one(self):
        # the market puts the start seven hours late, so its last "pre-match" tick is from the second innings
        late = START + timedelta(hours=7)
        legs = {"a": leg([(600, 0.40), (30, 0.42), (-200, 0.90)]), "b": leg([(600, 0.60), (30, 0.58), (-200, 0.10)])}
        own, _ = odi.table([market("kalshi", legs, start=late)], FX, {})
        self.assertAlmostEqual(own.set_index("state")["p_team1_half"]["post_toss"], 0.10)
        self.assertTrue(own["espn_start"].isna().all())
        t, _ = odi.table([market("kalshi", legs, start=late)], FX, {"9": START})
        row = t.set_index("state").loc["post_toss"]
        self.assertAlmostEqual(row["p_team1_half"], 0.58)
        self.assertEqual((row["start"], row["market_start"], row["espn_start"]), (START, late, START))

    def test_an_early_market_start_is_kept(self):
        # the other way round: the scheduled start is later than the market's, and the market's is still the one used
        legs = {"a": leg([(600, 0.40), (30, 0.42), (5, 0.90)]), "b": leg([(600, 0.60), (30, 0.58), (5, 0.10)])}
        t, _ = odi.table([market("kalshi", legs)], FX, {"9": START + timedelta(hours=5)})
        row = t.set_index("state").loc["post_toss"]
        self.assertAlmostEqual(row["p_team1_half"], 0.58)
        self.assertEqual((row["start"], row["espn_start"]), (START, START + timedelta(hours=5)))

    def test_a_postponed_match_is_keyed_by_when_its_winner_was_declared(self):
        # games listed for the 13th and 15th were played on the 14th and 16th
        fx = pd.DataFrame({"match_id": ["1", "2", "3"], "date": pd.to_datetime(["2025-11-11", "2025-11-14", "2025-11-16"]),
                           "team1": "Pakistan", "team2": "Sri Lanka", "winner": "Pakistan", "result": "win"})
        ts = lambda x: pd.Timestamp(x, tz="UTC")
        legs = lambda t0: {k: pd.DataFrame({"ts": [t0 - timedelta(hours=30), t0 - timedelta(hours=2)], "price": [v, v],
                                            "spread": 0.02, "volume": 10.0}) for k, v in (("a", 0.6), ("b", 0.4))}
        mk = lambda i, start, settled: dict(market("polymarket", legs(ts(start)), a="Pakistan", b="Sri Lanka", start=ts(start)),
                                            market_id=i, settled=settled and ts(settled), won="Pakistan")
        g2, g3 = mk("g2", "2025-11-13 05:00", "2025-11-14 20:03"), mk("g3", "2025-11-15 05:00", "2025-11-16 19:15")
        starts = {"2": ts("2025-11-14 09:30"), "3": ts("2025-11-16 09:30")}
        t, u = odi.table([g3, g2], fx, starts)
        got = t.drop_duplicates("market_id").set_index("market_id")
        self.assertEqual((got.loc["g2", "match_id"], got.loc["g3", "match_id"]), ("2", "3"))
        self.assertEqual(set(t["keyed_by"]), {"settlement"})
        self.assertEqual(got.loc["g2", "start"], ts("2025-11-13 05:00"))          # read at the listed date, a day early
        self.assertEqual(len(u), 0)
        # with no settlement time neither is guessed
        t, u = odi.table([mk("g2", "2025-11-13 05:00", None), mk("g3", "2025-11-15 05:00", None)], fx, starts)
        self.assertEqual((len(t), len(u)), (0, 2))

    def test_an_abandoned_match_is_not_moved_to_its_neighbour(self):
        # no ball bowled on the 10th: cricsheet has no match, and the market paid half each that day
        fx = pd.DataFrame({"match_id": ["1", "2"], "date": pd.to_datetime(["2026-11-07", "2026-11-13"]), "team1": "India",
                           "team2": "New Zealand", "winner": "India", "result": "win"})
        m = dict(market("kalshi", {"a": leg([(30, 0.5)]), "b": leg([(30, 0.5)])}, start=pd.Timestamp("2026-11-10 02:00", tz="UTC")),
                 settled=pd.Timestamp("2026-11-10 08:00", tz="UTC"), won=None)
        t, u = odi.table([m], fx, {})
        self.assertEqual((len(t), len(u)), (0, 1))

    def test_a_market_that_paid_the_other_side_is_flagged(self):
        m = dict(market("kalshi", {"a": leg([(30, 0.5)]), "b": leg([(30, 0.5)])}), won="New Zealand")
        t, _ = odi.table([m], FX, {})
        bad = odi.settlement_check(t, FX)          # cricsheet has India winning match 9
        self.assertEqual(list(bad["match_id"]), ["9"])
        ok = dict(m, won="India")
        self.assertEqual(len(odi.settlement_check(odi.table([ok], FX, {})[0], FX)), 0)

    def test_unknown_fixture_is_listed_not_guessed(self):
        m = market("polymarket", {"a": leg([(30, 0.5)]), "b": leg([(30, 0.5)])}, a="England", b="Australia")
        t, u = odi.table([m], FX, {})
        self.assertEqual((len(t), len(u)), (0, 1))


if __name__ == "__main__":
    unittest.main()
