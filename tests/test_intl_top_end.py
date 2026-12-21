"""The top-end candidates (models/intl/uncertainty/topend.py): the cap, the shrink, the walk-forward choice of their
parameter, the shock scaling, and the committed results of reports/cricket-test-top-end-2026-12-21.py."""
import copy
import importlib.util
import json
import unittest
from pathlib import Path

import numpy as np

try:
    import pandas as pd
    from models.intl.backtest import folds, scoring  # noqa: F401
    from models.intl.uncertainty import topend
except ImportError:
    topend = None

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "reports" / "cricket-test-top-end-2026-12-21.py"
RESULT = SCRIPT.with_suffix(".json")
SHOCKS = SCRIPT.with_name(SCRIPT.stem + "-shocks.csv")
CSV = ROOT / "data" / "backtest" / "test" / "forecasts_ext.csv"
FL = ["a", "b", "c", "d"]
CUTS = {f: i for i, f in enumerate(FL)}
ENDS = {f: i + 1 for i, f in enumerate(FL)}


def synthetic(n_per=300, seed=1, stretch=2.0):
    """Quoted log-odds are `stretch` times the true ones beyond the knot: too sure at the top only."""
    rng = np.random.default_rng(seed)
    k = np.log(topend.KNOT / (1 - topend.KNOT))
    true = rng.normal(0, 1.6, n_per * len(FL))
    a = np.abs(true)
    quoted = np.sign(true) * np.where(a > k, k + stretch * (a - k), a)
    y = (rng.random(len(true)) < 1 / (1 + np.exp(-true))).astype(float)
    return 1 / (1 + np.exp(-quoted)), y, np.repeat(FL, n_per)


@unittest.skipIf(topend is None, "model dependencies not installed")
class Transforms(unittest.TestCase):
    def test_cap_off_returns_the_input(self):
        p = np.array([0.02, 0.4, 0.5, 0.93, 0.999])
        np.testing.assert_array_equal(topend.cap(p, 1.0), p)

    def test_cap_limits_both_sides_and_leaves_the_middle(self):
        p = np.array([0.02, 0.4, 0.5, 0.93, 0.999])
        np.testing.assert_allclose(topend.cap(p, 0.9), [0.1, 0.4, 0.5, 0.9, 0.9])

    def test_shrink_off_returns_the_input(self):
        p = np.array([0.02, 0.4, 0.5, 0.93, 0.999])
        np.testing.assert_array_equal(topend.shrink(p, 1.0), p)

    def test_shrink_zero_is_a_cap_at_the_knot(self):
        p = np.array([0.02, 0.4, 0.5, 0.93, 0.999])
        np.testing.assert_allclose(topend.shrink(p, 0.0), topend.cap(p, topend.KNOT))

    def test_shrink_is_untouched_below_the_knot_symmetric_and_keeps_the_order(self):
        p = np.linspace(0.01, 0.99, 99)
        q = topend.shrink(p, 0.4)
        inside = (p >= 0.2) & (p <= 0.8)
        np.testing.assert_array_equal(q[inside], p[inside])
        np.testing.assert_allclose(q, 1 - topend.shrink(1 - p, 0.4), atol=1e-12)
        self.assertTrue((np.diff(q) > 0).all())
        self.assertTrue((np.abs(q[~inside] - 0.5) < np.abs(p[~inside] - 0.5)).all())

    def test_shrink_halves_the_log_odds_beyond_the_knot(self):
        k = np.log(4.0)
        p = 1 / (1 + np.exp(-(k + 1.0)))
        self.assertAlmostEqual(float(topend.shrink(np.array([p]), 0.5)[0]), 1 / (1 + np.exp(-(k + 0.5))), places=10)


