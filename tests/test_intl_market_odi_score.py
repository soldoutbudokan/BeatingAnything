"""ODI scoring: the market consensus, the blend and the paired table (synthetic rows)."""
import unittest

import numpy as np
import pandas as pd

try:
    from models.intl.market import odi_score as osc
except ImportError:
    osc = None


@unittest.skipIf(osc is None, "model dependencies not installed")
class OdiScore(unittest.TestCase):
    def test_consensus_is_the_median_over_sources(self):
        p = pd.DataFrame({"match_id": ["1"] * 4 + ["2"], "state": ["pre_news"] * 3 + ["h24", "pre_news"],
                          "source": ["kalshi", "polymarket", "pinnacle", "kalshi", "kalshi"],
                          "p_team1_half": [0.60, 0.64, 0.70, 0.55, 0.30]})
        c = osc.consensus(p).set_index("match_id")
        self.assertAlmostEqual(c.loc["1", "m_pre_news"], 0.64)
        self.assertEqual(c.loc["1", "n_pre_news"], 3)
        self.assertAlmostEqual(c.loc["1", "m_h24"], 0.55)
        self.assertTrue(np.isnan(c.loc["2", "m_h24"]))

    def test_blend_is_even_in_log_odds(self):
        self.assertAlmostEqual(float(osc.blend(0.8, 0.2)), 0.5)
        self.assertAlmostEqual(float(osc.blend(0.6, 0.6)), 0.6)

    def test_only_decided_priced_matches_are_scored(self):
        n = 12
        d = pd.DataFrame({"match_id": [str(i) for i in range(n + 2)], "team1": "India", "team2": "Sri Lanka",
                          "winner": ["India"] * 8 + ["Sri Lanka"] * 4 + [None, "India"],
                          "result": ["win"] * n + ["tie", "win"], "elo_team1": 0.6,
                          "m_pre_news": [0.7] * n + [0.7, np.nan]})
        s = osc.score(d, n_boot=200)
        self.assertEqual(list(s["state"]), ["pre_news"])
        r = s.iloc[0]
        self.assertEqual(r.matches, n)                                   # the tie and the unpriced match are out
        self.assertAlmostEqual(r.elo, -(8 * np.log(0.6) + 4 * np.log(0.4)) / n)
        self.assertAlmostEqual(r.market, -(8 * np.log(0.7) + 4 * np.log(0.3)) / n)
        self.assertAlmostEqual(r.elo_minus_market, r.elo - r.market)
        self.assertTrue(r.lo <= r.elo_minus_market <= r.hi)
        self.assertAlmostEqual(r.favourite_priced, 0.7)
        self.assertAlmostEqual(r.favourite_won, 8 / 12)

    def test_tuning_picks_the_best_grid_point_before_the_cut(self):
        # one side always wins at home: the largest home bonus on the grid fits best
        dates = pd.date_range("2010-01-01", periods=60, freq="30D")
        m = pd.DataFrame({"match_id": [str(i) for i in range(60)], "date": dates, "last_date": dates,
                          "team1": "India", "team2": "Sri Lanka", "country": ["India", "Sri Lanka"] * 30,
                          "winner": ["India", "Sri Lanka"] * 30, "result": "win"})
        m["home"] = m["country"]
        m["A"], m["B"] = m["country"], np.where(m["country"] == "India", "Sri Lanka", "India")
        m["sA"] = 1.0
        t = osc.tune(m, grid=dict(K=(8,), H=(20, 100), decay=(0.0,)), start="2010-01-01", end="2014-01-01")
        self.assertEqual(t["H"], 100)
        self.assertLess(t["n"], 60)


if __name__ == "__main__":
    unittest.main()
