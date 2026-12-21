"""Walk-forward backtest harness for the Test model: scoring maths, Elo without look-ahead, warm starts, the
fold records and the market interface, all on small synthetic inputs (no fitted data needed)."""
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl import config
from models.intl.backtest import blend, elo, folds, market, scoring
from models.intl.backtest.warm import warm_start


class ProperScores(unittest.TestCase):
    def test_log_losses_and_brier(self):
        self.assertAlmostEqual(scoring.ll2([0.5, 0.5], [1, 0]), np.log(2))
        self.assertAlmostEqual(scoring.ll2([0.8], [1]), -np.log(0.8))
        self.assertAlmostEqual(scoring.ll2([1.0], [0]), -np.log(1e-4))   # clipped, not infinite
        l3 = scoring.ll3_each([0.5, 0.2, 0.3], [0.3, 0.5, 0.3], [0.2, 0.3, 0.4], np.array(["A", "B", "draw"]))
        np.testing.assert_allclose(l3, -np.log([0.5, 0.5, 0.4]))
        self.assertAlmostEqual(scoring.brier2([0.7, 0.4], [1, 0]), (0.09 + 0.16) / 2)
        self.assertAlmostEqual(scoring.brier3([1.0], [0.0], [0.0], np.array(["A"])), 0.0)
        self.assertAlmostEqual(scoring.brier3([0.0], [1.0], [0.0], np.array(["A"])), 2.0)
        np.testing.assert_allclose(scoring.two_way([0.45, 0.0], [0.45, 0.0]), [0.5, 0.5])
        np.testing.assert_allclose(scoring.two_way([0.6], [0.2]), [0.75])
        self.assertTrue(np.isnan(scoring.two_way([np.nan], [np.nan])[0]))   # an unpriced match stays unpriced

    def test_favourite_and_calibration_table(self):
        said, won = scoring.favourite([0.8, 0.3, 0.55], [1, 1, 1])
        self.assertAlmostEqual(said, (0.8 + 0.7 + 0.55) / 3)
        self.assertAlmostEqual(won, 2 / 3)   # the 0.3 side won, so its favourite lost
        t = scoring.calibration_table([0.8, 0.3, 0.55, 0.95], [1, 1, 1, 0])
        self.assertEqual(t["n"].tolist(), [1, 0, 1, 1, 1])
        self.assertEqual(t["n"].sum(), 4)

    def test_temper_finds_overconfidence_and_lofo_uses_other_folds(self):
        rng = np.random.default_rng(1)
        z = rng.normal(0, 1.5, 4000)
        y = (rng.random(4000) < 1 / (1 + np.exp(-z))).astype(float)
        s, _ = scoring.temper(1 / (1 + np.exp(-2 * z)), y)   # forecasts twice as extreme as the truth
        self.assertAlmostEqual(s, 0.5, delta=0.06)
        g = np.repeat(np.arange(4), 1000)
        p = 1 / (1 + np.exp(-2 * z))
        loss, scales = scoring.temper_lofo(p, y, g)
        for k in range(4):
            self.assertAlmostEqual(scales[k], scoring.temper(p[g != k], y[g != k])[0], places=6)
        self.assertEqual(len(loss), 4000)
        self.assertTrue(np.isnan(scoring.temper_lofo(p, y, np.zeros(4000))[0]).all())   # one fold: nothing to fit on

    def test_stacking_recovers_weights(self):
        rng = np.random.default_rng(2)
        a, b = rng.normal(0, 1, 5000), rng.normal(0, 1, 5000)
        y = (rng.random(5000) < 1 / (1 + np.exp(-(0.8 * a + 0.3 * b)))).astype(float)
        s = scoring.stack([1 / (1 + np.exp(-a)), 1 / (1 + np.exp(-b))], y, np.repeat(np.arange(5), 1000))
        np.testing.assert_allclose(s["coef"], [0.8, 0.3], atol=0.1)
        self.assertEqual(len(s["lofo"]), 5000)
        self.assertLess(s["lofo"].mean(), np.log(2))

    def test_paired_bootstrap(self):
        x = np.linspace(0.3, 0.9, 50)
        b = scoring.paired_bootstrap(x, x, n=500)
        self.assertEqual((b["diff"], b["lo"], b["hi"]), (0.0, 0.0, 0.0))
        b = scoring.paired_bootstrap(x - 0.1, x, n=500)
        self.assertAlmostEqual(b["diff"], -0.1)
        self.assertEqual(b["p_a_better"], 1.0)
        b = scoring.paired_bootstrap(x - np.linspace(-0.1, 0.3, 50), x, n=2000, groups=np.repeat(np.arange(5), 10))
        self.assertLess(b["lo"], b["diff"])
        self.assertLess(b["diff"], b["hi"])

    def test_first_innings_scores(self):
        self.assertAlmostEqual(scoring.pinball([[100.0]], [0.5], [120])[0], 10.0)
        self.assertAlmostEqual(scoring.pinball([[100.0]], [0.9], [80])[0], 2.0)
        # normal CRPS against a numerical integral of (F(x) - 1{x >= y})^2
        from scipy.stats import norm
        x = np.linspace(-400, 1000, 200001)
        num = np.trapezoid((norm.cdf(x, 300, 80) - (x >= 350)) ** 2, x)
        self.assertAlmostEqual(scoring.crps_normal([300], [80], [350])[0], num, places=2)
        d = pd.DataFrame({"t1A": [300, 200], "t1B": [250, np.nan], "x_t1A": [310, 210], "x_t1B": [240, 260],
                          "sd_t1A": [80, 80], "sd_t1B": [80, 80]})
        t = scoring.totals_table(d)
        self.assertEqual(t["n"], 3)
        self.assertAlmostEqual(t["bias"], (10 + 10 - 10) / 3)
        self.assertAlmostEqual(t["mae"], 10)

    def test_by_team(self):
        d = pd.DataFrame({"A": ["X", "X"], "B": ["Y", "Z"], "home": ["A", None], "res": ["A", "B"]})
        t = scoring.by_team(d, np.array([0.6, 0.5]), np.array([0.3, 0.4])).set_index(["team", "where"])
        self.assertAlmostEqual(t.loc[("X", "home"), "exp"], 0.6)
        self.assertEqual(t.loc[("Z", "neutral"), "wins"], 1)


