"""The second ODI walk-forward's declared rules, on made-up matches whose answers are known."""
import unittest

import numpy as np
import pandas as pd

try:
    from models.intl.backtest import odi, odi_early as oe
except ImportError:                                       # numba and pyarrow are not installed everywhere
    oe = None

Q = {"q05_t1": -1.645, "q25_t1": -0.674, "q50_t1": 0.0, "q75_t1": 0.674, "q95_t1": 1.645}


@unittest.skipIf(oe is None, "model dependencies not installed")
class Rules(unittest.TestCase):
    def frame(self, n=1200, seed=1, said=30.0, fixed=60.0, true=60.0, bias=0.0, blend_helps=False, home_bonus=0.0):
        """n matches of three to a series; totals spread by `true` runs, the base says `said` and the shock build `fixed`."""
        rng = np.random.default_rng(seed)
        s = lambda z: 1 / (1 + np.exp(-z))
        z = rng.normal(0, 0.6, n)
        noise = rng.normal(0, 1.2, n) if blend_helps else np.zeros(n)
        home = np.where(np.arange(n) % 2 == 0, "A", None)
        y = (rng.random(n) < np.clip(s(z) + np.where(home == "A", home_bonus, 0), 0, 1)).astype(float)
        d = pd.DataFrame(dict(match_id=np.arange(n).astype(str), A="India", B=np.where(np.arange(n) % 3 == 0, "Nepal", "England"), y=y, home=home,
                              series=(np.arange(n) // 3).astype(str), f_pre=s(z + noise), f_pre_shock=s(z + noise), elo_A=s(z - noise),
                              t1_full=True, t1=250 + rng.normal(0, true, n)))
        for tag, sd in (("", said), ("_shock", fixed)):
            d["x_t1" + tag] = 250.0 + bias
            for q, v in Q.items():
                d[q + tag] = 250 + bias + v * sd
        return d

    def run_tests(self, d, n_new=600):
        return oe.tests(d, np.arange(len(d)) < n_new, n_boot=800)

    def test_a_range_too_narrow_and_mended(self):
        out = self.run_tests(self.frame())
        r = out["rules"]
        self.assertTrue(r["R1 the range is too narrow"])
        self.assertTrue(r["R2 held-out shocks mend it"], r)
        self.assertEqual(out["matches"]["new"], dict(odis=600, first_innings=600, associate=200, home=300))
        self.assertAlmostEqual(out["coverage"]["in_90"]["new, shock"]["mean"], 0.9, delta=0.03)
        self.assertAlmostEqual(out["coverage"]["in_50"]["new, shock"]["mean"], 0.5, delta=0.05)
        self.assertAlmostEqual(out["coverage"]["in_90"]["new, base"]["mean"], 0.59, delta=0.05)     # 1.645 x 30 / 60 either side
        self.assertLess(out["interval_score"]["new"]["shock_minus_base"]["hi"], 0)
        self.assertEqual(out["shock_minus_base"]["both"]["mean"], 0.0)
        self.assertFalse(r["R3 confirmed"] or r["R4 confirmed"] or r["R5 confirmed"])

    def test_each_part_of_the_rule_can_fail_it(self):
        fine = self.run_tests(self.frame(said=60.0))["rules"]                       # no fault to mend
        self.assertEqual((fine["R1 the range is too narrow"], fine["R2 held-out shocks mend it"]), (False, False))
        wide = self.run_tests(self.frame(fixed=150.0))["rules"]                     # shocks far too wide
        self.assertEqual((wide["R2 parts"]["a"], wide["R2 parts"]["b"], wide["R2 parts"]["d"]), (True, False, False))
        d = self.frame()
        d["f_pre_shock"] = np.where(d["y"] == 1, d["f_pre"] * 0.97, 1 - (1 - d["f_pre"]) * 0.97)     # a little worse on every match
        worse = self.run_tests(d)
        self.assertGreater(worse["shock_minus_base"]["both"]["mean"], 0.02)
        self.assertEqual((worse["rules"]["R2 parts"]["c"], worse["rules"]["R2 held-out shocks mend it"]), (False, False))

    def test_the_fault_has_to_be_in_the_new_innings(self):
        d = self.frame(said=60.0)
        for q, v in Q.items():
            d.loc[600:, q] = 250 + v * 20                                           # only the first run's range is too narrow
        out = self.run_tests(d)
        self.assertLess(out["coverage"]["in_90"]["first run, base"]["hi"], 0.6)
        self.assertFalse(out["rules"]["R1 the range is too narrow"])

    def test_short_innings_do_not_count(self):
        d = self.frame()
        d.loc[:299, "t1_full"] = False
        d.loc[:299, "t1"] = 5000.0
        out = self.run_tests(d)
        self.assertEqual(out["coverage"]["in_90"]["new, base"]["n"], 300)
        self.assertAlmostEqual(out["R5_first_innings_minus_actual"]["new"]["mean"], 0.0, delta=10)

    def test_the_leads_look_at_the_right_matches(self):
        d = self.frame(blend_helps=True)
        full = d["B"] == "England"
        d.loc[full, "elo_A"] = 0.5 - 0.45 * (2 * d.loc[full, "y"] - 1)              # Elo is hopeless between full members
        out = self.run_tests(d)
        self.assertTrue(out["rules"]["R3 confirmed"])
        self.assertEqual(out["R3_blend_minus_model_associates"]["new"]["n"], 200)
        self.assertGreater(out["R6"]["blend minus model"]["new"]["mean"], 0)
        home = self.run_tests(self.frame(home_bonus=0.2))
        self.assertTrue(home["rules"]["R4 confirmed"])
        self.assertEqual(home["R4_home_won_minus_quoted"]["new"]["n"], 300)
        self.assertAlmostEqual(home["R4_home_won_minus_quoted"]["new"]["mean"], 0.2, delta=0.06)
        low = self.run_tests(self.frame(bias=-20.0))
        self.assertTrue(low["rules"]["R5 confirmed"])
        self.assertFalse(self.run_tests(self.frame(bias=20.0))["rules"]["R5 confirmed"])       # the other side is no confirmation
        r = low["R5_first_innings_minus_actual"]["new"]
        self.assertLess(r["lo_wide"], r["lo"])
        self.assertGreater(r["hi_wide"], r["hi"])


@unittest.skipIf(oe is None, "model dependencies not installed")
class Pieces(unittest.TestCase):
    def test_interval_score(self):
        np.testing.assert_allclose(oe.interval_score([200, 200, 200], [300, 300, 300], [250, 190, 302]), [100, 300, 140])

    def test_whole_series_are_resampled(self):
        x = np.repeat([0.0, 1.0] * 10, 5)
        g = np.repeat(np.arange(20), 5)
        a, b = oe.mean_ci(x, None, 500), oe.mean_ci(x, g, 500)
        self.assertGreater(b["hi"] - b["lo"], 1.5 * (a["hi"] - a["lo"]))

    def test_the_base_shocks_read_four_years_or_since_2019(self):
        """An early fold's published recipe has no innings since 2019 to read; every later build is unchanged."""
        from types import SimpleNamespace
        from unittest import mock
        from models.intl import config
        from models.intl.backtest import folds
        try:
            from models.intl import ratings
        except ImportError:
            self.skipTest("numba not installed")
        f = pd.DataFrame({"date": pd.date_range("2012-01-01", "2026-12-01", freq="7D")})

        def first(pool_since):
            M = SimpleNamespace(fmt=SimpleNamespace(pool_since=pool_since), idx=None, lam=None, W=np.zeros((1, 2)))
            with mock.patch.object(ratings, "build_design", side_effect=lambda r, *a: (None, np.zeros((len(r), 1)))):
                r, eta, source = ratings.shock_rows(M, f)
            self.assertEqual(len(r), len(eta))
            return r["date"].min(), source
        for fold, since in (("h2019a", "2015-01-01"), ("f2022", "2018-07-01"), ("h2023a", "2019-01-01"), ("h2026b", "2019-01-01")):
            d, source = first(odi.formats(odi.VARIANT, fold)["odi"].pool_since)
            self.assertTrue(pd.Timestamp(since) <= d < pd.Timestamp(since) + pd.Timedelta(days=7), (fold, d))
            self.assertEqual(source, f"in-sample since {since[:4]}")
        for fmt in config.FORMATS.values():
            self.assertEqual(first(fmt.pool_since)[1], "in-sample since 2019")
        self.assertEqual(len(folds.EARLY), 8)

    def test_the_shock_sizes_come_from_the_first_run(self):
        from unittest import mock
        from models.intl.backtest import folds
        from models.intl.uncertainty import sizing
        seen = {}

        def fake(variant, fold, mode, base, fold_list):
            seen.update(fold=fold, folds=[f for f in fold_list if f != fold])
            return {"S": {a: np.eye(2) for a in sizing.AXES}, "folds": seen["folds"], "matches": 1}
        with mock.patch.object(sizing, "fold_sizes", side_effect=fake), mock.patch.object(odi.Path, "exists", return_value=True):
            odi.held_out_shocks("f2020")
        self.assertEqual(seen["folds"], folds.STANDARD)
        self.assertTrue(set(folds.EARLY).isdisjoint(seen["folds"]))


if __name__ == "__main__":
    unittest.main()
