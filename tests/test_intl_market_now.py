"""What the exchanges ask now, beside the model's price on the Schedule sheet (a fake network)."""
import json
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from models.intl import schedule
from models.intl.config import FORMATS
from models.intl.market import now

T0 = datetime(2026, 12, 25, 23, 30, tzinfo=timezone.utc)


def kalshi_event(title="Australia vs New Zealand", ticker="KXTESTMATCH-26DEC251830NZAUS",
                 quotes=(("Australia", .41, .42), ("New Zealand", .28, .29), ("Draw/Tie", .32, .34))):
    return {"event_ticker": ticker, "title": title, "markets": [
        {"yes_sub_title": w, "yes_bid_dollars": f"{b:.4f}", "yes_ask_dollars": f"{a:.4f}", "volume_fp": "100.50"} for w, b, a in quotes]}


def poly_test(quotes=(("New Zealand", .27, .29), ("Draw", .33, .34), ("Australia", .38, .39)), start="2026-12-25 23:30:00+00"):
    return {"id": "7", "title": "Test Match: Australia vs New Zealand", "markets": [
        {"groupItemTitle": w, "bestBid": b, "bestAsk": a, "volumeNum": 10.0, "gameStartTime": start, "outcomes": '["Yes", "No"]'} for w, b, a in quotes]}


def poly_odi(bid=.60, ask=.62):
    return {"id": "8", "title": "ODI Series New Zealand vs Sri Lanka: New Zealand vs Sri Lanka", "markets": [
        {"outcomes": json.dumps(["New Zealand", "Sri Lanka"]), "sportsMarketType": "moneyline", "bestBid": bid, "bestAsk": ask,
         "volumeNum": 5.0, "gameStartTime": "2026-12-28 01:00:00+00"}]}


def fixture(a="Australia", b="New Zealand", fmt="test", start="2026-12-25T23:30Z", i=1):
    return {"id": str(i), "fmt": fmt, "A": a, "B": b, "start_utc": start}


class Net:
    """Stands in for collect.get: one page of Polymarket events, Kalshi's by series; `down` names what fails."""

    def __init__(self, poly=(), kalshi=None, down=()):
        self.poly, self.kalshi, self.down = list(poly), kalshi or {}, down

    def __call__(self, url, params=None, tries=10):
        who = "kalshi" if "kalshi" in url else "poly"
        if who in self.down:
            raise urllib.error.HTTPError(url, 429, "too many", {}, None)
        return {"events": self.kalshi.get(params["series_ticker"], []) if who == "kalshi" else self.poly}


def ask(fmts=("test",), **net):
    with mock.patch.object(now.c, "get", Net(**net)), mock.patch("builtins.print"):
        return now.quotes(fmts)


class Prices(unittest.TestCase):
    def test_middles_scaled_to_one_and_averaged_over_the_exchanges(self):
        q = ask(poly=[poly_test()], kalshi={"KXTESTMATCH": [kalshi_event()]})["test"]
        rows = [fixture()]
        self.assertEqual(now.attach(rows, q, when=T0 - timedelta(hours=20)), 1)
        m = rows[0]["market"]
        k = {"A": .415, "draw": .33, "B": .285}
        p = {"A": .385, "draw": .335, "B": .28}
        for r in k:
            self.assertAlmostEqual(m["p_" + r], (k[r] / sum(k.values()) + p[r] / sum(p.values())) / 2, 4)
        self.assertAlmostEqual(m["p_A"] + m["p_draw"] + m["p_B"], 1, 3)
        self.assertEqual([x["name"] for x in m["from"]], ["Kalshi", "Polymarket"])
        self.assertEqual(m["from"][0], {"name": "Kalshi", "A": [.41, .42], "draw": [.32, .34], "B": [.28, .29], "volume": 302, "unit": "contracts"})

    def test_sides_follow_the_fixture_not_the_exchange(self):
        q = ask(kalshi={"KXTESTMATCH": [kalshi_event()]})["test"]
        rows = [fixture("New Zealand", "Australia")]
        now.attach(rows, q, when=T0 - timedelta(hours=20))
        self.assertEqual(rows[0]["market"]["from"][0]["A"], [.28, .29])
        self.assertLess(rows[0]["market"]["p_A"], rows[0]["market"]["p_B"])

    def test_an_odi_market_quotes_its_first_outcome(self):
        q = ask(("odi",), poly=[poly_odi()])["odi"]
        rows = [fixture("Sri Lanka", "New Zealand", "odi", "2026-12-28T01:00Z")]
        now.attach(rows, q, when=T0)
        m = rows[0]["market"]
        self.assertAlmostEqual(m["p_A"], .39, 3)
        self.assertAlmostEqual(m["p_B"], .61, 3)
        self.assertNotIn("p_draw", m)
        self.assertEqual(m["from"][0]["A"], [.38, .4])

    def test_associates_are_named_as_the_fixtures_name_them(self):
        ev = poly_odi()
        ev["title"] = "ODI: UAE vs Nepal"
        ev["markets"][0]["outcomes"] = json.dumps(["UAE", "Nepal"])
        k = kalshi_event("U.A.E. vs Nepal", "KXODIMATCH-26DEC272000UAENEP", (("U.A.E.", .55, .57), ("Nepal", .44, .46)))
        q = ask(("odi",), poly=[ev], kalshi={"KXODIMATCH": [k]})["odi"]
        rows = [fixture("United Arab Emirates", "Nepal", "odi", "2026-12-28T01:00Z")]
        now.attach(rows, q, when=T0)
        self.assertEqual([x["name"] for x in rows[0]["market"]["from"]], ["Kalshi", "Polymarket"])

    def test_other_sides_of_a_country_are_not_its_eleven(self):
        for title in ("Australia Women vs New Zealand Women", "Australia A vs New Zealand A"):
            q = ask(kalshi={"KXTESTMATCH": [kalshi_event(title)]})["test"]
            self.assertEqual(q, [])

    def test_a_wide_or_one_sided_book_is_no_price(self):
        self.assertIsNone(now.middle((.02, .99)))
        self.assertIsNone(now.middle((0, .5)))
        self.assertIsNone(now.middle((.4, 0)))
        self.assertAlmostEqual(now.middle((.40, .50)), .45)
        q = ask(poly=[poly_test(quotes=(("New Zealand", .27, .29), ("Draw", .33, .34), ("Australia", .10, .60)))])["test"]
        rows = [fixture()]
        self.assertEqual(now.attach(rows, q, when=T0 - timedelta(hours=20)), 0)

    def test_another_match_of_the_series_is_not_this_one(self):
        q = ask(poly=[poly_test()])["test"]
        rows = [fixture(start="2027-01-03T23:30Z")]
        self.assertEqual(now.attach(rows, q, when=T0 - timedelta(hours=20)), 0)


