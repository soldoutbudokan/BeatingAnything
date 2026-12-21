"""Optional Elo blend for the published Test projections: same ratings and same blend as the backtest."""
import math
import os
import unittest
from unittest import mock

import numpy as np
import pandas as pd

from models.intl import elo_blend as eb

try:
    from models.intl.backtest import blend as bt_blend
    from models.intl.backtest import elo as bt_elo
except ImportError:   # the backtest needs the model dependencies
    bt_elo = None


def results():
    rows = [("1", "2020-01-02", "India", "England", "India", 1.0), ("2", "2020-01-20", "England", "India", "England", 0.5),
            ("3", "2020-12-26", "Australia", "India", "Australia", 0.0), ("4", "2021-01-07", "Australia", "India", None, 1.0),
            ("5", "2021-02-05", "Bangladesh", "England", "Bangladesh", 0.0)]
    m = pd.DataFrame(rows, columns=["match_id", "date", "A", "B", "home", "sA"])
    m["date"] = pd.to_datetime(m["date"])
    m["last_date"] = m["date"] + pd.Timedelta(days=4)
    m.loc[0, "last_date"] = m.loc[1, "date"] + pd.Timedelta(days=30)   # a result that became known late
    return m


@unittest.skipIf(bt_elo is None, "model dependencies not installed")
class Ratings(unittest.TestCase):
    def test_same_ratings_as_the_backtest_once_every_result_is_known(self):
        m = results()
        for decay in (0.0, 0.1):
            pad = pd.DataFrame([dict(match_id="9", date=pd.Timestamp("2030-01-01"), A="X", B="Y", home=None, sA=0.5,
                                     last_date=pd.Timestamp("2030-01-05"))])
            _, R = bt_elo.run(pd.concat([m, pad], ignore_index=True), 28.0, 120.0, decay, strict=True)
            got = eb.ratings(m, 28.0, 120.0, decay)
            for t in ("India", "England", "Australia", "Bangladesh"):
                self.assertAlmostEqual(got[t], R[t], places=9)

    def test_blend_matches_the_backtest_blend(self):
        proj = {"p_A": 0.45, "p_B": 0.35, "p_draw": 0.2}
        elo = {"H": 120.0, "ratings": {"India": 1600.0, "England": 1550.0}, "as_of": "2026-11-27"}
        eb.apply(proj, "India", "England", "A", elo, 0.5)
        e = 1 / (1 + 10 ** (-(1600 + 120 - 1550) / 400))
        t = float(bt_blend.two(np.array([0.45 / 0.8]), np.array([e]), 0.5)[0])
        self.assertAlmostEqual(proj["p_A"], 0.8 * t)
        self.assertAlmostEqual(proj["p_B"], 0.8 * (1 - t))


class Blend(unittest.TestCase):
    elo = {"H": 120.0, "ratings": {"India": 1600.0, "England": 1500.0}, "as_of": "2026-11-27"}

    def test_off_by_default(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(eb.weight(), 0.0)
        with mock.patch.dict(os.environ, {eb.ENV: "0.5"}):
            self.assertEqual(eb.weight(), 0.5)
        with mock.patch.dict(os.environ, {eb.ENV: "2"}), self.assertRaises(ValueError):
            eb.weight()

    def test_weight_zero_or_unrated_side_changes_nothing(self):
        for a, w in (("India", 0.0), ("Ireland", 0.5)):
            proj = {"p_A": 0.5, "p_B": 0.3, "p_draw": 0.2}
            eb.apply(proj, a, "England", "A", self.elo, w)
            self.assertEqual(proj, {"p_A": 0.5, "p_B": 0.3, "p_draw": 0.2})

    def test_draw_kept_and_sides_reshared(self):
        proj = {"p_A": 0.5, "p_B": 0.3, "p_draw": 0.15, "p_tie": 0.05}
        eb.apply(proj, "India", "England", None, self.elo, 0.5)
        e = 1 / (1 + 10 ** (-100 / 400))
        lo = lambda p: math.log(p / (1 - p))
        t = 1 / (1 + math.exp(-(0.5 * lo(0.625) + 0.5 * lo(e))))
        self.assertAlmostEqual(proj["p_A"], 0.8 * t)
        self.assertAlmostEqual(proj["p_A"] + proj["p_B"], 0.8)
        self.assertEqual((proj["p_draw"], proj["p_tie"]), (0.15, 0.05))
        self.assertEqual(proj["elo_blend"]["simulator"], {"p_A": 0.5, "p_B": 0.3})
        self.assertAlmostEqual(proj["elo_blend"]["elo_p_A"], round(e, 4))

    def test_home_bonus_goes_to_the_home_side(self):
        a = eb.elo_p(self.elo, "India", "England", "A")
        b = eb.elo_p(self.elo, "India", "England", "B")
        n = eb.elo_p(self.elo, "India", "England", None)
        self.assertGreater(a, n)
        self.assertLess(b, n)
        self.assertAlmostEqual(eb.elo_p(self.elo, "England", "India", "B"), 1 - a)


if __name__ == "__main__":
    unittest.main()
