"""Finished matches that the data lacks: their results and team sheets count in the published schedule (models/intl/recent.py)."""
# %% imports
import copy
import json
import tempfile
import unittest
from datetime import date, timedelta

from models.intl import recent
from models.intl.config import FORMATS
from models.intl.schedule import build, data_to, with_match
from models.intl.team import USUAL_MATCHES, most_picked, picked, usual_xi


def fx(**kw):
    return {**{"id": "1", "fmt": "test", "date": "2026-12-17", "status": "post", "status_text": "England won by 218 runs", "teams": ["South Africa", "England"],
               "winner": "England", "end_utc": "2026-12-22T23:59Z"}, **kw}


# %% results and which matches are new
class Results(unittest.TestCase):
    def test_points(self):
        self.assertEqual(recent.points(fx()), 0.0)
        self.assertEqual(recent.points(fx(winner="South Africa", status_text="South Africa won by an innings and 3 runs")), 1.0)
        self.assertEqual(recent.points(fx(winner=None, status_text="Match drawn")), 0.5)
        self.assertEqual(recent.points(fx(winner="England", status_text="Match tied (England won the Super Over)")), 0.5)
        for text in ("No result", "Match abandoned without a ball bowled", "", None):
            self.assertIsNone(recent.points(fx(winner=None, status_text=text)))
        self.assertIsNone(recent.points(fx(winner=None)))                        # won, but the feed does not say by whom

    def test_the_matches_the_data_lacks(self):
        held = [fx(id="1", date="2026-12-09"), fx(id="2", date="2026-12-09", end_utc="2026-12-13T23:59Z")]
        late, old = fx(id="3", date="2026-12-01", end_utc="2026-12-05T23:59Z"), fx(id="4", date="2026-11-01")
        new = fx(id="5"), fx(id="6", date="2026-12-17", end_utc="2026-12-21T23:59Z")
        others = [fx(id="7", status="in"), fx(id="8", status="pre"), fx(id="9", fmt="odi")]
        got = recent.unseen([*new, *others, late, old, *held], "test", ["1", "2"], "2026-12-09")
        self.assertEqual([f["id"] for f in got], ["3", "6", "5"])                 # a late file counts, one that never came does not; oldest first
        got = recent.unseen([*new, *others, late, old, *held], "test", None, "2026-12-09")
        self.assertEqual([f["id"] for f in got], ["6", "5"])                      # an export that does not say what it holds


# %% team sheets
class Sheets(unittest.TestCase):
    def test_one_more_sheet_counts_as_if_it_had_been_there(self):
        men = [f"p{k}" for k in range(15)]
        sheets = [men[k % 4:k % 4 + 11] for k in range(USUAL_MATCHES + 3)]
        got, want = recent.recount(picked(sheets[:-1]), sheets[-1]), picked(sheets)
        self.assertEqual(most_picked(got), usual_xi(sheets))
        for p, w in want.items():
            self.assertAlmostEqual(got[p], w, delta=0.5 ** (USUAL_MATCHES / recent.USUAL_HALF_LIFE) + 1e-9)     # but for the sheet that drops out