@unittest.skipIf(topend is None, "model dependencies not installed")
class WalkForward(unittest.TestCase):
    def test_too_few_matches_changes_nothing(self):
        p, y = np.full(topend.MIN_TRAIN - 1, 0.99), np.zeros(topend.MIN_TRAIN - 1)
        self.assertEqual(topend.fit(topend.cap, topend.CAP_GRID, p, y, 1.0), 1.0)

    def test_ties_go_to_no_change(self):
        p, y = np.full(60, 0.6), np.r_[np.ones(36), np.zeros(24)]   # no forecast reaches any cap: every value ties
        self.assertEqual(topend.fit(topend.cap, topend.CAP_GRID, p, y, 1.0), 1.0)
        self.assertEqual(topend.fit(topend.shrink, topend.SHRINK_GRID, p, y, 1.0), 1.0)

    def test_fit_finds_a_cap_when_the_top_is_too_sure(self):
        p, y = np.full(100, 0.98), np.r_[np.ones(86), np.zeros(14)]
        self.assertEqual(topend.fit(topend.cap, topend.CAP_GRID, p, y, 1.0), 0.86)

    def test_earlier_folds_are_those_that_ended_by_the_cut_off(self):
        self.assertEqual(topend.earlier("a", FL, CUTS, ENDS), [])
        self.assertEqual(topend.earlier("c", FL, CUTS, ENDS), ["a", "b"])

    def test_first_fold_is_unchanged_and_later_folds_are_shrunk(self):
        p, y, fold = synthetic()
        out, par = topend.walk_forward(topend.shrink, topend.SHRINK_GRID, 1.0, p, y, fold, FL, CUTS, ENDS)
        self.assertEqual(par["a"], 1.0)
        np.testing.assert_array_equal(out[fold == "a"], p[fold == "a"])
        self.assertTrue(all(par[f] < 1 for f in FL[1:]))
        self.assertLess(topend.ll2_each(out, y).mean(), topend.ll2_each(p, y).mean())

    def test_a_fold_never_sees_its_own_or_later_results(self):
        p, y, fold = synthetic()
        _, par = topend.walk_forward(topend.shrink, topend.SHRINK_GRID, 1.0, p, y, fold, FL, CUTS, ENDS)
        y2 = y.copy()
        late = np.isin(fold, ["c", "d"])
        y2[late] = 1 - y2[late]
        _, par2 = topend.walk_forward(topend.shrink, topend.SHRINK_GRID, 1.0, p, y2, fold, FL, CUTS, ENDS)
        self.assertEqual([par[f] for f in "abc"], [par2[f] for f in "abc"])

    def test_gap_keeps_out_a_test_that_could_finish_after_the_cut_off(self):
        fold = np.array(["a", "a", "a", "b"])
        start = np.array([0.0, 0.5, 0.9, 1.2])    # fold a is scored on [0, 1); fold b's cut-off is 1
        np.testing.assert_array_equal(topend.train_mask("b", fold, FL, CUTS, ENDS), [True, True, True, False])
        np.testing.assert_array_equal(topend.train_mask("b", fold, FL, CUTS, ENDS, start, 0.2), [True, True, False, False])
        np.testing.assert_array_equal(topend.train_mask("c", fold, FL, CUTS, ENDS, start, 0.2), [True, True, True, True])

    def test_a_result_inside_the_gap_does_not_move_the_next_parameter(self):
        p, y, fold = synthetic()
        start = np.concatenate([CUTS[f] + np.linspace(0, 0.999, 300) for f in FL])
        _, par = topend.walk_forward(topend.shrink, topend.SHRINK_GRID, 1.0, p, y, fold, FL, CUTS, ENDS, start, 0.1)
        y2 = y.copy()
        late = (fold == "a") & (start + 0.1 > CUTS["b"])    # the last tenth of fold a
        self.assertGreater(late.sum(), 20)
        y2[late] = 1 - y2[late]
        _, par2 = topend.walk_forward(topend.shrink, topend.SHRINK_GRID, 1.0, p, y2, fold, FL, CUTS, ENDS, start, 0.1)
        self.assertEqual(par["b"], par2["b"])

    def test_pick_between_simulations_uses_earlier_folds_only(self):
        p, y, fold = synthetic(stretch=1.0)
        worse = np.clip(p + np.where(p > 0.5, 0.2, -0.2), 0.01, 0.99)
        good_late = np.where(np.isin(fold, ["d"]), p, worse)    # the other simulation is good in the last fold only
        out, par = topend.walk_forward_pick({1.0: p, 2.0: good_late}, y, fold, FL, CUTS, ENDS)
        self.assertEqual(par, {f: 1.0 for f in FL})
        np.testing.assert_array_equal(out, p)
        out, par = topend.walk_forward_pick({1.0: worse, 2.0: p}, y, fold, FL, CUTS, ENDS)
        self.assertEqual(par, {"a": 1.0, "b": 2.0, "c": 2.0, "d": 2.0})
        np.testing.assert_array_equal(out[fold == "b"], p[fold == "b"])


