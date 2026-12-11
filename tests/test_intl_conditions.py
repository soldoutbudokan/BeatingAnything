"""Estimators of models/intl/conditions on synthetic data."""
import unittest

import numpy as np
import pandas as pd

from models.intl.conditions import overs, shocks, tables


def km_slow(t, ev):
    """Reference Kaplan-Meier, as in models/intl/prep.py."""
    grid = np.arange(0, overs.NOM + 1)
    S = np.ones(len(grid))
    s = 1.0
    for k in grid[1:]:
        at = (t >= k).sum()
        if at > 0:
            s *= 1 - (ev & (t == k)).sum() / at
        S[k] = s
    return S


def synth_tests(n=400, seed=0):
    rng = np.random.default_rng(seed)
    A = rng.choice([450, 420, 360, 270], size=n, p=[0.5, 0.3, 0.15, 0.05])     # overs available
    N = rng.integers(150, 500, size=n)                                            # overs a result needs
    T = np.minimum(A, N)
    return pd.DataFrame({"T": np.clip(T, 1, 450), "draw": N > A, "country": rng.choice(["X", "Y"], size=n),
                         "ground": rng.choice(["g1", "g2", "g3"], size=n), "month": rng.integers(1, 13, size=n),
                         "year": rng.integers(2010, 2020, size=n)})


class TestOvers(unittest.TestCase):
    def test_km_matches_reference(self):
        d = synth_tests()
        np.testing.assert_allclose(overs.km(d["T"], d["draw"]), km_slow(d["T"].to_numpy(), d["draw"].to_numpy()), atol=1e-12)

    def test_km_recovers_truth(self):
        d = synth_tests(n=20000, seed=1)
        S = overs.km(d["T"], d["draw"])
        self.assertAlmostEqual(1 - S[300], 0.05, delta=0.01)     # P(A <= 300) = P(A = 270)
        self.assertAlmostEqual(1 - S[400], 0.20, delta=0.015)

    def test_shrink_and_unseen_group(self):
        d = synth_tests()
        te = pd.DataFrame({"T": [400], "draw": [False], "country": ["Z"], "ground": ["new"], "month": [1]})
        S = overs.predict_curves(d, te, ["country", "ground"], [40.0, 40.0])
        np.testing.assert_allclose(S[0], overs.km(d["T"], d["draw"]))
        a = overs.shrink(np.zeros(3), 10.0, np.ones(3), 10.0)
        np.testing.assert_allclose(a, 0.5)
        np.testing.assert_allclose(overs.shrink(np.zeros(3), 10.0, np.ones(3), np.inf), 1.0)

    def test_pmf_and_loglik(self):
        d = synth_tests()
        S = np.tile(overs.km(d["T"], d["draw"]), (3, 1))
        np.testing.assert_allclose(overs.pmf(overs.floor(S)).sum(axis=1), 1.0)
        ll = overs.loglik(S, np.array([420, 420, 1]), np.array([True, False, False]))
        self.assertTrue(np.all(ll <= 0))
        self.assertAlmostEqual(ll[2], 0.0, places=6)             # every match lasts at least 1 over

    def test_draw_prob_limits(self):
        S = np.tile(overs.km(*synth_tests()[["T", "draw"]].T.to_numpy()), (1, 1))
        never = np.zeros((1, overs.NOM + 1))                    # a result always within 0 overs
        always = np.ones((1, overs.NOM + 1))                    # a result never in time
        self.assertLess(overs.draw_prob(S, never)[0], 1e-3)
        self.assertGreater(overs.draw_prob(S, always)[0], 0.999)

    def test_tilt(self):
        S = np.tile(np.linspace(1, 0.2, overs.NOM + 1), (2, 1))
        np.testing.assert_allclose(overs.tilt(S, [0.0, 0.0], 0.7), S)
        self.assertTrue(np.all(overs.tilt(S, [1.0, 1.0], 0.5)[:, 1:] <= S[:, 1:]))

    def test_rain_index_shrinkage(self):
        o = pd.DataFrame({"date": pd.to_datetime(["2015-01-01"] * 200), "country": "X", "ground": "g", "month": 1,
                          "hit": [1.0] * 100 + [0.0] * 100})
        f = overs.rain_index(o, pd.Timestamp("2016-01-01"), k=5.0)
        self.assertAlmostEqual(f("X", "g", 1), 0.5, places=6)
        self.assertAlmostEqual(f("Q", "nowhere", 7), 0.5, places=6)   # unseen: pooled
        f0 = overs.rain_index(o, pd.Timestamp("2014-01-01"))           # nothing before the cut-off
        self.assertTrue(np.isnan(f0("X", "g", 1)))


