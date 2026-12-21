"""The cricket test bed: census by competition and the paired scores (synthetic files in a temporary directory)."""
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl.market import testbed as tb


def _write(root):
    (root / "ipl").mkdir()
    (root / "odi").mkdir()
    (root / "test").mkdir()
    ipl = pd.DataFrame({"source": ["kalshi", "kalshi", "betfair", "betfair", "betfair"],
                        "market_id": ["k1", "k1", "b1", "b1", "b0"],
                        "team": ["CSK", "MI", "CSK", "MI", "RR"], "opponent": ["MI", "CSK", "MI", "CSK", "DC"],
                        "start": ["2026-04-01 14:00:00+00:00"] * 4 + ["2025-04-01 14:00:00+00:00"], "price": 0.5})
    ipl.to_csv(root / "ipl" / "prices.csv.gz", index=False)
    pd.DataFrame({"match_id": ["1", "2", "0"], "source": ["kalshi", "polymarket", "kalshi"],
                  "start": ["2026-02-01 08:00:00+00:00", "2026-02-03 08:00:00+00:00", "2025-12-01 08:00:00+00:00"]}
                 ).to_csv(root / "odi" / "prices.csv.gz", index=False)
    pd.DataFrame({"match_id": ["9", "9"], "source": ["polymarket", "pinnacle"],
                  "start": ["2026-03-01 10:00:00+00:00"] * 2}).to_csv(root / "test" / "prices.csv.gz", index=False)
    n = 10
    pd.DataFrame({"match_id": [str(i) for i in range(n + 2)], "date": ["2025-12-01"] + ["2026-02-01"] * (n + 1),
                  "team1": "India", "team2": "Sri Lanka",
                  "winner": ["India"] + ["India"] * 6 + ["Sri Lanka"] * 4 + [None],
                  "result": ["win"] * (n + 1) + ["no result"], "elo_team1": 0.6, "m_pre_news": 0.7}
                 ).to_csv(root / "odi" / "elo_vs_market.csv", index=False)
    pd.DataFrame({"fmt": ["test", "test", "odi"], "match_id": ["9", "8", "3"], "date": ["2026-03-01"] * 3,
                  "A": "India", "B": "England", "p_A": [0.4, 0.4, 0.6], "p_B": [0.4, 0.4, 0.38], "p_tie": [0.0, 0.0, 0.04],
                  "winner": ["India", None, "England"], "result": ["win", "draw", "win"],
                  "m_close": [0.55, 0.5, np.nan], "m_pre_news": [np.nan, np.nan, 0.65]}).to_csv(root / "ledger.csv", index=False)


class TestBed(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        _write(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_census_counts_matches_not_rows_and_starts_at_since(self):
        c = tb.census(root=self.root).set_index("competition")
        self.assertEqual(c.loc["Indian Premier League"].tolist(), [1, 1, 1])   # two sources, two rows each: one match
        self.assertEqual(c.loc["ODIs"].tolist(), [2, 2, 0])                    # the 2025 ODI is out
        self.assertEqual(c.loc["Tests"].tolist(), [1, 1, 1])
        self.assertEqual(c.loc["Big Bash League"].tolist(), [0, 0, 0])
        self.assertEqual(list(c.index), list(tb.WANTED))

    def test_pairs_keep_decided_matches_on_the_markets_terms(self):
        d = tb.pairs(root=self.root)
        elo = d[d.forecaster == "Elo (results only)"]
        self.assertEqual(len(elo), 10)                                       # the 2025 match and the no result are out
        led = d[d.forecaster == "published projection"].set_index("competition")
        self.assertAlmostEqual(led.loc["Tests", "p"], 0.5)                   # P(A | decided); the drawn Test is out
        self.assertAlmostEqual(led.loc["ODIs", "p"], 0.62)                   # P(A) + half the tie
        self.assertEqual(led.loc["ODIs", "y"], 0.0)

    def test_score_is_forecast_minus_market(self):
        s = tb.score(tb.pairs(root=self.root), n_boot=200).set_index(["competition", "forecaster"])
        r = s.loc[("ODIs", "Elo (results only)")]
        lf = -(6 * np.log(0.6) + 4 * np.log(0.4)) / 10
        lm = -(6 * np.log(0.7) + 4 * np.log(0.3)) / 10
        self.assertAlmostEqual(r.ll_gap, lf - lm)
        self.assertAlmostEqual(r.brier_gap, (6 * 0.16 + 4 * 0.36 - 6 * 0.09 - 4 * 0.49) / 10)
        self.assertTrue(np.isnan(s.loc[("Tests", "published projection")].ll_lo))   # one match: no interval


if __name__ == "__main__":
    unittest.main()