@unittest.skipIf(topend is None, "model dependencies not installed")
class ShockScale(unittest.TestCase):
    SP = {"shock": {"L_match": [[0.2, 0.0], [0.05, 0.1]], "L_side": [[0.1, 0.0], [0.0, 0.1]], "L_inn": [[0.3, 0.0], [0.0, 0.3]]}}

    def test_one_changes_nothing(self):
        self.assertEqual(topend.scale_shock(copy.deepcopy(self.SP), 1.0), self.SP)

    def test_four_doubles_match_and_side_and_leaves_the_innings_shock(self):
        sp = topend.scale_shock(copy.deepcopy(self.SP), 4.0)
        np.testing.assert_allclose(sp["shock"]["L_match"], 2 * np.array(self.SP["shock"]["L_match"]))
        np.testing.assert_allclose(sp["shock"]["L_side"], 2 * np.array(self.SP["shock"]["L_side"]))
        self.assertEqual(sp["shock"]["L_inn"], self.SP["shock"]["L_inn"])

    def test_a_build_without_a_side_shock_is_accepted(self):
        sp = {"shock": {"L_match": [[0.2, 0.0], [0.0, 0.1]]}}
        self.assertEqual(list(topend.scale_shock(sp, 2.0)["shock"]), ["L_match"])


