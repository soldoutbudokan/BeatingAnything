"""The home-edge measurement and its walk-forward fixes (models/intl/backtest/home_edge.py), on synthetic rows."""
import unittest

import numpy as np
import pandas as pd

try:
    from models.intl.backtest import home_edge as he
    from models.intl.backtest import folds, scoring
except ImportError:
    he = None

FL = ["h2023a", "f2023", "h2024a", "f2024", "h2025a", "f2025"]


def rows(n_per=40, bias=0.4, seed=3):
    """Synthetic held-out Tests: the quoted home log-odds sit `bias` above the truth."""
    rng = np.random.default_rng(seed)
    out = []
    for f in FL:
        start = folds.cut_of(f)
        for i in range(n_per):
            true = rng.normal(0.3, 0.8)
            t = 1 / (1 + np.exp(-(true + bias)))
            dr = 0.1
            res = "draw" if rng.random() < dr else ("A" if rng.random() < 1 / (1 + np.exp(-true)) else "B")
            day = start + pd.Timedelta(days=int(i * 170 / n_per))
            out.append({"match_id": f"{f}{i}", "date": day, "last_date": day + pd.Timedelta(days=4), "fold": f, "home": "A",
                        "A": "X", "B": "Y", "res": res, "p_A": (1 - dr) * t, "p_B": (1 - dr) * (1 - t), "p_draw": dr,
                        "q_A": (1 - dr) * t, "q_B": (1 - dr) * (1 - t), "q_draw": dr})
    return pd.DataFrame(out)


