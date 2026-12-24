"""The ball model's priors (models/intl/priors.py): the fitter, its curvature, and the sizing against exact algebra and known answers."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from models.intl import config
from models.intl.backtest import odi, variants

try:
    import numba
    import scipy.sparse as sp
    from models.intl import final_fit, priors
    from models.intl.fit import Design, RWFitter, make_fitter
except ImportError:   # numba is not in the locked test requirements
    priors = None

LAM = dict(l0=1.0, cs=3.0, rw=20.0, bat=10.0, ri=15.0, bat_wkt_mult=1.0)
RATES = np.array([.02, .01, .015, .02, .004, .70, .15, .03, .008, .06, .01])     # wide ... six, a dot ball sixth


# %% made-up deliveries
def design(**labels):
    D = Design()
    for name, (n, key) in labels.items():
        D.add(name, n if isinstance(n, list) else [str(i) for i in range(n)], key)
    return D


def matrix(D, cols):
    n = len(cols[0])
    i, j = np.tile(np.arange(n), len(cols)), np.concatenate([np.where(c < 0, -1, c + o) for c, (o, _, _) in zip(cols, D.blocks.values())])
    return sp.csr_matrix((np.ones((j >= 0).sum(), np.float32), (i[j >= 0], j[j >= 0])), shape=(n, D.p))     # -1: no row of that block


def draw(X, W, rng):
    e = X @ W
    q = np.exp(np.column_stack([e, np.zeros(len(e))]))
    q = (q / q.sum(1, keepdims=True)).cumsum(1)
    return np.array(priors.FREE + [priors.REF])[(q > rng.random((len(e), 1))).argmax(1)]


@unittest.skipIf(priors is None, "numba / scipy not installed")
class OneThread(unittest.TestCase):
    """Problems this small spend their time handing work to threads."""

    @classmethod
    def setUpClass(cls):
        cls.threads = numba.get_num_threads()
        numba.set_num_threads(1)

    @classmethod
    def tearDownClass(cls):
        numba.set_num_threads(cls.threads)


# %% exact algebra
class Small(OneThread):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        K, rng, n = priors.KM, np.random.default_rng(1), 1200
        D = design(io=(2, "l0"), bat=(6, "bat"), re_inn=(12, "ri"), cs=(["x|1", "x|2", "x|3", "y|1", "y|2"], "cs"))
        X = matrix(D, [rng.integers(0, 2, n), rng.integers(0, 6, n), np.arange(n) * 12 // n, rng.integers(0, 5, n)])
        A = rng.normal(size=(K, K))
        cov = 0.05 * (A @ A.T / K + np.eye(K))
        cls.y, cls.w = rng.choice(11, n, p=RATES / RATES.sum()), np.repeat(rng.uniform(0.2, 1, 12), n // 12)
        cls.D, cls.X, cls.cov = D, X, cov
        cls.f = priors.PriorFitter(X, cls.y, cls.w, D, LAM, {"ridge_bat": cov, "walk_cs": cov / 4, "ridge_re_inn": cov / 2})
        cls.f.solve(None, 400, 1e-12)
        cls.C = priors.Curvature(cls.f, cls.f.W)
        cls.H = np.stack([cls.C.times(e.reshape(D.p, K)).ravel() for e in np.eye(D.p * K)])
        cls.V = np.linalg.inv(cls.H)
        P, x = cls.C.P, X.toarray().astype(float)              # what pulls on the fit: every delivery and every prior row, as noisy as at full weight
        M = np.einsum("i,ia,ib,ikl->akbl", cls.w ** 2, x, x, P[:, :, None] * np.eye(K) - P[:, :, None] * P[:, None]).reshape(D.p * K, D.p * K)
        for q in cls.f.parts:
            A = np.stack([q.of(e[:, None])[:, 0] for e in np.eye(D.p)], 1)
            M += np.kron(A.T @ (q.s ** 2 * A), q.prec)
        cls.E = cls.V @ M @ cls.V                              # the errors' covariance

    def block(self, i, j):
        K = priors.KM
        return self.V[i * K:(i + 1) * K, j * K:(j + 1) * K]

    def test_without_sizes_it_is_the_ridge_fitter(self):
        lam = {**LAM, "wkt_bat": 2.0, "ext_re_inn": 4.0, "wkt_walk_cs": 3.0}
        W = np.random.default_rng(2).normal(size=(self.D.p, priors.KM)) * 0.3
        a, b = (F(self.X, self.y, np.ones(len(self.y)), self.D, lam).fg(W.ravel()) for F in (RWFitter, priors.PriorFitter))     # none is old
        self.assertAlmostEqual(a[0], b[0], places=6)
        np.testing.assert_allclose(a[1], b[1], atol=1e-8)

    def test_curvature_is_the_slope_of_the_gradient(self):
        d = np.random.default_rng(2).normal(size=self.f.W.shape)
        g0 = self.f.fg(self.f.W.ravel())[1].copy()
        self.assertLess(np.abs(g0).max(), 1e-3)            # the fit is at its optimum
        g1 = self.f.fg((self.f.W + 1e-5 * d).ravel())[1]
        np.testing.assert_allclose((g1 - g0) / 1e-5, self.C.times(d).ravel(), atol=2e-2, rtol=1e-3)
        np.testing.assert_allclose(self.H, self.H.T, atol=1e-8)

    def test_each_rows_own_curvature(self):
        B, K = self.f.row_curves(self.f.W), priors.KM
        for j in (0, 3, 9, 20, 22, 24):
            np.testing.assert_allclose(B[j], self.H[j * K:(j + 1) * K, j * K:(j + 1) * K], atol=1e-8)
        np.testing.assert_allclose(self.f.hessian_diag().ravel(), np.diag(self.H), atol=1e-8)

    def test_the_solver_inverts_it_from_any_start(self):
        B = np.ones(self.f.W.shape)
        exact = self.V @ B.ravel()
        for x0 in (None, np.full(B.shape, 0.3)):
            x, k = self.C.solve(B, x0, tol=1e-8, most=500)
            np.testing.assert_allclose(x.ravel(), exact, rtol=1e-5, atol=1e-8)
        self.assertEqual(self.C.solve(B, x, tol=1e-3)[1], 0)       # nothing left to do

    def test_the_coordinates_belong_together(self):
        """C z, C' g, the z of a W and C C' r are four uses of one C, whether a row is solved with others or by itself."""
        z, r = np.random.default_rng(4).normal(size=(2, *self.f.W.shape))
        for most in (0, 5, 100):
            S = priors.Scales(self.f, self.f.W, most)
            self.assertEqual(len(S.ix), min(most, self.f.p))
            np.testing.assert_allclose(S.out(S.pull(r)), S.near(r), atol=1e-5)
            np.testing.assert_allclose(S.into(S.out(z)), z, atol=1e-5)
            self.assertAlmostEqual(float((S.out(z) * r).sum()), float((z * S.pull(r)).sum()), places=4)

    def test_rows_that_share_their_deliveries_are_solved_together(self):
        """Six blocks that all deliveries have, almost free of a prior: what they say can be moved from one to another at next to no cost, and a
        solver that knows each row by itself takes a long time to find out how much."""
        rng, n = np.random.default_rng(5), 4000
        D = design(io=(2, "l0"), **{f"b{k}": (12, "l0") for k in range(5)}, cs=(["x|1"], "cs"))
        X = matrix(D, [rng.integers(0, 2, n)] + [np.minimum(rng.geometric(0.3, n), 12) - 1 for _ in range(5)] + [np.zeros(n, int)])
        f = priors.PriorFitter(X, rng.choice(11, n, p=RATES / RATES.sum()), np.ones(n), D, {**LAM, "l0": 0.1})
        B, C = rng.normal(size=(D.p, priors.KM)), priors.Curvature(f, np.zeros((D.p, priors.KM)))
        x, k = C.solve(B, tol=1e-3, most=2000)
        C.scales = priors.Scales(f, np.zeros((D.p, priors.KM)), 0)
        self.assertLess(3 * k, C.solve(B, tol=1e-3, most=2000)[1])
        np.testing.assert_allclose(C.times(x), B, atol=0.05)
        quick = f.solve(None, 500, 1e-8)
        with mock.patch.object(priors, "SHARED", 0):
            slow = f.solve(None, 500, 1e-8)
        self.assertLess(2 * quick.nit, slow.nit)
        self.assertAlmostEqual(quick.fun, slow.fun, places=2)

    def test_a_walk_with_small_steps_is_solved_as_a_whole(self):
        """Each level of such a walk is as good as settled by its neighbours, but the chain is not: it belongs with the shared rows."""
        K, o = priors.KM, self.D.blocks["cs"][0]
        f = priors.PriorFitter(self.X, self.y, self.w, self.D, LAM, {"ridge_bat": self.cov, "walk_cs": 4e-6 * np.eye(K), "ridge_re_inn": self.cov / 2})
        W, few = np.zeros((self.D.p, K)), 7
        self.assertEqual(priors.Scales(f, W, few).ix.tolist(), [0, 1, *range(o, o + 5)])      # the two levels of the state, and both walks
        C, B, off = priors.Curvature(f, W), np.random.default_rng(5).normal(size=W.shape), {}
        exact = np.linalg.solve(np.stack([C.times(np.eye(W.size)[i].reshape(W.shape)).ravel() for i in range(W.size)]), B.ravel()).reshape(W.shape)
        for n in (0, few):
            C.scales = priors.Scales(f, W, n)
            x, _ = C.solve(B, tol=1e-9, most=20)
            off[n] = np.abs(x - exact)[o:].max() / np.abs(exact)[o:].max()
        self.assertLess(off[few], 0.02)
        self.assertGreater(off[0], 5 * off[few])

    def test_many_deliveries_do_not_round_the_shared_rows_away(self):
        """Blocks whose rows all add up to the same one, with next to no prior: summed in single precision, over this many deliveries their
        overlaps are no longer those of any set of deliveries, and the matrix has no factor."""
        rng, n = np.random.default_rng(8), 600_000
        D = design(**{f"b{k}": (4, "l0") for k in range(4)}, cs=(["x|1"], "cs"))
        X = matrix(D, [rng.integers(0, 4, n) for _ in range(4)] + [np.zeros(n, int)])
        f = priors.PriorFitter(X, rng.choice(11, n, p=RATES / RATES.sum()), 0.5 ** np.linspace(0, 6, n), D, {**LAM, "l0": 1e-4})
        r = rng.normal(size=(D.p, priors.KM))
        S, C = priors.Scales(f, np.zeros((D.p, priors.KM))), priors.Curvature(f, np.zeros((D.p, priors.KM)))
        self.assertEqual(len(S.ix), D.p)
        self.assertTrue(np.isfinite(S.near(r)).all())
        self.assertLess(C.solve(r, tol=1e-2, most=200)[1], 40)

    def test_threads_do_not_change_the_answer(self):
        G, one = np.random.default_rng(6).normal(size=(self.f.n, priors.KM)), {}
        for k in (1, 3):
            numba.set_num_threads(min(k, self.threads))
            one[k] = self.f.pull(G).copy(), self.f.row_curves(self.f.W).copy(), priors.Scales(self.f, self.f.W).near(self.f.W)
        numba.set_num_threads(1)
        np.testing.assert_allclose(one[1][0], self.X.T @ G, atol=1e-10)
        for a, b in zip(one[1], one[3]):
            np.testing.assert_allclose(a, b, rtol=1e-5, atol=1e-6)

    def test_the_solver_goes_on_until_every_part_is_right(self):
        """A right-hand side that is large on the innings: the first few steps bring the whole residual down, not that of the other parts."""
        big = np.isin(np.arange(self.D.p), self.f.rows(["re_inn"]))
        B = np.random.default_rng(3).normal(size=self.f.W.shape) * np.where(big, 100.0, 1.0)[:, None]
        d = np.einsum("jaa->ja", self.C.scales.inv)
        far = lambda x: np.max([np.sqrt(((B - self.C.times(x)) ** 2 * d)[q.ix].sum(0) / (B ** 2 * d)[q.ix].sum(0)) for q in self.f.parts])
        x, k = self.C.solve(B, tol=0.02, most=500)
        self.assertLess(far(x), 0.0201)
        only, k2 = self.C.solve(B, tol=0.02, most=500, need=np.array([q.name == "ridge_re_inn" for q in self.f.parts]))
        self.assertLess(k2, k)
        self.assertGreater(far(only), 0.05)

    def test_the_gain_is_prior_minus_posterior(self):
        R, _ = priors.gains(self.f, self.f.W, 200, 5)
        for q, (r, se, _) in zip(self.f.parts, R):
            exact = np.zeros((priors.KM, priors.KM))
            for k, i in enumerate(q.ix):
                b = self.block(i, i)
                if q.prev is not None:
                    j = q.prev[k]
                    b = b + self.block(j, j) - self.block(i, j) - self.block(j, i)
                exact += q.s[k] * (q.cov - q.s[k] * b) / q.s.sum()
            miss = (r - np.diag(exact) / np.diag(q.cov)) / se
            self.assertLess(np.abs(miss).max(), 4.0, q.name)
            self.assertLess(se.max(), 0.08, q.name)
        # what is known of the rows by themselves takes most of the noise away, and nothing else
        need = np.array([q.name == "ridge_bat" for q in self.f.parts])
        i = need.argmax()
        paired, _ = priors.gains(self.f, self.f.W, 200, 5, need, self.f.row_curves(self.f.W, prior=False))
        q, (r, se, held) = self.f.parts[i], paired[i]
        exact = np.mean([(q.cov - q.s[k] * self.block(j, j)).diagonal() * q.s[k] / q.s.mean() for k, j in enumerate(q.ix)], 0) / np.diag(q.cov)
        self.assertLess(np.abs((r - exact) / se).max(), 4.0)
        self.assertLess((se / R[i][1]).max(), 0.9)                             # 12 innings, 6 men: they share most deliveries
        self.assertTrue((held > r).all())                                      # the other rows take their share

    def test_the_open_share_is_measured_once_and_kept(self):
        """The first round probes; the next go by its ratio to what can be worked out, and a second measurement counts by how sure it is."""
        f, H, seen = self.f, self.f.row_curves(self.f.W, prior=False), {}
        need = np.array([q.name in ("ridge_bat", "ridge_re_inn") for q in f.parts])
        first, its = priors.shares(f, f.W, H, need, seen, 40, 5)
        plain, _ = priors.gains(f, f.W, 40, 5, need, H)
        self.assertEqual(set(seen), {"ridge_bat", "ridge_re_inn"})
        self.assertGreater(its, 0)
        later, none = priors.shares(f, f.W, H * 1.5, need, dict(seen), 0, 0)
        self.assertEqual(none, 0)
        for q, (a, r), (m, se, held), (c, r2), n in zip(f.parts, first, plain, later, need):
            if not n:
                self.assertFalse(a.any())
                continue
            np.testing.assert_allclose(seen[q.name], (m / held, se / held), rtol=1e-9)
            np.testing.assert_allclose(r, priors.left_open(m / held, se / held))
            np.testing.assert_allclose(a, r * held)
            self.assertTrue((c > a).all())                                     # more is known of the rows, and in the same proportion
            np.testing.assert_allclose(r2, r)
        old = {"ridge_bat": ([0.5] * priors.KM, [1e-3] * priors.KM)}
        priors.shares(f, f.W, H, need, old, 40, 5)
        r, se = np.array(old["ridge_bat"][0]), np.array(old["ridge_bat"][1])
        new, sn = np.array(seen["ridge_bat"][0]), np.array(seen["ridge_bat"][1])
        w = 1 / sn ** 2 / (1 / sn ** 2 + 1 / (1e-6 + priors.STALE ** 2))
        np.testing.assert_allclose(r, 0.5 + w * (new - 0.5))
        self.assertTrue((se < sn).all())

    def test_what_the_data_take_away_when_the_rest_is_known(self):
        """`alone` against dense algebra, for rows by themselves and for men who change: three years, one and four, some with years off between them."""
        K, rng, played = priors.KM, np.random.default_rng(3), {"a": (1, 2, 5), "b": (3,), "c": (1, 2, 3, 6)}
        D = design(io=(1, "l0"), bat=(list(played), "bat"), bat_was=([f"{m}|{y:02d}" for m, ys in played.items() for y in ys], "bat"))
        A, H = rng.normal(size=(K, K)), rng.normal(size=(D.p, K, 2 * K))
        cov, H = 0.05 * (A @ A.T / K + np.eye(K)), H @ H.transpose(0, 2, 1) * rng.uniform(1, 20, (D.p, 1, 1))
        man = np.concatenate([[m] * len(ys) for m, ys in enumerate(played.values())])
        for q in (priors.Careers(D.blocks, "bat_was", 5.0, rng.uniform(0.2, 1, D.p), cov), priors.Part("ridge_bat", np.arange(1, 4), None, rng.uniform(0.2, 1, (3, 1)), cov)):
            of = np.stack([q.of(e[:, None])[:, 0] for e in np.eye(D.p)], 1)[:, q.ix]        # (prior rows, rows)
            prec = np.kron(of.T @ (q.s * of), q.prec)
            for j in range(len(q.ix)):                                                      # what the data say of a year's level, or of a row
                m = np.zeros(len(q.ix))
                if isinstance(q, priors.Careers):
                    if j < q.n:
                        continue
                    m[man[j - q.n]] = 1.0
                m[j] = 1.0
                prec += np.kron(np.outer(m, m), H[q.ix[j]])
            u = np.kron(np.sqrt(q.s) * of, np.eye(K))
            V, E = u @ np.linalg.inv(prec) @ u.T, rng.choice((-1.0, 1.0), (2, len(q.ix), K))
            share, seen = q.alone(H, E)
            np.testing.assert_allclose(share, 1 - np.diag(V).reshape(-1, K) / np.diag(cov), atol=1e-9)
            np.testing.assert_allclose(seen, (E @ cov - (E.reshape(2, -1) @ V).reshape(E.shape)) * E / np.diag(cov), atol=1e-9)

    def test_a_spread_the_data_cannot_tell_from_none(self):
        """It comes out below a standard error, but not at nothing; one they can tell is left alone; and nothing known gives the usual one."""
        size = np.exp(priors.LV)
        got = lambda f: np.sqrt(priors.spreads(np.repeat(f(size)[:, None], priors.KM, 1)))
        self.assertTrue(((lambda s: (s > 0.015) & (s < 0.04))(got(lambda v: -0.5 * (v / 0.04 ** 2) ** 2))).all())         # none is likeliest; 0.04 is a standard error away
        np.testing.assert_allclose(got(lambda v: 0.0 * v), priors.USUAL, rtol=0.05)                                        # nothing is known
        for s in (0.02, 0.4):
            np.testing.assert_allclose(got(lambda v: -200 * (np.log(v) + s ** 2 / v)), s, rtol=0.03)                       # 400 rows known for sure

    def test_draws_of_the_error_are_as_wide_as_the_fit_misses_by(self):
        """Old deliveries pull less but are no noisier: the errors are smaller than the inverse curvature, which they have for covariance only when
        every delivery counts in full."""
        E = np.stack([e.ravel() for e in priors.errors(self.f, self.f.W, 1500, seed=3, tol=1e-4)])
        self.assertLess(np.abs(E.mean(0) / np.sqrt(np.diag(self.E) / len(E))).max(), 4.6)
        C, d = E.T @ E / len(E), np.sqrt(np.diag(self.E))
        miss = (C - self.E) / np.sqrt((np.outer(d ** 2, d ** 2) + self.E ** 2) / len(E))
        self.assertLess(abs(np.square(miss).mean() - 1), 0.15)
        self.assertLess(np.abs(miss).max(), 6.0)
        self.assertLess(np.trace(self.E), 0.95 * np.trace(self.V))

    def test_doubt_splits_the_error_as_a_day_is_drawn(self):
        """Two matches of two innings: what the sides of a match share, what is left of a side, and what is left of a man."""
        n, K = 1200, priors.KM
        f = pd.DataFrame({"date": pd.Timestamp("2020-01-01"), "match_id": np.arange(n) * 2 // n, "inn": 1 + np.arange(n) * 4 // n % 2,
                          "batter": np.asarray(self.X[:, 2:8].argmax(1)).ravel()})
        f["bat_team"], f["bowler"] = np.where(f["inn"] == 1, "X", "Y"), np.where(f["inn"] == 1, "v", "w")
        got = priors.doubt(self.f, f, draws=400, seed=4)
        keep = np.setdiff1d(np.arange(self.D.p), self.f.rows(["re_inn"]))
        x = np.stack([np.asarray(self.X[(f["match_id"] == m).to_numpy() & (f["inn"] == i).to_numpy()].mean(0)).ravel() for m in (0, 1) for i in (1, 2)])
        x[:, np.setdiff1d(np.arange(self.D.p), keep)] = 0.0
        cov = lambda a, b: np.einsum("i,j,iajb->ab", a, b, self.E.reshape(self.D.p, K, self.D.p, K))
        shared = sum(cov(x[2 * m], x[2 * m + 1]) + cov(x[2 * m + 1], x[2 * m]) for m in (0, 1)) / 4
        side = sum(cov(v, v) for v in x) / 4 - shared
        step = self.cov / 4                                 # a season on: the walk of cs (there is no walk of gs here)
        for k, want in (("match", shared + step), ("side", side)):
            np.testing.assert_allclose(np.diag(got[k]), np.diag(want), rtol=0.25, atol=0.1 * np.diag(shared + side).max())
        self.assertLess(np.abs(got["bowl"]).max(), 1e-12)   # one bowler an innings: nothing of his own
        self.assertGreater(np.trace(got["bat"]), 0.0)

    def test_what_is_not_known_of_men_who_change(self):
        """The doubt about a man in the matches to come, against dense algebra: his two halves as far as his years pin them down, and by then a
        part of the changing one is new."""
        K, rng, fade, n = priors.KM, np.random.default_rng(5), 3.0, 4000
        played = [f"{m:02d}|{y:02d}" for m in range(20) for y in (1, 2, 4) if (m + y) % 5]                 # some have missed a year or more
        year = np.array([int(x[3:]) for x in played])
        D = design(level=(["all"], "lv"), bat=([f"{m:02d}" for m in range(20)], "bat"), cs=(["x|1"], "cs"), bat_was=(played, "bat"))
        at = rng.integers(0, len(played), n)
        man = np.array([int(x[:2]) for x in played])[at]
        X, C = matrix(D, [np.zeros(n, int), man, np.zeros(n, int), at]), 0.04 * np.eye(K)
        f = priors.PriorFitter(X, rng.choice(11, n, p=RATES / RATES.sum()), np.ones(n), D, {**LAM, "lv": 1.0, "cs": 1e4, "fade": fade}, {"ridge_bat": C})
        f.solve(None, 400, 1e-12)
        g = pd.DataFrame({"date": pd.Timestamp("2020-01-01"), "match_id": np.arange(n) % 40, "inn": np.arange(n) % 80 // 40, "batter": man, "bowler": 0})
        g["bat_team"] = np.where(g["inn"] == 0, "A", "B")
        got = priors.doubt(f, g, draws=300, seed=1)["bat"]
        to, left = f.X.toarray().astype(float), np.zeros(20)
        o = D.blocks["bat_was"][0]
        to[:, o:] = 0.0
        for m in range(20):                                                                                # each man's own row, and what is left of his last year
            i = min(i for i, x in enumerate(played) if int(x[:2]) == m)
            left[m] = np.exp(-(year[i] - 0.25) / fade)
            to[man == m, o + i] = left[m]
        k = priors.NAMES.index("r1")
        P = f.probs(f.W)[:, k]
        q = f.parts[1]
        A = np.zeros((len(q.ix), D.p))
        for i in range(D.p):
            A[:, i] = q.of(np.eye(D.p)[:, [i]])[:, 0]
        prec = f.X.toarray().T @ (f.X.toarray() * (P * (1 - P))[:, None]) + A.T @ (q.s * A) / 0.04 + np.diag(np.r_[1.0, np.zeros(20), 1e4, np.zeros(len(played))])
        V = to @ np.linalg.inv(prec) @ to.T                                                                # of every pair of deliveries' errors, by themselves in r1
        inn = np.arange(n) % 80
        own, w = 0.0, 0.0
        for j in range(80):
            i = np.flatnonzero(inn == j)
            for m in np.unique(man[i]):
                a = np.where(man[i] == m, 1 / (man[i] == m).sum(), 0.0) - 1 / len(i)
                own, w = own + (man[i] == m).sum() * a @ V[np.ix_(i, i)] @ a, w + (man[i] == m).sum()
        new = 0.04 * (1 - left[man] ** 2).mean()
        self.assertAlmostEqual(got[k, k] / (own / w + new), 1.0, delta=0.1)
        self.assertGreater(new, 0.2 * got[k, k])                                                           # the part that is new is no small part

    def test_a_row_alone_in_the_design_is_pinned_down_as_informed_says(self):
        D = design(io=(1, "l0"), bat=(3, "bat"), cs=(["x|1"], "cs"))
        X = matrix(D, [np.zeros(600, int), np.arange(600) % 3, np.zeros(600, int)])
        f = priors.PriorFitter(X, self.y[:600], np.ones(600), D, {**LAM, "l0": 1e9, "cs": 1e9}, {"ridge_bat": self.cov})
        f.solve(None, 300, 1e-11)
        k = next(k for k, q in enumerate(f.parts) if q.name == "ridge_bat")
        q, H = f.parts[k], f.row_curves(f.W, prior=False)
        R = priors.gains(f, f.W, 400, 5, H=H)[0][k]
        I = priors.informed(q, H, R[0] / R[2])
        C = priors.Curvature(f, f.W)
        e = np.zeros(f.W.shape)
        e[q.ix[1], 4] = 1.0
        x, _ = C.solve(e, tol=1e-9, most=400)
        np.testing.assert_allclose(np.linalg.inv(I[1] + q.prec)[:, 4], x[q.ix[1]], atol=0.004)
        L, Li = priors.root(q.cov), priors.root(q.cov, -0.5)
        np.testing.assert_allclose(L @ L, q.cov, atol=1e-10)
        np.testing.assert_allclose(L @ Li, np.eye(priors.KM), atol=1e-8)

    def test_the_likelihood_of_the_rows_and_its_slope(self):
        """`fitted` against the normal distribution it stands for, and the sums `resize` steps by against the slope of its likelihood."""
        rng, K = np.random.default_rng(8), priors.KM
        A = rng.normal(size=(40, K, 14))
        I, s = A @ A.transpose(0, 2, 1) * 3, rng.uniform(0.3, 1, 40)
        x = rng.normal(size=(40, K)) * 0.4
        B = np.einsum("jab,jb->ja", I, x)

        def exact(C):
            T = C + np.linalg.inv(I)
            return -0.5 * float(s @ (np.linalg.slogdet(T)[1] + np.einsum("ja,jab,jb->j", x, np.linalg.inv(T), x)))
        C2 = self.cov * 0.5 + 0.02 * np.eye(K)
        self.assertAlmostEqual(priors.fitted(I, B, s, self.cov)[0] - priors.fitted(I, B, s, C2)[0], exact(self.cov) - exact(C2), places=7)
        ll, S, R, V = priors.fitted(I, B, s, self.cov)
        P, h = np.linalg.inv(self.cov), 1e-6
        for a, b in ((0, 0), (3, 5)):
            E = np.zeros((K, K))
            E[a, b] = E[b, a] = h
            slope = (priors.fitted(I, B, s, self.cov + E)[0] - priors.fitted(I, B, s, self.cov - E)[0]) / (2 * h)
            self.assertAlmostEqual(slope, 0.5 * float(np.trace(P @ (S - R) @ P @ E)) / h, delta=1e-3 * max(1, abs(slope)))


    def test_what_the_deliveries_say_of_a_walk_leaves_the_swings_open(self):
        """`evidence` against dense algebra: the swings are averaged out, the other rows held, and an old delivery counts in full."""
        f, W = self.f, self.f.W
        rows, R = f.rows(["cs"]), f.rows(["re_inn"])
        X, Z, P = (self.X[:, i].toarray().astype(float) for i in (rows, R)), None, f.probs(W)
        X, Z = X
        q = next(q for q in f.parts if q.name == "ridge_re_inn")
        for k, (J, b) in enumerate(priors.evidence(f, W, rows)):
            d, y = P[:, k] * (1 - P[:, k]), self.y == priors.FREE[k]
            z = (y - P[:, k]) / d + X @ W[rows, k] + Z @ W[R, k]                 # each delivery's own value, seen with variance 1 / d
            V = np.linalg.inv(np.diag(1 / d) + Z @ Z.T * q.cov[k, k])
            np.testing.assert_allclose(J, X.T @ V @ X, rtol=1e-6, atol=1e-6)
            np.testing.assert_allclose(b, X.T @ V @ z, rtol=1e-6, atol=1e-6)

    def test_what_the_deliveries_say_of_a_man_s_years_in_all_outcomes_together(self):
        """`across` against dense algebra: matches, innings, stages and spells whose swings move together across the outcomes, all averaged out
        at once; some deliveries lie outside every match; the fit has not come to rest, so the swings pull too."""
        K, rng, n = priors.KM, np.random.default_rng(3), 480
        D = design(io=(2, "l0"), bat=(4, "bat"), rows=(9, "bat"), re_match=(4, "rm"), re_inn=(8, "ri"), re_short=(16, "rsh"), re_spell=(30, "rsp"), cs=(["x|1"], "cs"))
        inside, m = np.arange(n) < 460, np.arange(n) // 115
        col = lambda v: np.where(inside, v, -1)
        X = matrix(D, [rng.integers(0, 2, n), rng.integers(0, 4, n), rng.integers(-1, 9, n), col(m), col(np.arange(n) // 58), col(np.minimum(np.arange(n) // 29, 15)),
                       col(np.minimum(m * 7 + rng.integers(0, 8, n), 29)), np.zeros(n, int)])
        near = lambda by: by * (lambda A: A @ A.T / K + 0.3 * np.ones((K, K)) + 0.1 * np.eye(K))(rng.normal(size=(K, K)))
        cov = {"ridge_re_match": near(0.05), "ridge_re_inn": near(0.03), "ridge_re_short": near(0.1), "ridge_re_spell": near(0.08)}
        lam = {**LAM, "rm": 1.0, "rsh": 1.0, "rsp": 1.0, "cs": 100.0}
        f = priors.PriorFitter(X, rng.choice(11, n, p=RATES / RATES.sum()), np.ones(n), D, lam, cov)
        W = rng.normal(0, 0.1, (D.p, K)) + np.log(RATES[priors.FREE] / RATES[priors.REF]) * (np.arange(D.p) < 2)[:, None]
        rows, R = f.rows(["rows"]), f.rows(list(k[6:] for k in cov))
        I, g = priors.across(f, W, rows)
        P, A, Z = f.probs(W), X[:, rows].toarray().astype(float), X[:, R].toarray().astype(float)
        C = np.einsum("ia,ab->iab", P, np.eye(K)) - np.einsum("ia,ib->iab", P, P)
        r = (f.y[:, None] == np.array(priors.FREE)) - P
        block = lambda U, V: np.einsum("ij,iab,ik->jakb", U, C, V, optimize=True).reshape(U.shape[1] * K, V.shape[1] * K)
        S, prec = block(Z, Z), np.zeros((len(R) * K,) * 2)
        for j, z in enumerate(R):
            name = next(q.name for q in f.parts if z in q.ix)
            prec[j * K:j * K + K, j * K:j * K + K] = np.linalg.inv(cov[name])
        V = np.linalg.inv(S + prec)
        T, h = block(A, Z), (Z.T @ r).ravel() - prec @ W[R].ravel()
        J, u = block(A, A) - T @ V @ T.T, (A.T @ r).ravel() - T @ V @ h
        for j in range(len(rows)):
            np.testing.assert_allclose(I[j], J[j * K:j * K + K, j * K:j * K + K], rtol=1e-8, atol=1e-8)
        np.testing.assert_allclose(g.ravel(), u, rtol=1e-8, atol=1e-8)
        some = np.r_[:15, D.p - 1]                                                                  # and a fit without swings
        bare = priors.PriorFitter(X[:, some], f.y, np.ones(n), design(io=(2, "l0"), bat=(4, "bat"), rows=(9, "bat"), cs=(["x|1"], "cs")), LAM)
        I, g = priors.across(bare, W[some], rows)
        P = bare.probs(W[some])
        np.testing.assert_allclose(g, A.T @ ((f.y[:, None] == np.array(priors.FREE)) - P), atol=1e-8)
        np.testing.assert_allclose(np.einsum("jaa->ja", I), A.T @ (P * (1 - P)), atol=1e-8)

    def test_a_man_s_years_are_weighed_as_a_whole(self):
        """`Careers` against dense algebra, for men who played three years, one and four, some with years off between them."""
        K, rng, fade, played = priors.KM, np.random.default_rng(0), 5.0, {"a": (1, 2, 5), "b": (3,), "c": (1, 2, 3, 6)}
        D = design(io=(1, "l0"), bat=(list(played), "bat"), bat_was=([f"{m}|{y:02d}" for m, ys in played.items() for y in ys], "bat"))
        cov = np.diag(rng.uniform(0.01, 0.2, K))
        q = priors.Careers(D.blocks, "bat_was", fade, np.ones(D.p), cov)
        V, J = np.zeros((len(q.ix), D.p)), rng.uniform(1, 80, (len(q.year), K))
        for i in range(D.p):
            V[:, i] = q.of(np.eye(D.p)[:, [i]])[:, 0]
        left, unsure = [np.exp(-0.75 / fade), np.exp(-2.75 / fade), np.exp(-0.75 / fade)], q.unsure(J)
        self.assertTrue(np.allclose(q.after[q.last], left))
        for k in (0, 3, 7):
            C = np.linalg.inv((V.T @ np.diag(q.s[:, 0] / cov[k, k]) @ V)[1:, 1:])                    # of the three men's halves and their years'
            for m, (name, ys) in enumerate(played.items()):
                r, y = [3 + i for i in np.flatnonzero(q.man == m)], np.array(ys, float)
                self.assertAlmostEqual(C[m, m], cov[k, k])                                           # each half has the part's spread
                self.assertTrue(np.allclose(C[np.ix_(r, r)], cov[k, k] * np.exp(-np.abs(y[:, None] - y) / fade)))
                self.assertTrue(np.allclose(C[m, r], 0))
                G = np.zeros((len(ys) + 1, len(C)))                                                  # the levels of his years, and the one to come
                G[:, m], G[range(len(ys)), r], G[-1, r[0]] = 1.0, 1.0, left[m]
                S = G @ C @ G.T
                S[-1, -1] += cov[k, k] * (1 - left[m] ** 2)
                A = S[-1, -1] - S[-1, :-1] @ np.linalg.solve(S[:-1, :-1] + np.diag(1 / J[q.man == m, k]), S[:-1, -1])
                self.assertAlmostEqual(unsure[m, k], A, places=10)
                e = np.linalg.eigvalsh(np.sqrt(np.outer(J[q.man == m, k], J[q.man == m, k])) * S[:-1, :-1] / cov[k, k])
                self.assertTrue(np.allclose(np.sort(q.through(J[:, k])[0][m])[-len(ys):], e))

    def test_careers_are_as_likely_as_dense_algebra_says(self):
        """`by_career`: the likelihood, its slope and its curvature in the covariance, for men of three, one and four years whose outcomes the
        deliveries know together; and `most_likely` ends where no nearby covariance does better."""
        K, rng, fade, played = priors.KM, np.random.default_rng(1), 5.0, {"a": (1, 2, 5), "b": (3,), "c": (1, 2, 3, 6)}
        D = design(io=(1, "l0"), bat=(list(played), "bat"), bat_was=([f"{m}|{y:02d}" for m, ys in played.items() for y in ys], "bat"))
        q = priors.Careers(D.blocks, "bat_was", fade, np.ones(D.p), np.eye(K))
        near = lambda k, by: (lambda Z: Z @ Z.transpose(0, 2, 1) * by)(rng.normal(size=(k, K, 2 * K)) / np.sqrt(2 * K))
        I, C, E = near(8, 30.0), near(1, 0.05)[0], near(1, 1.0)[0] * 0.01
        B = np.einsum("jab,jb->ja", I, rng.normal(0, 0.3, (8, K)))
        R = np.zeros((8, 8))
        for m, ys in enumerate(played.values()):
            y, i = np.array(ys, float), np.flatnonzero(q.man == m)
            R[np.ix_(i, i)] = 1 + np.exp(-np.abs(y[:, None] - y) / fade)
        J = np.zeros((8 * K, 8 * K))
        for i in range(8):
            J[i * K:i * K + K, i * K:i * K + K] = I[i]

        def dense(C):                                                                               # up to a constant
            S = np.kron(R, C)
            return 0.5 * (B.ravel() @ S @ np.linalg.solve(np.eye(8 * K) + J @ S, B.ravel()) - np.linalg.slogdet(np.eye(8 * K) + J @ S)[1])
        L, Li = priors.root(C), priors.root(C, -0.5)
        ll, M, G, know = priors.by_career(q, I, B)(C, L, Li)
        self.assertAlmostEqual(ll, dense(C), places=8)
        h, X = 1e-3, Li @ E @ Li
        self.assertAlmostEqual(0.5 * np.trace(X @ M), (dense(C + h * E) - dense(C - h * E)) / (2 * h), places=5)
        S = np.kron(R, C)                                                                           # the curvature expected of such data
        V = S - S @ np.linalg.solve(np.linalg.inv(J) + S, S)
        Q = np.kron(np.linalg.inv(np.linalg.cholesky(R)), Li) @ (S - V) @ np.kron(np.linalg.inv(np.linalg.cholesky(R)), Li).T
        X8 = np.kron(np.eye(8), X)
        self.assertAlmostEqual(np.einsum("abcd,bc,da->", G.reshape(K, K, K, K), X, X), np.trace(X8 @ Q @ X8 @ Q), places=8)
        self.assertTrue(np.allclose(know, sum(Q[i * K:i * K + K, i * K:i * K + K] for i in range(8))))
        apart, own = 0.05 * np.eye(K), 8.0
        worth = lambda C: dense(C) - 0.5 * own * (np.linalg.slogdet(C)[1] + np.trace(apart @ np.linalg.inv(C)))
        best = priors.most_likely(apart, priors.by_career(q, I, B), own)
        for _ in range(10):
            Z = priors.root(best) @ (np.eye(K) + 0.05 * (lambda A: A + A.T)(rng.normal(size=(K, K)))) @ priors.root(best)
            self.assertLess(worth(Z), worth(best) + 1e-6)

    def test_the_sizes_of_the_walks_are_the_most_likely_ones(self):
        """`resize_walks` against the density of what the deliveries say, less what the other rows take of it, for any one size a little larger or
        smaller."""
        f, W = self.f, self.f.W
        rows, K = f.rows(["cs"]), priors.KM
        at = {r: i for i, r in enumerate(rows)}
        with mock.patch.object(priors, "FEW", 1), mock.patch.object(priors, "spreads", lambda ll: np.exp(priors.LV[ll.argmax(0)])):
            out = priors.resize_walks(f, W, sweeps=60)
        self.assertEqual(sorted(out), ["ridge_cs", "walk_cs"])
        named = {q.name: q for q in f.parts}
        seen = [(priors.OPEN * J, b - J @ W[rows, k] + priors.OPEN * J @ W[rows, k]) for k, (J, b) in enumerate(priors.evidence(f, W, rows))]

        def ll(k, v):
            A = np.zeros((len(rows), len(rows)))
            for name, x in v.items():
                q = named[name]
                for i, r in enumerate(q.ix):
                    d = np.zeros(len(rows))
                    d[at[r]] = 1.0
                    if q.prev is not None:
                        d[at[q.prev[i]]] = -1.0
                    A += np.outer(d, d) / x
            J, b = seen[k]
            return 0.5 * (b @ np.linalg.solve(J + A, b) - np.linalg.slogdet(J + A)[1] + np.linalg.slogdet(A)[1])
        for k in range(K):
            best = {n: c[k, k] for n, (c, _) in out.items()}
            for n in best:
                for z in (0.8, 1.25):
                    x = {**best, n: best[n] * z}
                    if priors.SMALL ** 2 < x[n] < priors.LARGE ** 2:
                        self.assertLess(ll(k, x), ll(k, best) + 1e-6, (n, k, z))
        for c, g in out.values():
            self.assertGreater(np.linalg.eigvalsh(c).min(), 0.0)
            self.assertTrue(((g > 0) & (g <= 1)).all())


    def test_how_much_is_left_open(self):
        """Sure probes are taken at their word; where they say nothing an outcome gets its part's ratio, and a part the usual one; and what the
        deliveries say of a row is never more with the other rows unknown."""
        np.testing.assert_allclose(priors.left_open(np.full(10, 0.7), np.full(10, 1e-4)), 0.7, rtol=1e-3)
        np.testing.assert_allclose(priors.left_open(np.full(10, 50.0), np.full(10, 200.0)), priors.OPEN, atol=0.01)
        out = priors.left_open(np.r_[np.full(9, 0.7), 4.0], np.r_[np.full(9, 0.01), 5.0])
        self.assertAlmostEqual(out[-1], 0.7, delta=0.01)                       # not 4, nor 1
        self.assertAlmostEqual(priors.left_open(np.full(10, 1.2), np.full(10, 0.1))[0], 1.0)


# %% known answers
class Recovery(OneThread):
    def test_a_spread_is_found_though_old_deliveries_fade(self):
        """400 men with 100 deliveries each, which count 0.3 or 0.5. Taken for so many fewer deliveries, they would say that the men hardly
        differ: what looks like the noise of 40 balls is what 100 leave."""
        K, rng, n = priors.KM, np.random.default_rng(3), 40000
        at = priors.NAMES.index
        D = design(io=(1, "l0"), bat=(400, "bat"), cs=(["x|1"], "cs"))
        X = matrix(D, [np.zeros(n, int), rng.integers(0, 400, n), np.zeros(n, int)])
        W = np.vstack([np.log(RATES[priors.FREE] / RATES[priors.REF])[None], rng.normal(0, 0.3, (400, K)), np.zeros((1, K))])
        y, w, lam = draw(X, W, rng), np.where(rng.random(n) < 0.5, 0.3, 0.5), {**LAM, "l0": 0.1, "cs": 100.0, "bat": 100.0}
        got = {}
        for name in ("fading", "none"):
            with mock.patch.object(priors, "fading", priors.fading if name == "fading" else lambda X, w: np.ones(X.shape[1])):
                got[name] = np.sqrt(np.diag(np.array(priors.size(X, y, w, D, lam, rounds=8, probes=4, say=lambda s: None)[0]["ridge_bat"])))
        ks = [at(o) for o in ("r1", "r2", "r4")]
        self.assertAlmostEqual((got["fading"] / W[1:401].std(0))[ks].mean(), 1.0, delta=0.08)       # against the men who were drawn
        self.assertLess((got["none"] / W[1:401].std(0))[ks].max(), 0.6)
        f = priors.PriorFitter(X, y, w, D, lam)
        half = priors.PriorFitter(X, y, 0.5 * w, D, lam)
        np.testing.assert_allclose(half.count, 0.5 * f.count, rtol=1e-6)
        i = X[:, 7].nonzero()[0]
        self.assertAlmostEqual(f.count[7], (w[i] ** 2).sum() / w[i].sum(), places=6)

    def test_the_steps_of_a_walk_are_found_from_either_side(self):
        """12 hosts over 11 seasons in 24,000 balls, every step 0.08: weighed one by one the steps came out at several times that."""
        K, rng, n, sd = priors.KM, np.random.default_rng(2), 24000, 0.08
        runs = [priors.NAMES.index(x) for x in ("r1", "r2", "r4")]
        D = design(io=(1, "l0"), re_inn=(n // 150, "ri"), cs=([f"h{h:02d}|{2000 + y}" for h in range(12) for y in range(11)], "cs"))
        W, i = np.zeros((D.p, K)), np.arange(n) // 150
        W[0], o = np.log(RATES[priors.FREE] / RATES[priors.REF]), 1 + n // 150
        W[1:o] = rng.normal(0, 0.15, (n // 150, K))
        W[o:] = np.cumsum(rng.normal(0, 1, (12, 11, K)) * np.where(np.arange(11) == 0, 0.1, sd)[:, None], 1).reshape(-1, K)
        X = matrix(D, [np.zeros(n, int), i, rng.integers(0, 132, n // 150)[i]])
        y, ends = draw(X, W, rng), []
        for start in (0.02, 0.4):
            pri = priors.size(X, y, np.ones(n), D, {**LAM, "l0": 0.1, "cs": 100.0, "rw": start ** -2, "ri": 40.0}, rounds=8, probes=4, say=lambda s: None)[0]
            ends.append(np.sqrt(np.diag(np.array(pri["walk_cs"])))[runs])
        self.assertLess(np.abs(np.log(np.array(ends) / sd)).max(), np.log(2.0), ends)        # one draw of 120 steps, seen through 1.2 innings each
        self.assertLess(np.abs(np.log(ends[0] / ends[1])).max(), np.log(1.3), ends)          # the data cannot tell a fifth more from a fifth less

    def test_men_who_change(self):
        """400 men over six years of 60 balls each, half of whose spread comes and goes: it comes back from either side, and what the fit expects of
        them next is neither too bold nor too shy. Read as if men never changed, the same deliveries make it too bold."""
        K, rng, men, years, balls, fade = priors.KM, np.random.default_rng(6), 400, 6, 60, 3.0
        n = men * years * balls
        man, k = np.arange(n) // (years * balls), np.arange(n) // balls % years                 # k = 0: the last year
        ids, labels = [f"{m:03d}" for m in range(men)], [f"{m:03d}|{y:02d}" for m in range(men) for y in range(1, years + 1)]
        D = design(io=(1, "l0"), bat=(ids, "bat"), cs=(["x|1"], "cs"), bat_was=(labels, "bat"))
        W, left, o, o2 = np.zeros((D.p, K)), np.exp(-1 / fade), D.blocks["bat"][0], D.blocks["bat_was"][0]
        W[0], W[o:o + men] = np.log(RATES[priors.FREE] / RATES[priors.REF]), rng.normal(0, 0.2, (men, K))
        W[o2::years] = rng.normal(0, 0.2, (men, K))
        for y in range(1, years):
            W[o2 + y::years] = left * W[o2 + y - 1::years] + 0.2 * np.sqrt(1 - left ** 2) * rng.normal(size=(men, K))
        next_ = np.exp(-0.75 / fade)
        true = W[o:o + men] + next_ * W[o2::years] + 0.2 * np.sqrt(1 - next_ ** 2) * rng.normal(size=(men, K))
        X = matrix(D, [np.zeros(n, int), man, np.zeros(n, int), man * years + k])
        y, w, lam, at = draw(X, W, rng), np.ones(n), {**LAM, "l0": 0.1, "cs": 100.0, "fade": fade}, [priors.NAMES.index(o) for o in ("r1", "r4", "r2", "wicket")]
        got = []
        for start in (0.05, 0.6):
            pri, fitted, _ = priors.size(X, y, w, D, {**lam, "bat": start ** -2}, rounds=8, probes=3, say=lambda s: None)
            got.append(np.sqrt(np.diag(np.array(pri["ridge_bat"])))[at])
        self.assertLess(np.abs(np.mean(got, 1) - 0.2).max(), 0.02, got)
        self.assertLess(np.abs(np.array(got) - 0.2).max(), 0.08, got)
        self.assertLess(np.abs(np.log(got[0] / got[1])).max(), 0.10, got)
        slope = lambda said, at=at: np.mean([(said[:, a] @ true[:, a]) / (said[:, a] @ said[:, a]) for a in at])
        error = lambda said: ((said - true)[:, at] ** 2).mean()
        fitr = priors.PriorFitter(X, y, w, D, lam, pri)
        fitr.solve(fitted)
        said = fitr.W[o:o + men] + next_ * fitr.W[o2::years]
        self.assertLess(abs(slope(said) - 1), 0.15)
        sure = 1 / fitr.hessian_diag()[o:o + men][:, at]                                            # and it knows how far off it is
        self.assertLess(abs(((said - true)[:, at] ** 2 / sure).mean(0)[:3].mean() - 1), 0.15)
        D2, lam2 = design(io=(1, "l0"), bat=(ids, "bat"), cs=(["x|1"], "cs")), {**LAM, "l0": 0.1, "cs": 100.0}
        never = priors.size(matrix(D2, [np.zeros(n, int), man, np.zeros(n, int)]), y, w, D2, lam2, rounds=8, probes=3, say=lambda s: None)[1][1:1 + men]
        self.assertLess(slope(never, at[:3]), slope(said, at[:3]) - 0.08)                           # in runs: of wickets there are too few to tell
        self.assertLess(error(said), 0.98 * error(never))

    def test_good_days_are_not_taken_for_good_men(self):
        """300 men over four years of two innings, and 60 grounds of ten innings: their outcomes move apart, but the days on which they are seen lift
        all outcomes at once. Read one outcome at a time, such days would look like ten witnesses to a man who is up in everything."""
        K, rng, men, years, balls, fade = priors.KM, np.random.default_rng(8), 300, 4, 50, 3.0
        inns = men * years * 2
        n, inn = inns * balls, np.arange(inns * balls) // balls
        man, k, where = inn // (years * 2), inn // 2 % years, (np.arange(inns) * 7 % 60)[inn]
        ids, labels = [f"{m:03d}" for m in range(men)], [f"{m:03d}|{y:02d}" for m in range(men) for y in range(1, years + 1)]
        D = design(level=(["all"], "lv"), bat=(ids, "bat"), venue=(60, "venue"), re_inn=(inns, "ri"), cs=(["x|1"], "cs"), bat_was=(labels, "bat"))
        o = {b: v[0] for b, v in D.blocks.items()}
        W, left, day = np.zeros((D.p, K)), np.exp(-1 / fade), 0.12 * np.ones((K, K)) + 0.002 * np.eye(K)
        W[0], W[o["bat"]:][:men] = np.log(RATES[priors.FREE] / RATES[priors.REF]), rng.normal(0, 0.15, (men, K))
        W[o["venue"]:][:60], W[o["re_inn"]:][:inns] = rng.normal(0, 0.15, (60, K)), rng.multivariate_normal(np.zeros(K), day, inns)
        W[o["bat_was"]::years] = rng.normal(0, 0.15, (men, K))
        for y in range(1, years):
            W[o["bat_was"] + y::years] = left * W[o["bat_was"] + y - 1::years] + 0.15 * np.sqrt(1 - left ** 2) * rng.normal(size=(men, K))
        X = matrix(D, [np.zeros(n, int), man, where, inn, np.zeros(n, int), man * years + k])
        lam = {**LAM, "lv": 1e-4, "venue": 40.0, "ri": 10.0, "bat": 40.0, "cs": 1e4, "fade": fade}
        pri = priors.size(X, draw(X, W, rng), np.ones(n), D, lam, priors={"ridge_re_inn": day}, rounds=6, probes=3, say=lambda s: None, hold=["ridge_re_inn"])[0]
        runs = [priors.NAMES.index(x) for x in ("wicket", "r1", "r2", "r4")]
        for part in ("ridge_bat", "ridge_venue"):
            C = np.array(pri[part])[np.ix_(runs, runs)]
            sd = np.sqrt(np.diag(C))
            self.assertAlmostEqual(sd.mean(), 0.15, delta=0.03, msg=part)
            self.assertLess(abs((C / np.outer(sd, sd))[np.triu_indices(4, 1)].mean()), 0.25, part)

    def test_a_shared_scale_and_a_correlation_come_back(self):
        """250 men whose runs move together, their dismissals apart, over 100 innings whose scoring swings: 25,000 balls."""
        K, rng, n = priors.KM, np.random.default_rng(4), 25000
        at = priors.NAMES.index
        u = np.isin(priors.NAMES, ["r1", "r2", "r3", "r4", "r6"]).astype(float)
        men = 0.10 * np.outer(u, u) + 0.01 * np.eye(K)
        inn = 0.05 * np.outer(u, u) + 1e-4 * np.eye(K)
        D = design(io=(1, "l0"), bat=(250, "bat"), re_inn=(100, "ri"), cs=(["x|1"], "cs"))
        X = matrix(D, [np.zeros(n, int), rng.integers(0, 250, n), np.arange(n) * 100 // n, np.zeros(n, int)])
        base = np.log(RATES[priors.FREE] / RATES[priors.REF])
        W = np.vstack([base[None], rng.multivariate_normal(np.zeros(K), men, 250), rng.multivariate_normal(np.zeros(K), inn, 100), np.zeros((1, K))])
        y = draw(X, W, rng)
        lam = {**LAM, "l0": 0.1, "cs": 100.0, "bat": 30.0, "ri": 30.0}
        moved = []
        pri, V, T = priors.size(X, y, np.ones(n), D, lam, rounds=9, probes=3, say=lambda s: None, still=0.0, keep=lambda p, T, r, W: moved.append(T["moved"].max()))
        got = np.array(pri["ridge_bat"])
        self.assertAlmostEqual(got[at("r1"), at("r1")], 0.11, delta=0.035)
        self.assertAlmostEqual(got[at("r1"), at("r4")], 0.10, delta=0.04)
        self.assertLess(abs(got[at("r1"), at("wicket")]), 0.03)
        self.assertAlmostEqual(np.array(pri["ridge_re_inn"])[at("r1"), at("r1")], 0.05, delta=0.03)
        self.assertLess(moved[-1], 0.05)                    # the sizes have settled

    def test_the_sizes_come_to_rest(self):
        """150 matches between elevens drawn from 120 men, in six countries that drift from year to year: men, countries, their years and
        the swings (held at their true sizes) all bid for the same balls. With all blocks resized at once, from shares worked out for the
        swings alone, a year's step went up and down between two values for ever, and the men's wickets came out a quarter of their size."""
        rng, K, at, n, men = np.random.default_rng(3), priors.KM, priors.NAMES.index, 36000, 120
        m, inn = np.arange(n) // 240, np.arange(n) // 120
        cs = rng.integers(0, 6, 150)[m] * 8 + (np.arange(150) * 8 // 150)[m]
        eleven = np.stack([rng.permutation(men)[:22] for _ in range(150)])
        bat, bowl = eleven[m, inn % 2 * 11 + rng.integers(0, 7, n)], eleven[m, (1 - inn % 2) * 11 + 6 + rng.integers(0, 5, n)]
        stay = np.unique(np.stack([inn, bat]), axis=1, return_inverse=True)[1].ravel()
        D = design(level=(["all"], "lv"), bat=(men, "bat"), bowl=(men, "bowl"), re_match=(150, "rm"), re_bat=(stay.max() + 1, "rbat"),
                   cs=([f"{h}|{y}" for h in range(6) for y in range(8)], "cs"))
        X, W = matrix(D, [np.zeros(n, int), bat, bowl, m, stay, cs]), np.zeros((D.p, K))
        W[0] = np.log(RATES[priors.FREE] / RATES[priors.REF])
        sd = dict(bat=0.25, bowl=0.20, re_match=0.13, re_bat=0.28)
        for b, s in sd.items():
            W[D.blocks[b][0]:][:len(D.blocks[b][1])] = rng.normal(0, s, (len(D.blocks[b][1]), K))
        W[D.blocks["cs"][0]:] = np.cumsum(np.concatenate([rng.normal(0, 0.15, (6, 1, K)), rng.normal(0, 0.06, (6, 7, K))], 1), 1).reshape(-1, K)
        held = {"ridge_" + b: np.diag(np.full(K, sd[b] ** 2)) for b in ("re_match", "re_bat")}
        seen = []
        priors.size(X, draw(X, W, rng), np.ones(n), D, {**LAM, "lv": 1e-4, "bat": 30.0, "bowl": 30.0, "cs": 30.0, "rw": 300.0, "rm": 60.0, "rbat": 13.0}, priors=held,
                    rounds=8, probes=4, say=lambda s: None, hold=list(held), still=0.0,
                    keep=lambda p, T, r, W: seen.append(np.sqrt([np.diag(np.array(p[q])) for q in ("ridge_bat", "ridge_bowl", "walk_cs")])))
        a, b, c = np.array(seen[-3:])
        for x, y in ((a, b), (b, c)):
            np.testing.assert_allclose((y / x)[:2, [at("wicket"), at("r1"), at("r4")]], 1.0, atol=0.05)
            np.testing.assert_allclose((y / x)[2, [at("r1"), at("r4")]], 1.0, atol=0.12)
        self.assertAlmostEqual(c[0, at("wicket")], 0.25, delta=0.09)
        self.assertLess(c[2].max(), 2 * 0.06)                # and matches that differ are not taken for years that do (it was three to seven times too much)

    def test_a_forecast_without_swings_knows_who_is_still_in(self):
        """1,500 innings with the same chance of a wicket on every ball of an innings but a good or bad day behind it (sd 0.8): those still
        in after 20 balls are the men having a good day, so the average chance falls with balls faced. The fit with swings says it does
        not, which is right for a given man, and the one for a forecast must say how far it falls."""
        rng, K, at = np.random.default_rng(12), priors.KM, priors.NAMES.index("wicket")
        base = np.log(RATES[priors.FREE] / RATES[priors.REF])
        base[at] = np.log(0.05 / RATES[priors.REF])
        day, rows = rng.normal(0, 0.8, 1500), []
        for i in range(1500):
            e = base.copy()
            e[at] += day[i]
            q = np.exp(np.append(e, 0.0))
            y = rng.choice(np.array(priors.FREE + [priors.REF]), 60, p=q / q.sum())
            n = np.flatnonzero(y == priors.CLASSES.index("wicket"))
            rows += [(i, b, y[b]) for b in range((n[0] + 1) if len(n) else 60)]
        inn, ball, y = np.array(rows).T
        late = np.digitize(ball, [5, 10, 20, 40])
        D = design(level=(["all"], "lv"), bf=(5, "l0"), cs=(["x|1"], "cs"), re_bat=(1500, "rbat"))
        X = matrix(D, [np.zeros(len(y), int), late, np.zeros(len(y), int), inn])
        cov = 0.01 * np.eye(K)
        cov[at, at] = 0.64
        f = priors.PriorFitter(X, y, np.ones(len(y)), D, dict(l0=0.5, cs=1e6, rw=1.0, lv=1e-4, rbat=100.0, bat_wkt_mult=1.0), {"ridge_re_bat": cov})
        f.fit()
        got = np.bincount(late, y == priors.CLASSES.index("wicket")) / np.bincount(late)
        self.assertLess(got[4], 0.7 * got[0])                                    # the average chance does fall
        rate = lambda W: np.bincount(late, f.probs(W)[:, at]) / np.bincount(late)
        given, V = f.given.copy(), f.W.copy()
        for W in (given, V):
            W[f.rows(["re_bat"])] = 0.0
        np.testing.assert_allclose(rate(V) / got, 1.0, atol=0.03)
        self.assertGreater(rate(given)[4], 0.8 * rate(given)[0])                 # a given man's does not
        np.testing.assert_array_equal(f.W[f.rows(["re_bat", "cs"])], f.mode[f.rows(["re_bat", "cs"])])

    def test_the_rates_behind_the_swings_are_found(self):
        """2,500 innings of 40 balls whose rates differ from day to day: sixes and wides a good deal, and one outcome so rare that an
        innings says nothing of it (run-outs in Tests: 0.04% of balls). The rates of an ordinary day must come out, not those that make
        up for swings taken at their most likely value; and a rare outcome must not vanish."""
        rng, n, K = np.random.default_rng(22), 100000, priors.KM
        sd = np.full(K, 0.1)
        sd[[priors.NAMES.index(k) for k in ("wide", "runout", "r6")]] = 0.5, 1.6, 0.9
        true = np.log(RATES[priors.FREE] / RATES[priors.REF])
        true[priors.NAMES.index("runout")] = np.log(0.0005 / RATES[priors.REF])
        D = design(level=(["all"], "lv"), re_inn=(2500, "ri"), cs=(["x|1"], "cs"))
        X = matrix(D, [np.zeros(n, int), np.arange(n) // 40, np.zeros(n, int)])
        y = draw(X, np.vstack([true[None], rng.normal(0, sd, (2500, K)), np.zeros((1, K))]), rng)
        f = priors.PriorFitter(X, y, np.ones(n), D, dict(lv=1e-4, ri=100.0, cs=1e6, rw=1.0, bat_wkt_mult=1.0), {"ridge_re_inn": np.diag(sd ** 2)})
        f.fit()
        off = lambda W: dict(zip(priors.NAMES, W[0] - true))
        self.assertGreater(off(f.mode)["r6"], 0.15)
        for k, d, lim in zip(priors.NAMES, off(f.given).values(), np.where(sd > 1, 0.35, 0.09)):
            self.assertLess(abs(d), lim, k)
        f.lift = f.lifted
        np.testing.assert_allclose(f.probs(f.given).sum(0), np.bincount(y, minlength=11)[priors.FREE], rtol=0.01, atol=0.6)

    def test_weights_do_not_change_the_size_of_a_swing(self):
        """The same 150 innings at full weight and at a third of it: a swing is as large, whatever its match counts for."""
        rng, n, K = np.random.default_rng(6), 30000, priors.KM
        at = priors.NAMES.index("r1")
        D = design(io=(1, "l0"), re_inn=(150, "ri"), cs=(["x|1"], "cs"))
        X = matrix(D, [np.zeros(n, int), np.arange(n) * 150 // n, np.zeros(n, int)])
        W = np.vstack([np.log(RATES[priors.FREE] / RATES[priors.REF])[None], rng.normal(0, 0.25, (150, K)), np.zeros((1, K))])
        y, got = draw(X, W, rng), []
        for w in (1.0, 0.33):
            pri, _, _ = priors.size(X, y, np.full(n, w), D, {**LAM, "l0": 0.01}, rounds=5, probes=3, say=lambda s: None)
            got.append(pri["ridge_re_inn"][at][at])
        self.assertAlmostEqual(got[0], 0.0625, delta=0.02)
        self.assertAlmostEqual(got[1] / got[0], 1.0, delta=0.1)

    def test_a_block_the_data_say_little_about_keeps_its_size(self):
        """300 rows of five balls each, all alike: the likelihood is all but flat (one bowled in thirty rows says little of how far rows
        differ), and the sizes must not run off."""
        rng, n = np.random.default_rng(5), 1500
        D = design(io=(1, "l0"), bat=(300, "bat"), cs=(["x|1"], "cs"))
        X = matrix(D, [np.zeros(n, int), np.arange(n) % 300, np.zeros(n, int)])
        y = rng.choice(11, n, p=RATES / RATES.sum())
        pri, _, _ = priors.size(X, y, np.ones(n), D, {**LAM, "bat": 50.0, "l0": 0.01}, rounds=8, probes=3, say=lambda s: None)
        sd = np.sqrt(np.diag(np.array(pri["ridge_bat"])))
        self.assertTrue((sd < 0.55).all(), sd)

    def test_a_part_can_be_held(self):
        """Innings that swing by 0.25 and a prior ten times as tight, held there: it stays, and the men beside it are still sized."""
        rng, n, K = np.random.default_rng(6), 6000, priors.KM
        D = design(io=(1, "l0"), bat=(40, "bat"), re_inn=(40, "ri"), cs=(["x|1"], "cs"))
        X = matrix(D, [np.zeros(n, int), rng.integers(0, 40, n), np.arange(n) * 40 // n, np.zeros(n, int)])
        W = np.vstack([np.log(RATES[priors.FREE] / RATES[priors.REF])[None], rng.normal(0, 0.25, (80, K)), np.zeros((1, K))])
        start = {b: (0.0006 * np.eye(K)).tolist() for b in ("ridge_bat", "ridge_re_inn")}
        pri, _, T = priors.size(X, draw(X, W, rng), np.ones(n), D, {**LAM, "l0": 0.01}, priors=start, rounds=2, probes=2, say=lambda s: None, hold=["ridge_re_inn"])
        self.assertEqual(pri["ridge_re_inn"], start["ridge_re_inn"])
        self.assertGreater(np.trace(np.array(pri["ridge_bat"])), 2 * np.trace(np.array(start["ridge_bat"])))

    def test_a_large_spread_is_found_from_a_small_start(self):
        """60 grounds whose sixes differ by a factor e^0.6 either way, with a prior that starts at a twentieth of that."""
        rng, n, K = np.random.default_rng(9), 24000, priors.KM
        at = priors.NAMES.index("r6")
        D = design(io=(1, "l0"), bat=(60, "bat"), cs=(["x|1"], "cs"))
        X = matrix(D, [np.zeros(n, int), rng.integers(0, 60, n), np.zeros(n, int)])
        W = np.vstack([np.log(RATES[priors.FREE] / RATES[priors.REF])[None], np.zeros((60, K)), np.zeros((1, K))])
        W[1:61, at] = rng.normal(0, 0.6, 60)
        pri, _, _ = priors.size(X, draw(X, W, rng), np.ones(n), D, {**LAM, "bat": 1000.0, "l0": 0.01}, rounds=6, probes=3, say=lambda s: None)
        sd = np.sqrt(np.diag(np.array(pri["ridge_bat"])))
        self.assertAlmostEqual(sd[at], 0.6, delta=0.2)
        self.assertLess(sd[priors.NAMES.index("r1")], 0.12)


# %% how a build finds them
class Settings(unittest.TestCase):
    def test_a_walk_forward_variant_names_its_terms(self):
        hl, lam = variants.hyper_of(variants.get("sized"))
        self.assertEqual((hl, lam["priors"], lam["own"]), (9.0, "test", 1.0))
        self.assertNotIn("bat_recent", lam)
        self.assertNotEqual(variants.fingerprint(variants.get("sized")), variants.fingerprint(variants.get("baseline")))

    def test_the_first_odi_model_keeps_its_settings(self):
        self.assertEqual(odi.spec_of("odi_sub"), odi.SPECS["odi_base"])      # a variant that only rates that model's fits
        self.assertEqual(json.loads(odi.fingerprint())["lam"], odi.LAM)
        self.assertNotIn("fmt", json.loads(odi.fingerprint()))
        s = odi.spec_of("odi_sized")
        self.assertEqual((s["lam"]["priors"], s["fmt"]), ("odi", {"debut_prior": "both", "sub_unrated": True, "captain": True}))
        self.assertFalse(odi.formats("odi_base", "f2023", base=Path(tempfile.gettempdir()) / "none")["odi"].captain)
        fm = odi.formats("odi_sized", "f2023", base=Path(tempfile.gettempdir()) / "none", fmt_over={"sub_unrated": False})
        self.assertEqual((fm["odi"].debut_prior, fm["odi"].sub_unrated), ("both", False))


@unittest.skipIf(priors is None, "numba / scipy not installed")
class Files(OneThread):
    def test_sizes_survive_the_trip_and_none_may_be_missing(self):
        rng, D = np.random.default_rng(0), design(io=(1, "l0"), bat=(8, "bat"), cs=(["x|1"], "cs"))
        X, y = matrix(D, [np.zeros(200, int), rng.integers(0, 8, 200), np.zeros(200, int)]), rng.integers(0, 11, 200)
        C = np.diag(np.linspace(0.01, 0.1, priors.KM))
        lam = config.sized(["l0", "bat", "cs", "rw"], "x")
        with tempfile.TemporaryDirectory() as t, mock.patch.object(priors, "STATIC", Path(t)):
            priors.write_static({"ridge_io": C, "ridge_bat": C * 2}, "x", sized_on="made-up balls")
            with self.assertRaisesRegex(ValueError, "ridge_cs"):
                make_fitter(X, y, np.ones(200), D, lam)
            priors.write_static({k: C * 2 for k in ("ridge_io", "ridge_bat", "ridge_cs", "walk_cs")}, "x")
            f = make_fitter(X, y, np.ones(200), D, lam)
            np.testing.assert_allclose({q.name: q for q in f.parts}["ridge_bat"].cov, 2 * C)
            self.assertIsNone(f.known)
            self.assertIsNone(f.share)
            priors.write_static({k: C * 2 for k in ("ridge_io", "ridge_bat", "ridge_cs", "walk_cs")}, "x", {"match": C, "bat": 3 * C}, share=[0.9] * priors.KM)
            f = make_fitter(X, y, np.ones(200), D, lam)
        np.testing.assert_allclose(f.doubt(None)["bat"], 3 * C)      # worked out with the sizes: not done again
        np.testing.assert_allclose(f.share, 0.9)
        np.testing.assert_allclose({q.name: q for q in f.parts}["ridge_bat"].cov, 2 * C)

    def test_the_published_settings_may_name_sizes(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(final_fit, "STATIC", Path(t)):
            (Path(t) / "hyper_odi.json").write_text(json.dumps({"half_life": 9, "terms": ["bat", "rw"], "priors": "odi"}))
            self.assertEqual(final_fit.hyper(config.FORMATS["odi"]), (9.0, {"bat": 1.0, "rw": 1.0, "priors": "odi"}))
            (Path(t) / "hyper_odi.json").write_text(json.dumps({"half_life": 9, "lam": {"bat": 40, "xf": None}}))
            self.assertEqual(final_fit.hyper(config.FORMATS["odi"]), (9.0, {"bat": 40}))



@unittest.skipIf(priors is None, "model dependencies not installed")
class Steps(unittest.TestCase):
    """How far a round goes (priors.damped)."""

    def go(self, wants, rounds, at=0.4):
        """An outcome's spread over the rounds; wants: spread -> the one the round asks for."""
        C, was, out = np.eye(priors.KM) * at ** 2, None, []
        for _ in range(rounds):
            s = np.sqrt(C[0, 0])
            C, was = priors.damped(C, np.eye(priors.KM) * wants(s) ** 2, was)
            out.append(np.sqrt(C[0, 0]))
        return np.array(out)

    def test_no_round_goes_further_than_it_wants_to(self):
        creep = lambda s: s * np.exp(-0.07 * np.log(s / 0.1) / np.log(4))              # a small part of the way to 0.1 a round
        s = np.concatenate([[0.4], self.go(creep, 60)])
        np.testing.assert_allclose(s[1:], [creep(a) for a in s[:-1]], rtol=1e-9)
        self.assertGreater(s.min(), 0.1)

    def test_a_spread_that_is_next_to_nothing_leaves_at_once(self):
        """From a thousandth, half the way in logs would be nothing again, and the round after might be the last."""
        for start in (0.001, 0.005):
            old, new = np.eye(priors.KM) * start ** 2, np.eye(priors.KM) * 0.3 ** 2
            C = priors.damped(old, priors.at_most_double(old, new), way=0.5)[0]
            self.assertGreater(np.sqrt(C[0, 0]), 1.9 * priors.LEAST)
            self.assertLess(np.sqrt(C[0, 0]), 2.2 * priors.LEAST + 2 * start)
        small = priors.damped(old, 0.25 * old, way=0.5)[0]                     # down there it takes its time as elsewhere
        self.assertAlmostEqual(np.sqrt(small[0, 0]), 0.005 * 0.5 ** 0.6, places=6)

    def test_a_spread_that_overshoots_comes_to_rest(self):
        s = self.go(lambda s: 0.1 * (0.1 / s) ** 1.2, 30, 0.13)                       # each round asks for more than the way back
        self.assertLess(abs(np.log(s[-1] / 0.1)), 0.01)


if __name__ == "__main__":
    unittest.main()