@unittest.skipIf(topend is None or not (CSV.exists() and RESULT.exists()), "forecasts or results not present")
class CommittedResults(unittest.TestCase):
    """The cap and shrink results in the json are what the script computes from the tracked forecasts."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("top_end_report", SCRIPT)
        cls.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.m)
        cls.m.N_BOOT = 400
        cls.d = cls.m.load()
        cls.want = json.loads(RESULT.read_text())

    def test_the_file_is_the_sixteen_folds(self):
        self.assertEqual((len(self.d), int(self.d["dec"].sum())), (297, 258))
        self.assertEqual(sorted(self.d["fold"].unique()), sorted(self.m.ORDER))

    def test_top_bin_matches_the_published_calibration(self):
        t = self.want["diagnosis"]
        self.assertEqual((t["model"]["top"]["n"], t["blend"]["top"]["n"], t["elo_frozen"]["top"]["n"]), (29, 26, 22))
        got = self.m.diagnosis(self.d)
        for k in ("model", "blend", "elo_frozen"):
            self.assertAlmostEqual(got[k]["top"]["won"], t[k]["top"]["won"], places=4)
            self.assertAlmostEqual(got[k]["top"]["z"], t[k]["top"]["z"], places=3)

    def test_cap_and_shrink_reproduce(self):
        for name, fn, grid in (("cap", topend.cap, topend.CAP_GRID), ("shrink", topend.shrink, topend.SHRINK_GRID)):
            r = self.m.transform_candidate(self.d, "blend", fn, grid)
            w = self.want[name]["blend"]
            self.assertAlmostEqual(r["two_way"]["diff"], w["two_way"]["diff"], places=4)
            self.assertAlmostEqual(r["three_way"]["diff"], w["three_way"]["diff"], places=4)
            self.assertEqual({k: float(v) for k, v in r["parameter"].items()}, {k: float(v) for k, v in w["parameter"].items()})
            self.assertAlmostEqual(r["ll2_base"], 0.5824, places=4)
            f, g = r["as_first_run"], w["as_first_run"]
            self.assertAlmostEqual(f["two_way"]["diff"], g["two_way"]["diff"], places=4)
            self.assertEqual({k: float(v) for k, v in f["parameter"].items()}, {k: float(v) for k, v in g["parameter"].items()})

    def test_the_gap_drops_the_four_tests_that_started_just_before_a_cut_off(self):
        self.assertEqual(self.want["gap_days"], 5)
        self.assertEqual(self.m.dropped_by_gap(self.d), self.want["dropped_by_gap"])
        self.assertEqual([t["date"] for t in self.want["dropped_by_gap"]], ["2022-06-29", "2023-06-28", "2025-06-28", "2026-06-28"])
        for t in self.want["dropped_by_gap"]:   # each started within five days of the next cut-off
            nxt = self.m.ORDER[self.m.ORDER.index(t["fold"]) + 1]
            self.assertGreater(pd.Timestamp(t["date"]) + self.m.GAP, self.m.CUTS[nxt])

    @unittest.skipIf(not SHOCKS.exists(), "the per-Test shock chances are not present")
    def test_shock_candidate_reproduces_from_the_tracked_chances(self):
        w = self.want.get("shock")
        if not w:
            self.skipTest("candidate 3 was not run")
        keep = self.m.sims
        self.m.sims = lambda name: None      # no cache: the chances come from the csv
        try:
            r = self.m.shock_candidate(self.d)
        finally:
            self.m.sims = keep
        for who in ("blend", "model"):
            self.assertAlmostEqual(r[who]["two_way"]["diff"], w[who]["two_way"]["diff"], places=4)
            self.assertAlmostEqual(r[who]["three_way"]["diff"], w[who]["three_way"]["diff"], places=4)
            self.assertEqual({k: float(v) for k, v in r[who]["parameter"].items()}, {k: float(v) for k, v in w[who]["parameter"].items()})
        for kk in (2.0, 4.0):
            for c in ("model_ll2", "blend_ll2", "blend_ll3", "draw_said"):
                self.assertAlmostEqual(r["fixed"][kk][c], w["fixed"][str(kk)][c], places=4)
            for c in ("model_ll2_vs_k1", "blend_ll2_vs_k1", "blend_ll3_vs_k1"):
                self.assertAlmostEqual(r["fixed"][kk][c]["diff"], w["fixed"][str(kk)][c]["diff"], places=4)

    def test_fixed_shock_intervals_all_include_zero_as_the_report_says(self):
        s = self.want.get("shock")
        if not s:
            self.skipTest("candidate 3 was not run")
        for kk in ("2.0", "4.0"):
            for c in ("model_ll2_vs_k1", "blend_ll2_vs_k1", "blend_ll3_vs_k1"):
                self.assertTrue(s["fixed"][kk][c]["lo"] < 0 < s["fixed"][kk][c]["hi"], (kk, c))

    def test_first_three_folds_are_never_changed(self):
        for name in ("cap", "shrink"):
            for who in ("blend", "model"):
                par = self.want[name][who]["parameter"]
                self.assertEqual([par[f] for f in ("h2019a", "f2019", "h2020a")], [1.0, 1.0, 1.0])

    def test_shocks_times_one_is_the_published_simulation(self):
        s = self.want.get("shock")
        if not s:
            self.skipTest("candidate 3 was not run")
        self.assertAlmostEqual(s["fixed"]["1.0"]["blend_ll2"], self.want["cap"]["blend"]["ll2_base"], places=4)
        self.assertAlmostEqual(s["fixed"]["1.0"]["model_ll2"], self.want["cap"]["model"]["ll2_base"], places=4)
        self.assertEqual([s["blend"]["parameter"][f] for f in ("h2019a", "f2019", "h2020a")], [1.0, 1.0, 1.0])

    def test_no_candidate_is_marked_passed_against_the_rule(self):
        for name in ("cap", "shrink", "shock"):
            r = self.want.get(name)
            if not r:
                continue
            b = r["blend"]
            self.assertEqual(b["pass"], b["two_way"]["hi"] < 0 and not b["three_way"]["lo"] > 0)


if __name__ == "__main__":
    unittest.main()