def synth_innings(n_matches=3000, seed=0, S=None):
    rng = np.random.default_rng(seed)
    S = S or {"match": np.diag([0.10, 0.12]) ** 2, "side": np.diag([0.08, 0.20]) ** 2, "inn": np.diag([0.17, 0.05]) ** 2}
    G0 = np.array([[1.2, 0.3], [0.05, 0.08]])
    rows = []
    for m in range(n_matches):
        zm = rng.multivariate_normal([0, 0], S["match"])
        zs = {t: rng.multivariate_normal([0, 0], S["side"]) for t in "AB"}
        for i, t in enumerate("ABAB"):
            n = float(rng.integers(150, 500))
            z = zm + zs[t] + rng.multivariate_normal([0, 0], S["inn"])
            V = n * np.array([[1.5, 0.02], [0.02, 0.03]])
            r = n * G0 @ z + rng.multivariate_normal([0, 0], V)
            rows.append({"match_id": str(m), "inn": i + 1, "t": t, "n": n, "rr": r[0], "rw": r[1], "vr": V[0, 0], "vw": V[1, 1],
                         "vrw": V[0, 1], "g_rr": n * G0[0, 0], "g_rw": n * G0[0, 1], "g_wr": n * G0[1, 0], "g_ww": n * G0[1, 1],
                         "country": "X" if m % 2 else "Y", "venue": "v", "fold": f"f{m % 4}"})
    return pd.DataFrame(rows), S


class TestShocks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.g, cls.S = synth_innings()

    def test_sizes_recovered(self):
        est = shocks.sizes(shocks.moments(self.g))
        for c in ("match", "side", "inn"):
            np.testing.assert_allclose(np.sqrt(np.diag(est[c])), np.sqrt(np.diag(self.S[c])), rtol=0.25, atol=0.02, err_msg=c)

    def test_match_ll_is_gaussian(self):
        from scipy.stats import multivariate_normal
        b = shocks.match_blocks(self.g[self.g["match_id"] == "7"])[0]
        C = b["V"] + shocks.shock_cov(b, self.S)
        self.assertAlmostEqual(shocks.match_ll(b, self.S), multivariate_normal(np.zeros(len(b["r"])), C).logpdf(b["r"]), places=6)

    def test_true_sizes_beat_none(self):
        blocks = shocks.match_blocks(self.g[self.g["match_id"].astype(int) < 300])
        zero = {c: np.zeros((2, 2)) for c in self.S}
        self.assertGreater(sum(shocks.match_ll(b, self.S) for b in blocks), sum(shocks.match_ll(b, zero) for b in blocks))

    def test_shrink_sizes(self):
        a = {c: np.eye(2) for c in self.S}
        b = {c: np.zeros((2, 2)) for c in self.S}
        np.testing.assert_allclose(shocks.shrink_sizes(a, 10, b, 10)["match"], 0.5 * np.eye(2))
        np.testing.assert_allclose(shocks.shrink_sizes(a, 10, b, np.inf)["match"], 0.0)

    def test_standardised_near_normal_under_null(self):
        blocks = shocks.match_blocks(self.g[self.g["match_id"].astype(int) < 1000])
        um, ui = shocks.standardised(blocks, self.S)
        sk, ku = shocks.skew_kurt(ui)
        self.assertTrue(np.all(np.abs(sk) < 0.2) and np.all(np.abs(ku) < 0.4))
        self.assertTrue(np.all(np.abs(um.std(0) - 1) < 0.1))


class TestTables(unittest.TestCase):
    def test_climatology_no_lookahead(self):
        dates = pd.date_range("2000-01-01", "2002-12-31")
        daily = pd.DataFrame({"point": "p", "date": dates, "rain_mm": np.where(dates.year == 2002, 10.0, 0.0), "rain_h": 0.0})
        c = tables.climatology(daily, before="2002-01-01")
        self.assertEqual(c["rain_mm"].max(), 0.0)
        self.assertEqual(int(c["years"].iloc[0]), 2)
        c2 = tables.climatology(daily)
        self.assertAlmostEqual(c2.loc[c2["month"] == 1, "wet_share"].iloc[0], 1 / 3)

    def test_chol(self):
        S = np.array([[0.01, 0.004], [0.004, 0.009]])
        L = np.array(tables.chol(S))
        np.testing.assert_allclose(L @ L.T, S, atol=1e-4)


if __name__ == "__main__":
    unittest.main()