class Failing(unittest.TestCase):
    def test_one_exchange_down_leaves_the_other(self):
        q = ask(poly=[poly_test()], down=("kalshi",))["test"]
        self.assertEqual([x["source"] for x in q], ["Polymarket"])
        q = ask(kalshi={"KXTESTMATCH": [kalshi_event()]}, down=("poly",))["test"]
        self.assertEqual([x["source"] for x in q], ["Kalshi"])
        self.assertEqual(ask(down=("poly", "kalshi"))["test"], [])

    def test_the_last_price_stays_for_a_day_and_a_half(self):
        old = [dict(fixture(), market={"at": "2026-12-24T03:41:00Z", "p_A": .4, "p_draw": .3, "p_B": .3, "from": []})]
        rows = [fixture()]
        now.attach(rows, [], old, datetime(2026, 12, 24, 15, 41, tzinfo=timezone.utc))
        self.assertEqual(rows[0]["market"]["at"], "2026-12-24T03:41:00Z")
        rows = [fixture()]
        now.attach(rows, [], old, datetime(2026, 12, 25, 16, 41, tzinfo=timezone.utc))
        self.assertNotIn("market", rows[0])


class UnderWay(unittest.TestCase):
    def test_a_match_under_way_keeps_the_price_from_before_it_began(self):
        old = [dict(fixture(), market={"at": "2026-12-25T15:41:00Z", "p_A": .4, "p_draw": .3, "p_B": .3, "from": []})]
        live = ask(kalshi={"KXTESTMATCH": [kalshi_event(quotes=(("Australia", .90, .91), ("New Zealand", .03, .04), ("Draw/Tie", .05, .06)))]})["test"]
        rows = [fixture()]
        now.attach(rows, live, old, T0 + timedelta(days=3))
        self.assertEqual(rows[0]["market"]["at"], "2026-12-25T15:41:00Z")
        late = [dict(fixture(), market=dict(old[0]["market"], at="2026-12-26T03:41:00Z"))]      # read after the start: not a pre-match price
        rows = [fixture()]
        now.attach(rows, live, late, T0 + timedelta(days=3))
        self.assertNotIn("market", rows[0])


@unittest.skipUnless((FORMATS["test"].export / "players.json").exists(), "published Test exports not present")
class OnTheSchedule(unittest.TestCase):
    def test_a_build_puts_the_price_on_its_fixture_and_leaves_the_forecast_alone(self):
        t = datetime.now(timezone.utc) + timedelta(days=9)
        start = t.replace(hour=23, minute=30, second=0, microsecond=0)
        fx = {**dict.fromkeys(schedule.RAW_KEYS), "id": "5", "fmt": "test", "date": start.date().isoformat(), "start_utc": start.strftime("%Y-%m-%dT%H:%MZ"), "end_utc": None, "league": "1",
              "series": "A tour", "desc": "1st Test", "teams": ["Australia", "New Zealand"], "venue_name": "Melbourne Cricket Ground", "city": "Melbourne", "country_raw": "Australia",
              "status": "pre", "status_text": "", "winner": None}
        q = [{"source": "Kalshi", "a": "New Zealand", "b": "Australia", "start": start, "volume": 9, "unit": "contracts", "legs": {"a": (.28, .29), "b": (.41, .42), "d": (.32, .34)}}]
        with tempfile.TemporaryDirectory() as td, mock.patch("builtins.print"), mock.patch.dict("os.environ", {"INTL_TEST_WEATHER": "0"}):
            plain, priced = (schedule.build("test", [dict(fx)], sim=False, squads=False, out_dir=td, fetch=lambda f: {}, quotes=x)["fixtures"][0] for x in (None, q))
            self.assertEqual(json.loads((Path(td) / "schedule.json").read_text())["fixtures"][0]["market"], priced["market"])
        self.assertEqual((priced["A"], priced["home"]), ("Australia", "A"))
        self.assertGreater(priced["market"]["p_A"], priced["market"]["p_B"])
        self.assertEqual({k: v for k, v in priced.items() if k != "market"}, plain)


if __name__ == "__main__":
    unittest.main()
