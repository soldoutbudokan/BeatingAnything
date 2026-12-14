"""Offline tests for the edge watcher: devig methods, worst-case fair, Kambi parsing and boost hand-off."""
import os
import unittest
from datetime import datetime, timezone

os.environ.setdefault("PB_REGION", "au")
os.environ.setdefault("FD_REGION", "nj")

from tools import edge_watch as W  # noqa: E402
from tools import collect_pointsbet_live_alternates as C  # noqa: E402


def dec(a):
    return C.american_to_decimal(a)


class Devig(unittest.TestCase):
    def test_each_method_sums_to_one(self):
        prices = [dec(-120), dec(-110)]
        for m in W.METHODS:
            self.assertAlmostEqual(sum(W.devig(prices, m)), 1.0, places=6, msg=m)
        three = [2.6, 2.9, 3.4]
        for m in W.METHODS:
            self.assertAlmostEqual(sum(W.devig(three, m)), 1.0, places=6, msg=m)

    def test_race_to_10_matches_december_14_pricing(self):
        # BetMGM 76ers -120 / Magic -110: worst-case fair 0.510 / 0.489 (notes, Dec 14)
        prices = [dec(-120), dec(-110)]
        phi, _ = W.worst_case_fair(prices, 0)
        orl, _ = W.worst_case_fair(prices[::-1], 0)
        self.assertAlmostEqual(phi, 0.510, places=3)
        self.assertAlmostEqual(orl, 0.489, places=3)
        self.assertAlmostEqual(W.ev(dec(110), orl), 0.027, places=2)  # boosted Magic +110, about +2.6%

    def test_favourite_long_shot_order(self):
        # On a lopsided market the methods disagree on the long shot: power and Shin take more vig off it than multiplicative
        by = {m: W.devig([1.25, 4.5], m)[1] for m in W.METHODS}
        self.assertLess(by["power"], by["multiplicative"])
        self.assertLess(by["shin"], by["multiplicative"])
        self.assertEqual(W.worst_case_fair([1.25, 4.5], 1)[0], min(by.values()))

    def test_one_sided(self):
        self.assertAlmostEqual(W.one_sided_fair(2.0, 0.05), 1 / 2.1)


T0 = datetime(2026, 12, 14, 20, 0, tzinfo=timezone.utc)
EV_ = dict(id="1001", league="nhl", home="Ottawa Senators", away="Buffalo Sabres", start=T0)


def outcome(typ, odds, line=None, participant=None):
    x = dict(type=typ, odds=odds, status="OPEN", label=typ)
    if line is not None:
        x["line"] = line
    if participant:
        x["participant"] = participant
    return x


class Kambi(unittest.TestCase):
    def test_parse_main_markets_props_and_boosts(self):
        offers = [
            dict(criterion=dict(label="Moneyline - Including Overtime"), outcomes=[outcome("OT_ONE", 1650), outcome("OT_TWO", 2300)]),
            dict(criterion=dict(label="Puck Line - Including Overtime"), outcomes=[outcome("OT_ONE", 2500, -1500), outcome("OT_TWO", 1550, 1500)]),
            dict(criterion=dict(label="Total Goals - Including Overtime"), outcomes=[outcome("OT_OVER", 1900, 6500), outcome("OT_UNDER", 1900, 6500)]),
            dict(criterion=dict(label="Goals scored by the player - Including Overtime"),
                 outcomes=[outcome("OT_OVER", 2600, 500, "Tim Stutzle"), outcome("OT_UNDER", 1450, 500, "Tim Stutzle")]),
            dict(criterion=dict(label="Total Goals - 1st Period"), outcomes=[outcome("OT_OVER", 1900, 1500), outcome("OT_UNDER", 1900, 1500)]),
            dict(criterion=dict(label="Sens Boost"), tags=["PRICE_BOOST"], outcomes=[outcome("OT_YES", 4120)]),
        ]
        rows, boosts = W.kambi_rows(EV_, offers)
        kinds = sorted({(r["kind"], r["sel"]) for r in rows})
        self.assertIn(("moneyline", "home"), kinds)
        self.assertIn(("spread", "away"), kinds)
        self.assertIn(("total", "over"), kinds)
        prop = [r for r in rows if r["kind"] == "prop"]
        self.assertEqual({(r["player_key"], r["stat"], r["line"], r["sel"]) for r in prop},
                         {("tim stutzle", "goals", 0.5, "over"), ("tim stutzle", "goals", 0.5, "under")})
        self.assertFalse(any(r["line"] == 1.5 and r["kind"] == "total" for r in rows), "period markets are skipped")
        self.assertEqual(len(boosts), 1)
        self.assertAlmostEqual(boosts[0]["outcomes"][0]["odds"], 4.12)

    def test_fair_against_reference_board(self):
        rows, _ = W.kambi_rows(EV_, [dict(criterion=dict(label="Moneyline"), outcomes=[outcome("OT_ONE", 1700), outcome("OT_TWO", 2250)])])
        ref = [dict(r, book="fanduel", price=p) for r, p in zip(rows, (dec(-154), dec(128)))]
        f = W.fair_for(rows[0], {"fanduel": C.index_rows(ref)})
        self.assertIsNotNone(f)
        self.assertLess(f["fair"], 1 / dec(-154))
        self.assertAlmostEqual(f["fair"], f["by_book"]["fanduel"]["fair"])