def elo_matches(results):
    """Five-day Tests a week apart between three sides, home side A."""
    n = len(results)
    d = pd.date_range("2020-01-01", periods=n, freq="7D")
    teams = [("P", "Q"), ("Q", "R"), ("R", "P")]
    return pd.DataFrame({"date": d, "last_date": d + pd.Timedelta(days=4), "A": [teams[i % 3][0] for i in range(n)],
                         "B": [teams[i % 3][1] for i in range(n)], "home": [teams[i % 3][0] for i in range(n)],
                         "sA": results})


class EloNoLookAhead(unittest.TestCase):
    def test_future_results_do_not_move_past_forecasts(self):
        rng = np.random.default_rng(3)
        r = rng.choice([0.0, 0.5, 1.0], 30)
        e1, _ = elo.run(elo_matches(r), 30, 50)
        r2 = r.copy()
        r2[15:] = 1 - r2[15:]
        e2, _ = elo.run(elo_matches(r2), 30, 50)
        np.testing.assert_array_equal(e1[:16], e2[:16])   # match 15's forecast is made before its own result
        self.assertFalse(np.array_equal(e1[16:], e2[16:]))

    def test_a_result_counts_only_once_the_match_has_ended(self):
        m = elo_matches([1.0, 1.0])
        m.loc[1, "date"] = m.loc[0, "date"] + pd.Timedelta(days=2)   # starts while the first is still being played
        m.loc[1, ["A", "B", "home"]] = ["P", "R", "P"]
        e, _ = elo.run(m, 30, 0, strict=True)
        self.assertAlmostEqual(e[1], 0.5)
        e, _ = elo.run(m, 30, 0, strict=False)   # the scratch ordering would have used it
        self.assertGreater(e[1], 0.5)

    def test_frozen_forecasts_ignore_results_after_the_cut(self):
        r = np.ones(12)
        m = elo_matches(r)
        cut = m["date"][6]
        e, _ = elo.run(m, 30, 0, freeze=cut)
        r2 = r.copy()
        r2[6:] = 0
        e2, _ = elo.run(elo_matches(r2), 30, 0, freeze=cut)
        np.testing.assert_array_equal(e, e2)
        self.assertEqual(e[9], e[6])   # P at home to Q both times, ratings frozen in between

    def test_tuning_window_ends_before_the_folds(self):
        with self.assertRaises(AssertionError):
            elo.tune(elo_matches(np.ones(5)), end="2023-03-01")


