"""The forward ledger: which published projection counts as the pre-match one, and how it is scored (synthetic sheets)."""
import unittest

import numpy as np
import pandas as pd

try:
    from models.intl.market import ledger
except ImportError:
    ledger = None


def sheet(built, *fixtures):
    return {"generated_utc": built, "fixtures": list(fixtures)}


def fixture(i, start, p_a, status="pre", xi=None, toss=None, proj=True):
    f = {"id": i, "date": start[:10], "start_utc": start, "status": status, "A": "India", "B": "Sri Lanka",
         "lineups": {"A": {"source": xi or "last XI"}, "B": {"source": xi or "last XI"}}}
    if toss:
        f["toss"] = toss
    if proj:
        f["proj"] = {"p_A": p_a, "p_B": 0.98 - p_a, "p_draw": 0, "p_tie": 0.02}
    return f


@unittest.skipIf(ledger is None, "model dependencies not installed")
class Ledger(unittest.TestCase):
    def test_the_last_projection_before_the_start_is_kept(self):
        start = "2026-12-13T08:30Z"
        sheets = [("v1", sheet("2026-12-12T09:45:00Z", fixture("7", start, 0.60))),
                  ("v2", sheet("2026-12-12T19:40:00Z", fixture("7", start, 0.62))),
                  # built after the first ball: ESPN still said "pre" for a few minutes, the clock says no
                  ("v3", sheet("2026-12-13T08:45:00Z", fixture("7", start, 0.90))),
                  ("v4", sheet("2026-12-13T19:40:00Z", fixture("7", start, 0.99, status="post")))]
        d = ledger.projections("odi", sheets)
        self.assertEqual(len(d), 1)
        r = d.iloc[0]
        self.assertEqual((r.version, r.p_A, r.match_id), ("v2", 0.62, "7"))
        self.assertAlmostEqual(r.hours_before, 12.8)
        self.assertEqual((r.xi_A, bool(r.toss)), ("last XI", False))

    def test_a_match_already_under_way_or_not_modelled_has_no_row(self):
        start = "2026-12-13T08:30Z"
        sheets = [("v1", sheet("2026-12-13T07:00:00Z", fixture("7", start, 0.6, status="in"), fixture("8", start, 0.6, proj=False)))]
        self.assertEqual(len(ledger.projections("odi", sheets)), 0)

    def test_sheets_out_of_order_still_give_the_latest(self):
        start = "2026-12-13T08:30Z"
        sheets = [("v2", sheet("2026-12-12T19:40:00Z", fixture("7", start, 0.62))),
                  ("v1", sheet("2026-12-12T09:45:00Z", fixture("7", start, 0.60)))]
        self.assertEqual(ledger.projections("odi", sheets).iloc[0].version, "v2")

    def test_a_blended_projection_keeps_the_simulators_own_chances(self):
        start = "2026-12-26T23:30Z"
        plain = fixture("7", start, 0.50)
        blended = fixture("8", start, 0.61)
        blended["proj"].update(p_B=0.33, p_draw=0.06, p_tie=0.0,
                               elo_blend={"weight": 0.5, "elo_p_A": 0.775, "as_of": "2026-11-27", "simulator": {"p_A": 0.47, "p_B": 0.47}})
        d = ledger.projections("test", [("v1", sheet("2026-12-26T03:41:00Z", plain, blended))]).set_index("match_id")
        self.assertEqual((d.loc["8", "p_A"], d.loc["8", "sim_p_A"], d.loc["8", "sim_p_B"], d.loc["8", "elo_blend"]), (0.61, 0.47, 0.47, 0.5))
        self.assertEqual((d.loc["7", "sim_p_A"], d.loc["7", "sim_p_B"], d.loc["7", "elo_blend"]), (0.50, d.loc["7", "p_B"], 0.0))

    def test_summary_scores_the_simulator_alone_beside_the_published_number(self):
        d = pd.DataFrame({"fmt": "test", "A": "India", "B": "Sri Lanka", "p_A": [0.6, 0.6], "p_B": [0.3, 0.3], "p_draw": 0.1,
                          "p_tie": 0.0, "sim_p_A": [0.45, 0.45], "sim_p_B": [0.45, 0.45], "winner": ["India", "Sri Lanka"],
                          "m_h24": [0.5, 0.5], "m_close": np.nan})
        r = ledger.summary(d).iloc[0]
        self.assertAlmostEqual(r.model, -(np.log(2 / 3) + np.log(1 / 3)) / 2)
        self.assertAlmostEqual(r.simulator, np.log(2))

    def test_model_number_is_on_the_markets_terms(self):
        d = pd.DataFrame({"fmt": ["test", "odi"], "p_A": [0.45, 0.60], "p_B": [0.15, 0.38], "p_draw": [0.40, 0.0], "p_tie": [0.0, 0.02]})
        np.testing.assert_allclose(ledger.model_p(d), [0.75, 0.61])

    def test_summary_scores_decided_matches_with_a_price(self):
        d = pd.DataFrame({"fmt": "odi", "A": "India", "B": "Sri Lanka", "p_A": [0.7, 0.7, 0.7, 0.7], "p_B": [0.3, 0.3, 0.3, 0.3],
                          "p_draw": 0.0, "p_tie": 0.0, "winner": ["India", "Sri Lanka", None, "India"],
                          "m_h24": [0.6, 0.6, 0.6, np.nan], "m_pre_news": np.nan, "m_post_toss": np.nan})
        s = ledger.summary(d)
        self.assertEqual(len(s), 1)                         # only the state that has prices
        r = s.iloc[0]
        self.assertEqual((r.market_state, r.matches), ("h24", 2))     # the no result and the unpriced match are left out
        self.assertAlmostEqual(r.model, -(np.log(0.7) + np.log(0.3)) / 2)
        self.assertAlmostEqual(r.market, -(np.log(0.6) + np.log(0.4)) / 2)


if __name__ == "__main__":
    unittest.main()