class Boosts(unittest.TestCase):
    def test_same_game_legs_go_to_the_agent(self):
        legs = [dict(league="nhl", home="Ottawa Senators", away="Buffalo Sabres", kind="moneyline", sel="home"),
                dict(league="nhl", home="Ottawa Senators", away="Buffalo Sabres", kind="prop", sel="over", line=0.5, player="Tim Stutzle", stat="goals")]
        rows = [dict(book="fanduel", league="nhl", game="g1", home="Ottawa Senators", away="Buffalo Sabres", period=0, side=None, player=None, player_key=None,
                     stat=None, kind="moneyline", sel=s, line=0.0, price=p) for s, p in (("home", dec(-154)), ("away", dec(128)))]
        rows += [dict(book="fanduel", league="nhl", game="g1", home="Ottawa Senators", away="Buffalo Sabres", period=0, side=None, player="Tim Stutzle",
                      player_key="tim stutzle", stat="goals", kind="prop", sel=s, line=0.5, price=p) for s, p in (("over", dec(160)), ("under", dec(-220)))]
        refs = {"fanduel": C.index_rows(rows)}
        out = W.price_boost(dict(book="proline", boosted=4.12, legs=legs), refs, lambda leg: "g1")
        self.assertEqual(out["status"], "needs_agent")

    def test_single_leg_boost_is_priced(self):
        rows = [dict(book="fanduel", league="nba", game="g2", home="Orlando Magic", away="Philadelphia 76ers", period=0, side=None, player=None, player_key=None,
                     stat=None, kind="moneyline", sel=s, line=0.0, price=p) for s, p in (("home", dec(-110)), ("away", dec(-120)))]
        out = W.price_boost(dict(book="betmgm_on", boosted=dec(110), legs=[dict(league="nba", home="Orlando Magic", away="Philadelphia 76ers", kind="moneyline", sel="home")]),
                            {"fanduel": C.index_rows(rows)}, lambda leg: "g2")
        self.assertEqual(out["status"], "priced")
        self.assertAlmostEqual(out["fair"], 0.489, places=3)
        self.assertGreater(out["ev"], 0.02)


class Alerts(unittest.TestCase):
    def test_default_threshold_is_five_percent(self):
        self.assertEqual(W.MIN_EV, 0.05)

    def test_alert_names_everything_needed_to_act(self):
        hit = dict(book="proline", game="Buffalo Sabres @ Ottawa Senators", start="2026-12-15T00:10:00+00:00", leg="Ottawa Senators",
                   price=dec(-130), fair=0.6, ev=round(dec(-130) * 0.6 - 1, 4), method="multiplicative (fanduel)")
        title, body = W.alert_text(hit)
        self.assertIn("PROLINE+", title)
        self.assertIn("Ottawa Senators", title)
        self.assertIn("+6.2%", title)
        self.assertIn("Buffalo Sabres @ Ottawa Senators", body)
        self.assertIn("Mon Dec 14, 7:10 PM ET", body)
        self.assertIn("Offered -130", body)
        self.assertIn("fair -150", body)
        self.assertIn("multiplicative (fanduel)", body)

    def test_fair_for_reports_method_and_book(self):
        rows, _ = W.kambi_rows(EV_, [dict(criterion=dict(label="Moneyline"), outcomes=[outcome("OT_ONE", 1700), outcome("OT_TWO", 2250)])])
        fd = [dict(r, book="fanduel", price=p) for r, p in zip(rows, (dec(-154), dec(128)))]
        pin = [dict(r, book="pinnacle", price=p) for r, p in zip(rows, (dec(-150), dec(136)))]
        f = W.fair_for(rows[0], {"fanduel": C.index_rows(fd), "pinnacle": C.index_rows(pin)})
        self.assertEqual(f["ref_book"], "fanduel")
        self.assertEqual(f["method"], "multiplicative")
        self.assertEqual(f["fair"], f["by_book"]["fanduel"]["methods"]["multiplicative"])


if __name__ == "__main__":
    unittest.main()
