"""The line-up a side is expected to pick before anything is announced (models/intl/team.py) and its backtest."""
import json
import unittest

import numpy as np
import pandas as pd

from models.intl.backtest import lineups
from models.intl.team import FRESH_DAYS, USUAL_HALF_LIFE, balanced, elsewhere, expected_lineup, sheets_spun, spin_wanted, spinners, usual_xi

A = [f"a{i}" for i in range(11)]


class UsualXi(unittest.TestCase):
    def test_recent_selections_count_more(self):
        self.assertEqual(USUAL_HALF_LIFE, 2.0)
        new = A[:10] + ["n"]
        # n in the last match (1), a10 in the three before it (0.71 + 0.5 + 0.35): a10 is the more usual pick
        self.assertEqual(set(usual_xi([A, A, A, new])), set(A))
        # two matches running for n (1.71) against two before them for a10 (0.85)
        self.assertEqual(set(usual_xi([A, A, new, new])), set(new))

    def test_enough_bowlers(self):
        bat = [f"b{i}" for i in range(8)]
        sheet = lambda *bowl: bat + list(bowl)
        s = [sheet("w1", "w2", "w3"), sheet("w4", "w5", "w3"), sheet("w1", "w2", "w3")]
        bowlers = {"w1", "w2", "w3", "w4", "w5"}
        self.assertEqual(set(usual_xi(s)), set(sheet("w1", "w2", "w3")))
        xi = usual_xi(s, bowlers, 5)
        self.assertEqual((len(xi), len(set(xi)), set(xi) >= bowlers), (11, 11, True))
        self.assertEqual(len(usual_xi(s, {"w1", "w2", "w3"}, 5)), 11)      # nobody left to call on

    def test_one_match_is_enough(self):
        self.assertEqual(usual_xi([A]), A)


class Balance(unittest.TestCase):
    W = {**{f"b{i}": 3.0 for i in range(6)}, "p1": 3.0, "p2": 2.5, "p3": 2.0, "p4": 1.5, "s1": 2.2, "s2": 0.5, "s3": 0.1, "p5": 0.4}
    XI, BOWL = [f"b{i}" for i in range(6)] + ["p1", "p2", "s1", "p3", "p4"], {"p1", "p2", "p3", "p4", "p5", "s1", "s2", "s3"}
    spins = staticmethod(lambda p: p.startswith("s"))

    def test_the_least_picked_of_one_kind_makes_way_for_the_most_picked_of_the_other(self):
        got = lambda wanted, key="test": set(balanced(self.XI, self.W, self.BOWL, self.spins, wanted, key))
        self.assertEqual(got(2.0), set(self.XI) - {"p4"} | {"s2"})
        self.assertEqual(got(2.8), set(self.XI) - {"p4", "p3"} | {"s2", "s3"})
        self.assertEqual(got(0.4), set(self.XI) - {"s1"} | {"p5"})
        for near in (None, 0.51, 1.0, 1.49):
            self.assertEqual(got(near), set(self.XI))
        self.assertEqual(got(1.9, "odi"), set(self.XI))
        self.assertEqual(len(got(9.0)), 11)                                 # nobody left to call on
        self.assertEqual(len(self.XI), len(set(self.XI)))                   # and the eleven it was given stays as it was

    def test_the_last_eleven_changes_only_for_another_part_of_the_world(self):
        got = elsewhere(self.XI, "sena", self.W, self.BOWL, self.spins, {"sena": 3.0, "asia": 2.0, "other": 1.0}, "test")
        self.assertEqual({r: set(x) for r, x in got.items()}, {"asia": set(self.XI) - {"p4"} | {"s2"}})      # nothing for home, nor where it has the balance already

    def test_what_a_side_needs_comes_from_its_own_matches_there_before_the_day(self):
        m = pd.DataFrame(dict(match_id=list("1234"), date=pd.to_datetime(["2020-01-01", "2021-01-01", "2021-06-01", "2022-01-01"]), country=["India", "India", "England", "India"],
                              team1=["India"] * 4, team2=["England"] * 4))
        n = {("1", "India"): 2, ("2", "India"): 4, ("3", "India"): 1, ("4", "India"): 9, ("1", "England"): 1, ("2", "England"): 2, ("3", "England"): 0}
        t = sheets_spun(m, n)
        w = 0.5 ** 0.5
        self.assertAlmostEqual(spin_wanted(t, "India", "asia", pd.Timestamp("2022-01-01")), (4 + 2 * w + 3) / (2 + w))     # its own two, the later first, and the mean of all at home
        self.assertAlmostEqual(spin_wanted(t, "Australia", "asia", pd.Timestamp("2022-01-01")), 1.5)                       # never there: the other visitors
        self.assertIsNone(spin_wanted(t, "India", "other", pd.Timestamp("2022-01-01")))

    def test_who_counts_as_a_spinner_of_a_match(self):
        f = pd.DataFrame(dict(match_id=["1"] * 20, bowl_team=["X"] * 20, bowler=["s1"] * 2 + ["s2"] + ["p1"] * 17, legal=True))
        self.assertEqual(spinners(f, self.spins, "test"), {("1", "X"): 1})
        self.assertEqual(spinners(f, self.spins, "odi"), {("1", "X"): 1})


