"""The IPL 2025 forecasts beside Polymarket's prices (synthetic tables)."""
import unittest

import numpy as np
import pandas as pd

try:
    from models.ipl.market import poly_2025 as q
except ImportError:
    q = None


def tables():
    fc = pd.DataFrame(dict(match_id=["1", "2", "3", "4"], date="2025-04-01", fold=[2025, 2025, 2025, 2024], team1="A", team2="B",
                           y=[1.0, 0.0, 0.5, 1.0], guessed=0.5, known_toss=[0.6, 0.4, 0.5, 0.9]))
    old = pd.DataFrame(dict(match_id=["1", "2"], state="post_toss", team1=["A", "B"], old_p_team1=[0.7, 0.7]))
    px = pd.DataFrame(dict(match_id=["1", "2", "3", "4"], fmt="ipl", state="post_toss", after_toss=True, team1=["A", "B", "A", "A"],
                           team2=["B", "A", "B", "B"], p_team1=[0.55, 0.65, 0.5, 0.5], market_won=["A", "B", None, "A"], usd=100.0))
    return fc, old, px


@unittest.skipIf(q is None, "model dependencies not installed")
class Poly2025(unittest.TestCase):
    def test_sides_are_turned_to_the_forecasts(self):
        d = q.frame(*tables(), "post_toss")
        self.assertEqual(list(d.match_id), ["1", "2"])                    # a no result and another season are left out
        np.testing.assert_allclose(d.price, [0.55, 0.35])
        np.testing.assert_allclose(d.old, [0.7, 0.3])
        np.testing.assert_allclose(d.model, [0.6, 0.4])

    def test_a_price_from_before_the_toss_is_not_a_closing_price(self):
        fc, old, px = tables()
        px["after_toss"] = [True, False, True, True]
        self.assertEqual(list(q.frame(fc, old, px, "post_toss").match_id), ["1"])

    def test_a_wrong_key_stops_the_run(self):
        fc, old, px = tables()
        with self.assertRaises(RuntimeError):
            q.frame(fc, old, px.assign(team2="C"), "post_toss")
        with self.assertRaises(RuntimeError):
            q.frame(fc, old, px.assign(market_won="B"), "post_toss")


if __name__ == "__main__":
    unittest.main()
