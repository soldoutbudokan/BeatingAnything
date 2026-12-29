"""The same matches forecast with guessed and with known elevens (models/intl/backtest/two_ways.py)."""
import json
import unittest

import numpy as np
import pandas as pd

try:
    from models.intl.backtest import simulate, two_ways
except ImportError:
    two_ways = None

A, B = [f"a{i}" for i in range(12)], [f"b{i}" for i in range(11)]


def guesser(key, sheets):
    g = two_ways.Guess.__new__(two_ways.Guess)
    g.key, g.sheets = key, {"X": pd.DataFrame(sheets, columns=["match_id", "date", "region", "xi"]).assign(date=lambda d: pd.to_datetime(d["date"]))}
    g.spins, g.spun, g.regulars = (lambda p: False), None, lambda t, past, asof: (set(), 0)
    return g


@unittest.skipIf(two_ways is None, "model dependencies not installed")
class TwoWays(unittest.TestCase):
    def test_the_guess_uses_team_sheets_up_to_the_day_before(self):
        old, new = A[:11], A[1:12]
        g = guesser("odi", [("1", "2020-01-01", "asia", old), ("2", "2020-01-05", "asia", old), ("3", "2020-01-08", "asia", new)])
        on = lambda day: g.eleven("X", pd.Timestamp(day), "India")
        self.assertIsNone(on("2020-01-01"))                     # its first match
        self.assertEqual(on("2020-01-08"), old)                 # not the eleven of the day itself
        self.assertEqual(on("2020-01-09"), new)                 # the last eleven of a side that has just played
        self.assertEqual(set(on("2020-06-01")), set(old))       # the usual one after a break: 0.71 + 0.5 for the man left out, 1 for the new one

    def test_named_elevens_take_the_place_of_the_ones_that_played(self):
        m = pd.DataFrame(dict(match_id=[7], players=[json.dumps({"X": A[:11], "Y": B})]))
        self.assertIs(simulate.with_named(m, None), m)
        got = json.loads(simulate.with_named(m, {("7", "X"): A[1:12]})["players"][0])
        self.assertEqual(got, {"X": A[1:12], "Y": B})
        self.assertEqual(json.loads(m["players"][0])["X"], A[:11])

    def test_the_scores(self):
        n = 40
        y = np.tile([1.0, 0.0], n // 2)
        known = np.where(y == 1, 0.8, 0.2)
        d = pd.DataFrame(dict(y=y, right=np.arange(n) % 5 + 14, fold=np.arange(n) % 4, guessed=0.5, known=known, day=0.5, close=known))
        r = two_ways.scored(d)
        self.assertAlmostEqual(r["known_minus_guessed"]["diff"], np.log(0.5) - np.log(0.8))
        self.assertAlmostEqual(r["mean_move"], 0.3)
        self.assertAlmostEqual(r["price_close"]["minus_price"]["known"]["diff"], 0.0)
        self.assertAlmostEqual(r["price_day"]["minus_price"]["guessed"]["diff"], 0.0)
        self.assertEqual(sum(x["matches"] for x in r["by_names"].values()), n)
        few = two_ways.scored(d.assign(close=np.where(np.arange(n) < 5, known, np.nan)))
        self.assertNotIn("price_close", few)                    # nothing is said of five matches


if __name__ == "__main__":
    unittest.main()