@unittest.skipUnless((FORMATS["test"].export / "players.json").exists(), "published Test exports not present")
class Builder(unittest.TestCase):
    """England's eleven of a Test that ended after the data: one man out, a stranger in."""

    @classmethod
    def setUpClass(cls):
        ex = FORMATS["test"].export
        cls.tj = json.loads((ex / "teams.json").read_text())
        ids = json.loads((ex / "ids.json").read_text())
        back = {v: k for k, v in ids["cricinfo"].items()}
        cls.team = next(t for t in cls.tj["teams"] if t["name"] == "England")
        cls.order = [p for p in cls.team["default"]["order"] if p in back]
        cls.out, cls.men = cls.order[4], [{"cricinfo": back[p], "name": ids["names"].get(p, p), "pos": "BT"} for p in cls.order]
        cls.men[4] = {"cricinfo": "999999999", "name": "A Stranger", "pos": "BT"}
        d = date.fromisoformat(data_to(cls.tj))
        cls.done = fx(id="77", date=(d + timedelta(days=8)).isoformat(), start_utc=(d + timedelta(days=8)).isoformat() + "T08:00Z", league="1", desc="1st Test", series="A tour",
                      venue_name="The Wanderers Stadium, Johannesburg", city="Johannesburg", country_raw="South Africa", seen_utc="")
        cls.next = dict(cls.done, id="78", date=(d + timedelta(days=17)).isoformat(), start_utc=(d + timedelta(days=17)).isoformat() + "T08:00Z", status="pre", status_text="",
                        desc="2nd Test", winner=None)

    def test_the_eleven_of_a_finished_match_is_the_side_expected_next(self):
        if len(self.order) < 11:
            self.skipTest("a man of the published eleven has no ESPN id")
        with tempfile.TemporaryDirectory() as td:
            got = build("test", [self.done, self.next], sim=False, out_dir=td, fetch=lambda f: {"xi": {"England": self.men}} if f["id"] == "77" else {})
            self.assertEqual(json.loads((FORMATS["test"].export / "teams.json").read_text()), self.tj)       # the published file stays
        self.assertEqual([(g["id"], g["A"], g["B"], g["home"], g["sA"]) for g in got["since"]], [("77", "South Africa", "England", "A", 0.0)])
        self.assertEqual(list(got["sides"]), ["England"])                          # no team sheet for South Africa: theirs stays as it was
        r = next(f for f in got["fixtures"] if f["id"] == "78")
        lu = r["lineups"]["B"]
        self.assertEqual(lu["method"], "last XI")
        self.assertIn(self.done["date"], lu["source"])
        self.assertIn("espn:999999999", lu["order"])
        self.assertNotIn(self.out, lu["order"])
        self.assertEqual((len(lu["order"]), lu["names"]["espn:999999999"]), (11, "A Stranger"))
        self.assertIn("espn:999999999", lu["roles"])
        self.assertNotIn("77", [f["id"] for f in got["fixtures"]])
        # the squad for the next one leaves the stranger out again: he makes way under his name
        squad = [m for m in self.men if m["cricinfo"] != "999999999"] + [{"cricinfo": str(k), "name": f"New {k}", "pos": "BT"} for k in range(9990001, 9990005)]
        with tempfile.TemporaryDirectory() as td:
            got = build("test", [self.done, self.next], sim=False, out_dir=td, fetch=lambda f: {"xi": {"England": self.men}} if f["id"] == "77" else {"squad": {"England": squad}})
        lu = next(f for f in got["fixtures"] if f["id"] == "78")["lineups"]["B"]
        self.assertEqual((lu["method"], [(c["out"], c["out_name"]) for c in lu["changes"]]), ("squad", [("espn:999999999", "A Stranger")]))

    def test_the_eleven_of_a_match_in_play_is_the_side_expected_next(self):
        if len(self.order) < 11:
            self.skipTest("a man of the published eleven has no ESPN id")
        live = dict(self.done, status="in", status_text="Day 2", winner=None)
        self.assertEqual([f["id"] for f in recent.in_play([self.next, live, dict(live, id="9", fmt="odi"), dict(self.done, id="8")], "test")], ["77"])
        with tempfile.TemporaryDirectory() as td:
            got = build("test", [live, self.next], sim=False, out_dir=td, fetch=lambda f: {"xi": {"England": self.men}} if f["id"] == "77" else {})
        now, nxt = (next(f for f in got["fixtures"] if f["id"] == i)["lineups"]["B"] for i in ("77", "78"))
        self.assertEqual((now["method"], nxt["method"], sorted(now["order"])), ("announced XI", "last XI", sorted(nxt["order"])))
        self.assertIn("espn:999999999", nxt["order"])
        self.assertEqual(got["since"], [])                                          # it has no result yet, so Elo does not hear of it

    def test_the_count_of_team_sheets_goes_on(self):
        team = dict(copy.deepcopy(self.team), picked={p: 1.0 for p in self.order})
        ids = json.loads((FORMATS["test"].export / "ids.json").read_text())["cricinfo"]
        fmt = FORMATS["test"]
        got = with_match(fmt, team, self.men, self.done, "South Africa", None, ids)
        self.assertEqual(got["last_match"], self.done["date"])
        self.assertGreater(got["picked"][self.order[0]], 1.0)
        self.assertLess(got["picked"][self.out], 1.0)
        self.assertEqual(got["picked"]["espn:999999999"], 1.0)
        self.assertEqual(team["picked"][self.out], 1.0)                             # the side it was given stays as it was
        self.assertEqual(set(got["usual"]["order"]), set(self.order) - {self.out} | {"espn:999999999"})


if __name__ == "__main__":
    unittest.main()