@unittest.skipIf(he is None, "model dependencies not installed")
class HomeEdge(unittest.TestCase):
    def test_gap_is_quoted_minus_won_with_an_interval_around_it(self):
        g = he.gap([0.6, 0.6, 0.6, 0.6], [1, 0, 1, 0], n=500)
        self.assertAlmostEqual(g["gap"], 0.1)
        self.assertLessEqual(g["lo"], g["gap"])
        self.assertGreaterEqual(g["hi"], g["gap"])
        self.assertEqual(g["n"], 4)

    def test_fit_shift_recovers_a_known_bias(self):
        rng = np.random.default_rng(0)
        true = rng.normal(0, 1, 20000)
        y = (rng.random(20000) < 1 / (1 + np.exp(-true))).astype(float)
        d, se = he.fit_shift(true + 0.5, y)
        self.assertAlmostEqual(d, -0.5, delta=0.06)
        self.assertLess(se, 0.03)

    def test_a_zero_shift_changes_nothing_and_a_shift_keeps_the_draw(self):
        pa, pb = np.array([0.5, 0.2]), np.array([0.3, 0.7])
        a, b = he.apply_shift(pa, pb, 0.0)
        np.testing.assert_allclose(a, pa, atol=1e-12)
        np.testing.assert_allclose(b, pb, atol=1e-12)
        a, b = he.apply_shift(pa, pb, -0.3)
        np.testing.assert_allclose(a + b, pa + pb)
        self.assertTrue((a < pa).all())
        np.testing.assert_allclose(scoring.logit(a / (a + b)), scoring.logit(pa / (pa + pb)) - 0.3)

    def test_walk_shift_is_neutral_at_first_and_never_looks_ahead(self):
        d = rows()
        s = he.walk_shift(d, FL)
        self.assertEqual(s[FL[0]], 0.0)
        self.assertLess(s[FL[-1]], -0.1)                     # the bias is found from earlier folds
        # changing results in a fold and later leaves that fold's shift alone
        d2 = d.copy()
        late = d2["fold"].isin(FL[3:])
        d2.loc[late, "res"] = "B"
        s2 = he.walk_shift(d2, FL)
        for f in FL[:4]:
            self.assertEqual(s[f], s2[f])
        self.assertNotEqual(s[FL[4]], s2[FL[4]])

    def test_a_test_that_ends_after_the_cut_off_is_not_used(self):
        d = rows()
        k = he.known_before(d, FL[1], FL)
        self.assertTrue(k[d["fold"] == FL[0]].sum() > 0)
        d.loc[d["fold"] == FL[0], "last_date"] = folds.cut_of(FL[1]) + pd.Timedelta(days=1)
        self.assertEqual(he.known_before(d, FL[1], FL).sum(), 0)
        self.assertEqual(he.walk_shift(d, FL[:2])[FL[1]], 0.0)

    def test_the_recent_window_uses_only_the_last_folds(self):
        d = rows()
        k = he.known_before(d, FL[5], FL, recent=2)
        self.assertEqual(set(d["fold"][k]), {FL[3], FL[4]})

    def test_shifted_rows_leave_neutral_tests_and_draws_alone(self):
        d = rows(n_per=5)
        d.loc[0, "home"] = None
        x = he.shifted(d, {f: -0.2 for f in FL})
        self.assertEqual(x.loc[0, "p_A"], d.loc[0, "p_A"])
        self.assertLess(x.loc[1, "p_A"], d.loc[1, "p_A"])
        np.testing.assert_allclose(x["p_A"] + x["p_B"], d["p_A"] + d["p_B"])
        np.testing.assert_allclose(x["p_draw"], d["p_draw"])

    def test_fit_scale_finds_the_scale_the_results_follow(self):
        rng = np.random.default_rng(1)
        n = 20000
        base = rng.normal(0, 0.8, n)
        lo1, loh = base + 0.6, base + 0.3                    # the full edge is worth 0.6 in log-odds
        y = (rng.random(n) < 1 / (1 + np.exp(-(base + 0.6 * 0.4)))).astype(float)   # the truth: 40% of the edge
        self.assertAlmostEqual(he.fit_scale(lo1, loh, y), 0.4, delta=0.1)
        np.testing.assert_allclose(he.interp_lo(lo1, loh, 1.0), lo1)
        np.testing.assert_allclose(he.interp_lo(lo1, loh, 0.5), loh)

    def test_hooks_touch_only_home_tests_and_scale_one_is_the_same_job(self):
        job = {"opts": {"home": "A"}}
        self.assertEqual(he.half(job, {}, "f")["opts"]["homeScale"], 0.5)
        self.assertNotIn("homeScale", he.half({"opts": {"home": None}}, {}, "f")["opts"])

    def test_scale_hook_reads_the_fold_plan_and_leaves_a_fold_at_one_untouched(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "home_edge_scale.json"
            p.write_text(json.dumps({"scale": {"f1": 1.0, "f2": 0.7}}))
            with mock.patch.object(he, "scale_path", lambda v, base=None: p):
                self.assertEqual(he.scale({"opts": {"home": "A"}}, {"variant": "v"}, "f1"), {"opts": {"home": "A"}})
                self.assertEqual(he.scale({"opts": {"home": "A"}}, {"variant": "v"}, "f2")["opts"]["homeScale"], 0.7)
                self.assertNotIn("homeScale", he.scale({"opts": {"home": None}}, {"variant": "v"}, "f2")["opts"])

    def test_walk_scale_is_one_at_first_and_uses_earlier_folds_only(self):
        d = rows()
        dh = d.copy()                                        # half the edge: the bias of 0.4 halved
        t = 1 / (1 + np.exp(-(scoring.logit(d["p_A"] / (d["p_A"] + d["p_B"])) - 0.2)))
        dh["p_A"], dh["p_B"] = 0.9 * t, 0.9 * (1 - t)
        s = he.walk_scale(d, dh, FL)
        self.assertEqual(s[FL[0]], 1.0)
        self.assertLess(s[FL[-1]], 1.0)
        d2 = d.copy()
        d2.loc[d2["fold"].isin(FL[3:]), "res"] = "B"
        s2 = he.walk_scale(d2, dh, FL)
        for f in FL[:4]:
            self.assertEqual(s[f], s2[f])

    def elo_rows(self, points=(120, 0), seed=5):
        """Synthetic decided Tests between four level sides, two years a fold apart: the home side's true edge is
        points[0] Elo points up to the second fold's cut-off and points[1] after it."""
        rng = np.random.default_rng(seed)
        turn = folds.cut_of(FL[1])
        day = pd.date_range("2016-01-05", "2025-12-20", freq="3D")
        n = len(day)
        a = rng.integers(0, 4, n)
        b = (a + rng.integers(1, 4, n)) % 4
        h = np.where(day < turn, points[0], points[1])
        won = (rng.random(n) < 1 / (1 + 10 ** (-h / 400.0))).astype(float)
        t = np.array(["P", "Q", "R", "S"])
        return pd.DataFrame({"match_id": np.arange(n).astype(str), "date": day, "last_date": day + pd.Timedelta(days=4),
                             "A": t[a], "B": t[b], "home": t[a], "sA": won, "result": "win"})

    def test_the_home_points_follow_the_results_before_the_cut_off_only(self):
        m = self.elo_rows()
        live = he.live_by_bonus(m, 8.0, 0.0)
        every, recent = he.walk_bonus(m, live, FL), he.walk_bonus(m, live, FL, years=2)
        self.assertGreaterEqual(every[FL[0]], 80)
        self.assertLessEqual(recent[FL[5]], 40)              # the last two years have no edge
        self.assertGreater(every[FL[5]], recent[FL[5]])      # the whole record still remembers one
        late = m.copy()                                      # results from the third cut-off on, reversed
        late.loc[late["last_date"] >= folds.cut_of(FL[2]), "sA"] = 0.0
        again = he.walk_bonus(late, he.live_by_bonus(late, 8.0, 0.0), FL)
        self.assertEqual([every[f] for f in FL[:3]], [again[f] for f in FL[:3]])
        self.assertNotEqual(every[FL[5]], again[FL[5]])

    def test_an_elo_run_with_the_tuned_points_is_the_benchmark(self):
        from models.intl.backtest import elo
        m = self.elo_rows()
        got = he.elo_with_bonus(m, 24.0, 0.0, {f: 80 for f in FL})
        for f in FL:
            lo, hi = folds.window(f)
            k = ((m["date"] >= lo) & (m["date"] < hi)).to_numpy()
            want = elo.run(m, 24.0, 80.0, 0.0, freeze=lo)[0][k]
            np.testing.assert_allclose([got[i] for i in m["match_id"][k]], want)

    def test_compare_scores_a_candidate_against_itself_as_no_change(self):
        d = rows(n_per=500)
        for s in "AB":
            for q in (5, 25, 50, 75, 95):
                d[f"q{q:02d}_t1{s}"] = 300.0 + q
            d[f"t1{s}"] = 320.0
        r = he.compare(d, d, pinball=True)
        self.assertEqual(r["d2"][0], 0.0)
        self.assertFalse(r["pass"])
        good = he.shifted(d, {f: -0.4 for f in FL})          # the true bias removed
        r = he.compare(good, d)
        self.assertLess(r["d2"][0], 0)
        self.assertLess(abs(r["gap"]["gap"]), abs(r["ref_gap"]["gap"]))

    def test_needed_is_the_sample_that_puts_the_mean_z_errors_from_zero(self):
        d = np.array([0.0, 0.2] * 50)                        # mean 0.1, SD about 0.1
        self.assertAlmostEqual(he.needed(d, z=2.0), 4 * d.std(ddof=1) ** 2 / 0.01)
        self.assertEqual(he.needed(np.zeros(5) + 0.0), float("inf"))


if __name__ == "__main__":
    unittest.main()
