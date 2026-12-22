"""The line-up a side is expected to pick before anything is announced (models/intl/team.py) and its backtest."""
import json
import unittest

import numpy as np
import pandas as pd

from models.intl.backtest import lineups
from models.intl.team import FRESH_DAYS, USUAL_HALF_LIFE, expected_lineup, usual_xi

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


class Expected(unittest.TestCase):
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
        self.assertEqual(lineups.pick("region", p, "asia", d, d, "odi")[1], ["2"])
        self.assertEqual(lineups.pick("region", p, "other", d, d, "odi")[1], ["4"])
        late = pd.Timestamp("2023-02-01")                                   # the regional XI is over two years old
        self.assertEqual(lineups.pick("region", p, "asia", late, late, "odi")[1], ["4"])

    def test_the_new_rule(self):
        p = self.past()
        self.assertEqual(lineups.pick("expected", p, "asia", pd.Timestamp("2021-06-10"), None, "odi")[1], ["4"])
        self.assertEqual(set(lineups.pick("expected", p, "asia", pd.Timestamp("2021-08-01"), None, "odi")[0]), set(A))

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