class Expected(unittest.TestCase):
    def test_the_eleven_for_the_part_of_the_world(self):
        t = dict(last_match="2026-01-01", default="last", usual="usual", usual_in={"asia": "spin"})
        self.assertEqual([expected_lineup(t, "2026-10-01", "test", r) for r in ("asia", "sena", None)], ["spin", "usual", "usual"])
        self.assertEqual(expected_lineup(t, "2026-01-20", "test", "asia"), "last")
        t["default_in"] = {"asia": "last, more spin"}                                   # it has just played, and flies to Asia
        self.assertEqual([expected_lineup(t, "2026-01-20", "test", r) for r in ("asia", "sena", None)], ["last, more spin", "last", "last"])
        self.assertEqual(expected_lineup(t, "2026-10-01", "test", "asia"), "spin")

    def test_last_xi_only_when_fresh(self):
        t = dict(last_match="2026-10-01", default="last", usual="usual")
        for key, days in FRESH_DAYS.items():
            d = pd.Timestamp("2026-10-01")
            self.assertEqual(expected_lineup(t, str((d + pd.Timedelta(days=days)).date()), key), "last")
            self.assertEqual(expected_lineup(t, str((d + pd.Timedelta(days=days + 1)).date()), key), "usual")
        self.assertEqual(expected_lineup(dict(last_match="2020-01-01", default="last"), "2026-01-01", "odi"), "last")   # an older export


class Backtest(unittest.TestCase):
    def past(self):
        d = pd.to_datetime(["2020-01-01", "2021-01-01", "2021-06-01", "2021-06-03"])
        xi = [["r"] + A[1:], ["r"] + A[1:], A, A]
        return pd.DataFrame(dict(match_id=list("1234"), date=d, region=["asia", "asia", "sena", "sena"], xi=xi))

    def test_the_old_rule_reaches_back_to_the_region(self):
        p, d = self.past(), pd.Timestamp("2021-08-01")
        self.assertEqual(lineups.pick("region", p, "asia", d, d, "odi"), list(p["xi"][1]))
        self.assertEqual(lineups.pick("region", p, "other", d, d, "odi"), A)
        late = pd.Timestamp("2023-02-01")                                   # the regional XI is over two years old
        self.assertEqual(lineups.pick("region", p, "asia", late, late, "odi"), A)

    def test_the_new_rule(self):
        p = self.past()
        self.assertEqual(lineups.pick("expected", p, "asia", pd.Timestamp("2021-06-10"), None, "odi"), A)
        self.assertEqual(set(lineups.pick("expected", p, "asia", pd.Timestamp("2021-08-01"), None, "odi")), set(A))

    def test_sheets_and_names(self):
        ps = lambda xi: json.dumps({"India": xi, "England": [f"e{i}" for i in range(11)]})
        m = pd.DataFrame(dict(match_id=["1", "2"], date=pd.to_datetime(["2020-01-01", "2020-01-05"]), country="India", team1="India", team2="England",
                              players=[ps(A), ps(A[:9])]))
        self.assertEqual(lineups.sheets(m, "India")["match_id"].tolist(), ["1"])      # a short sheet is left out
        self.assertEqual(lineups.sheets(m, "India")["region"].tolist(), ["asia"])

    def test_compare_scores_decided_matches_only(self):
        d = pd.DataFrame(dict(y=[1.0, 0.0, 0.5], p_region=[0.5, 0.5, 0.9], p_expected=[0.8, 0.5, 0.1], names_region=6.0, names_expected=7.0))
        r = lineups.compare(d)
        self.assertEqual(r["n"], 2)
        self.assertAlmostEqual(r["diff"], (np.log(0.5) - np.log(0.8)) / 2, places=6)


if __name__ == "__main__":
    unittest.main()