class EloBlend(unittest.TestCase):
    def rows(self):
        return pd.DataFrame({"fold": ["a", "a", "b", "c"], "res": ["A", "B", "draw", "A"],
                             "p_A": [0.60, 0.20, 0.45, 0.70], "p_B": [0.20, 0.60, 0.45, 0.10], "p_draw": [0.20, 0.20, 0.10, 0.20],
                             "q_A": [0.64, 0.16, 0.45, 0.70], "q_B": [0.16, 0.64, 0.45, 0.10], "q_draw": [0.20, 0.20, 0.10, 0.20]})

    def test_half_and_half_on_log_odds(self):
        self.assertAlmostEqual(float(blend.two([0.75], [0.75])[0]), 0.75)
        self.assertAlmostEqual(float(blend.two([0.9], [0.1])[0]), 0.5)
        self.assertAlmostEqual(float(blend.two([0.8], [0.5])[0]), 2 / 3)        # log-odds log 4 and 0 average to log 2
        self.assertAlmostEqual(float(blend.two([0.8], [0.5], 1.0)[0]), 0.8)     # all weight on the simulator
        self.assertAlmostEqual(float(blend.two([0.8], [0.5], 0.3, 0.0)[0]), 1 / (1 + 4 ** -0.3))

    def test_draw_is_kept_and_sides_share_the_rest(self):
        x = self.rows()
        out = blend.resplit(x, np.array([0.5, 0.5, 0.8, 0.875]))
        np.testing.assert_allclose(out["p_draw"], x["p_draw"])
        np.testing.assert_allclose(out["p_A"] + out["p_B"], x["p_A"] + x["p_B"])
        self.assertAlmostEqual(out["p_A"].iloc[0], 0.8 * (np.sqrt(3) / (1 + np.sqrt(3))))   # 0.75 and 0.5 on log-odds
        self.assertAlmostEqual(out["p_A"].iloc[2], 0.9 * (2 / 3))               # the simulator's coin against Elo's 0.8
        self.assertAlmostEqual(out["p_A"].iloc[3], 0.8 * 0.875)                 # both say 0.875
        self.assertAlmostEqual(out["q_A"].iloc[0], 0.8 * (2 / 3))               # toss known: 0.8 and 0.5
        self.assertEqual(x["p_A"].iloc[0], 0.60)                                # the input rows are not changed

    def test_fitted_weights_use_earlier_folds_only(self):
        rng = np.random.default_rng(0)
        n = 600
        z = rng.normal(0, 1, n)
        y = rng.random(n) < 1 / (1 + np.exp(-z))
        e = 1 / (1 + np.exp(-(z + rng.normal(0, 0.5, n))))
        x = pd.DataFrame({"fold": np.repeat(["a", "b", "c", "d"], n // 4), "res": np.where(y, "A", "B"),
                          "p_A": 0.5, "p_B": 0.5})                              # the simulator knows nothing
        w = blend.fitted_weights(x, e, ["a", "b", "c", "d"])
        self.assertEqual((w["a"], w["b"]), ((0.5, 0.5), (0.5, 0.5)))            # nothing behind the first two folds
        self.assertGreater(w["c"][1], 0.5)                                      # Elo carries the signal
        x2 = x.copy()
        x2.loc[x2["fold"] == "d", "res"] = "A"                                  # change the last fold's results
        self.assertEqual(blend.fitted_weights(x2, e, ["a", "b", "c", "d"])["d"], w["d"])
        self.assertEqual(blend.fitted_weights(x2, e, ["a", "b", "c", "d"])["c"], w["c"])


class WarmStart(unittest.TestCase):
    def test_maps_by_block_and_label(self):
        W = np.arange(14, dtype=float).reshape(7, 2)
        old = {"bat": (0, ["a", "b", "c"], "bat"), "gone": (3, ["z"], "x"), "cs": (4, ["E|1", "E|2", "I|1"], "cs")}
        new = {"cs": (0, ["E|1", "E|2", "E|3", "I|1"], "cs"), "bat": (4, ["c", "a", "d"], "bat"), "fresh": (7, ["q"], "y")}
        W0, n = warm_start(W, old, new, 8)
        self.assertEqual(n, 5)
        np.testing.assert_array_equal(W0[0], W[4])
        np.testing.assert_array_equal(W0[1], W[5])
        np.testing.assert_array_equal(W0[2], [0, 0])   # a new season starts at zero
        np.testing.assert_array_equal(W0[3], W[6])
        np.testing.assert_array_equal(W0[4], W[2])
        np.testing.assert_array_equal(W0[5], W[0])
        np.testing.assert_array_equal(W0[6:], np.zeros((2, 2)))

    def test_same_design_is_the_identity_and_repeats_match_in_order(self):
        W = np.random.default_rng(0).normal(size=(4, 3))
        blocks = {"gs_ph": (0, ["2020", "2020", "2021", "2021"], "gs")}
        W0, n = warm_start(W, blocks, blocks, 4)
        np.testing.assert_array_equal(W0, W)
        self.assertEqual(n, 4)


class Folds(unittest.TestCase):
    def test_earlier_folds_are_optional_and_tile(self):
        self.assertEqual(len(folds.STANDARD), 8)
        self.assertEqual(len(folds.EARLY), 8)
        self.assertTrue(all(f in folds.CUTS for f in folds.EARLY))
        order = list(folds.EARLY) + folds.STANDARD
        ends = [folds.window(f)[1] for f in order[:-1]]
        self.assertEqual(ends, [folds.cut_of(f) for f in order[1:]])          # sixteen half-years, no gap or overlap
        self.assertEqual(folds.FOLDS, order if folds.EXT else folds.STANDARD)
        self.assertLessEqual(pd.Timestamp(elo.TUNE_END), min(folds.cut_of(f) for f in folds.FOLDS))

    @unittest.skipIf(folds.EXT, "the published tables are on the eight standard folds")
    def test_windows_follow_the_cut_offs(self):
        self.assertEqual(len(folds.FOLDS), 8)
        lo, hi = folds.window("f2023")
        self.assertEqual((str(lo.date()), str(hi.date())), ("2023-07-01", "2024-01-01"))
        ends = [folds.window(f)[1] for f in folds.FOLDS[:-1]]
        self.assertEqual(ends, [folds.cut_of(f) for f in folds.FOLDS[1:]])   # windows tile, no overlap

    def test_fold_formats_point_at_the_fold_and_are_restored(self):
        with tempfile.TemporaryDirectory() as td:
            fm = folds.fold_formats("v", "h2024a", base=td)
            self.assertEqual(fm["test"].pool_since, "2020-01-01")
            self.assertEqual(fm["test"].ref_since, "2019-03-01")
            live = config.FORMATS["test"]
            with folds.using(fm):
                self.assertEqual(config.FORMATS["test"].proc, Path(td) / "v" / "h2024a")
                self.assertEqual(config.FORMATS["odi"].proc, Path(td) / "_data" / "h2024a" / "odi")
            self.assertIs(config.FORMATS["test"], live)
        self.assertEqual(config.TEST.proc, config.ROOT / "data" / "processed" / "intl" / "test")


class MarketInterface(unittest.TestCase):
    def setUp(self):
        self.m = pd.DataFrame({"match_id": ["1", "2"], "date": pd.to_datetime(["2025-01-03", "2025-02-01"]), "A": ["India", "England"],
                               "B": ["Australia", "India"]})

    def test_wide_maps_teams_to_sides(self):
        t = pd.DataFrame({"match_id": ["1", "1", "1", "2", "2"], "source": ["px"] * 3 + ["bf"] * 2,
                          "team": ["Australia", "India", "draw", "India", "England"], "p": [0.3, 0.5, 0.2, 0.55, 0.45]})
        w = market.wide(t, self.m).set_index("match_id")
        self.assertAlmostEqual(w.loc["1", "mkt_px_A"], 0.5)
        self.assertAlmostEqual(w.loc["1", "mkt_px_draw"], 0.2)
        self.assertAlmostEqual(w.loc["2", "mkt_bf_B"], 0.55)
        self.assertEqual(market.sources(w.reset_index()), ["bf", "px"])

    def test_prices_after_the_start_are_refused(self):
        t = pd.DataFrame({"match_id": ["1", "1"], "source": ["px", "px"], "team": ["India", "Australia"], "p": [0.6, 0.4],
                          "as_of": pd.to_datetime(["2025-01-04 10:00", "2025-01-04 10:00"])})
        with self.assertRaises(ValueError):
            market.wide(t, self.m)
        t["as_of"] = pd.to_datetime(["2025-01-03 04:00"] * 2)   # first morning: still pre-match
        self.assertAlmostEqual(market.wide(t, self.m).set_index("match_id").loc["1", "mkt_px_A"], 0.6)

    def test_the_market_streams_table_is_converted(self):
        t = pd.DataFrame({"match_id": ["1", "1", "2"], "source": ["kalshi", "kalshi", "pinnacle"], "state": ["close", "h24", "close"],
                          "team1": ["Australia", "Australia", "India"], "team2": ["India", "India", "England"],
                          "p_team1": [0.3, 0.2, 0.6], "p_team2": [0.5, 0.6, 0.4], "p_draw": [0.2, 0.2, np.nan],
                          "p_team1_two_way": [0.375, 0.25, 0.6], "price_ts": ["2025-01-02T23:00Z", "2025-01-02T00:00Z", "2025-01-31T09:00Z"]})
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "prices.csv"
            t.to_csv(p, index=False)
            w = market.wide(market.load(p), self.m).set_index("match_id")
        self.assertAlmostEqual(w.loc["1", "mkt_kalshi_A"], 0.5)      # India is side A here
        self.assertAlmostEqual(w.loc["1", "mkt_kalshi_draw"], 0.2)
        self.assertAlmostEqual(w.loc["2", "mkt_pinnacle_B"], 0.6)
        self.assertTrue(np.isnan(w.loc["2", "mkt_pinnacle_draw"]) if "mkt_pinnacle_draw" in w else True)


class ResidualColumns(unittest.TestCase):
    def test_expected_runs_and_wickets(self):
        try:
            from models.intl.backtest import resid
        except ImportError as e:   # the fit code needs numba, which CI does not install
            self.skipTest(f"model dependencies not installed: {e}")
        P = np.zeros((2, 11))
        P[0, resid.C["r4"]] = 0.5
        P[0, resid.C["r0"]] = 0.5
        P[1, resid.C["wicket"]] = 1.0
        d = pd.DataFrame({"cls": ["r4", "wicket"]})
        t = resid.ball_table(P, d, np.array([resid.C["r4"], resid.C["wicket"]]))
        np.testing.assert_allclose(t["xr"], [2.0, 0.0])
        np.testing.assert_allclose(t["vr"], [4.0, 0.0])
        np.testing.assert_allclose(t["xw"], [0.0, 1.0])
        np.testing.assert_allclose(t["ll"], [np.log(2), 0.0], atol=1e-9)
        np.testing.assert_allclose(t["w"], [0.0, 1.0])


if __name__ == "__main__":
    unittest.main()
