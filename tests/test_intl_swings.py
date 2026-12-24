"""The swings' sizes by whole matches (models/intl/swings.py): against brute force, finite differences, and made-up matches with known swings."""
import unittest

import numpy as np
import pandas as pd

try:
    import numba
    import scipy.sparse as sp
    from models.intl import swings
    from models.intl.fit import Design, random_labels
    from models.intl.priors import FREE, NAMES, REF, PriorFitter
except ImportError:   # numba is not in the locked test requirements
    swings = None

BASE = np.log(np.array([.02, .01, .012, .03, .20, .05, .08, .02]) / .578)          # wide ... six against a dot ball


def spread(*sd, r=0.3):
    s = np.resize(np.array(sd, float), 8)
    return (np.full((8, 8), r) + (1 - r) * np.eye(8)) * np.outer(s, s)


def matches(rng, n, balls, sizes, men=5):
    """Deliveries of n made-up matches of two innings, `men` a side batting in turn: (rows, outcomes). sizes: {block: covariance}."""
    f = pd.DataFrame({"match_id": np.repeat(np.arange(n), 2 * balls), "inn": np.tile(np.repeat([1, 2], balls), n),
                      "batter": np.tile(np.repeat(np.arange(men), -(-balls // men))[:balls], 2 * n).astype(str)})
    e = np.tile(BASE, (len(f), 1))
    for b, by in (("re_match", ["match_id"]), ("re_inn", ["match_id", "inn"]), ("re_bat", ["match_id", "inn", "batter"])):
        if b in sizes:
            u = f.groupby(by).ngroup().to_numpy()
            e += (rng.standard_normal((u.max() + 1, 8)) @ np.linalg.cholesky(sizes[b]).T)[u]
    f.attrs["drawn"] = e.mean(0) - BASE                                                     # what the swings came to on average
    p = np.exp(e) / (1 + np.exp(e).sum(1, keepdims=True))
    y = (np.column_stack([p, 1 - p.sum(1)]).cumsum(1) > rng.random((len(f), 1))).argmax(1)
    return f, np.where(y == 8, -1, y)


def units(f, *blocks):
    """The units of each kind of swing, as fit.random_labels names them."""
    m, i = f["match_id"].astype(str), f["inn"].astype(str)
    all_ = {"re_match": m, "re_inn": m + "|" + i, "re_bat": m + "|" + i + "|" + f["batter"]}
    return {b: all_[b].to_numpy() for b in blocks}


@unittest.skipIf(swings is None, "numba / scipy not installed")
class Swings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.threads = numba.get_num_threads()
        numba.set_num_threads(1)

    @classmethod
    def tearDownClass(cls):
        numba.set_num_threads(cls.threads)

    def test_eight_outcomes_carry_the_same_chances_as_ten(self):
        rng = np.random.default_rng(0)
        eta, y = rng.normal(-2, 1, (50, 10)), rng.integers(-1, 10, 50)
        off, out = swings.reduce(eta, y)
        p = lambda e: np.exp(e) / (1 + np.exp(e).sum(1, keepdims=True))
        ten, eight = p(eta), p(off)
        for i, n in enumerate(swings.KINDS):
            of = [NAMES.index(x) for x in {"r23": ("r2", "r3")}.get(n, (n,))]
            np.testing.assert_allclose(eight[:, i], ten[:, of].sum(1), rtol=1e-12)
            self.assertTrue((out[np.isin(y, of)] == i).all())
        self.assertTrue((out[(y == -1) | (y == NAMES.index("runout"))] == -1).all())
        C = spread(.3, .2, .5)
        np.testing.assert_allclose(swings.narrow(swings.widen(C)), C + np.diag([0, 0, 0, 0, 0, swings.TINY, 0, 0]), atol=1e-12)
        self.assertEqual(np.linalg.matrix_rank(swings.widen(C)), 10)

    def test_units_are_numbered_inside_their_match_or_innings(self):
        f = pd.DataFrame({"match_id": ["b", "b", "b", "a", "a", "a"], "inn": [1, 1, 2, 1, 2, 2], "batter": list("xyxxyx")})
        shuffle = np.array([4, 0, 3, 5, 1, 2])
        g = f.iloc[shuffle].reset_index(drop=True)
        late = np.where(g["inn"] == 2, g["match_id"] + "|2", "")                   # a kind only the second innings have
        D = swings.Matches(np.zeros((6, 8)), np.arange(6), g["match_id"], g["inn"], {**units(g, "re_inn", "re_bat", "re_match"), "re_late": late},
                           np.where(g["match_id"] == "a", 0.5, 1.0))
        self.assertEqual((D.kinds, len(D.mst) - 1, len(D.ist) - 1), (["re_match", "re_inn", "re_bat", "re_late"], 2, 4))
        n = dict(zip(D.kinds, D.n))
        self.assertEqual(n, {"re_match": 1.5, "re_inn": 3.0, "re_bat": 2 + 1 + 0.5 * 3, "re_late": 1.5})
        half = swings.Matches(np.zeros((6, 8)), np.arange(6), g["match_id"], g["inn"], {**units(g, "re_match"), "start": (units(g, "re_bat")["re_bat"], np.arange(6) / 10)})
        np.testing.assert_allclose(half.z[:, 0], half.order / 10)                  # how much of its swing a delivery gets goes along too
        for k in range(4):                                                         # every innings starts its count at zero, each unit is of its kind
            rows = slice(D.ist[k], D.ist[k + 1])
            self.assertEqual(sorted(set(D.un[rows][D.z[rows] > 0])), list(range(D.ust[k + 1] - D.ust[k])))
            for t in range(3):
                on = D.z[rows, t] > 0
                self.assertTrue((D.tu[D.ust[k] + D.un[rows, t][on]] == t + 1).all())
        np.testing.assert_array_equal(D.y, D.order)                                # the outcomes went along (they were numbered as given)
        np.testing.assert_array_equal(D.w, np.where(g["match_id"].to_numpy()[D.first] == "a", 0.5, 1.0))
        with self.assertRaises(AssertionError):
            swings.Matches(np.zeros((6, 8)), np.arange(6), g["match_id"], g["inn"], {"re_match": g["match_id"], "re_bat": g["batter"]})

    def test_a_rare_outcome_with_a_wide_swing_is_averaged_right(self):
        """One delivery: a six is a chance in 250, and its log-odds swing by 0.9. The averaged rates against a million draws."""
        rng, k = np.random.default_rng(2), 8
        Q = spread(.5, .6, .3, .3, .25, .25, .25, .9)
        off = np.log(np.array([[.004, .003, .01, .016, .15, .04, .06, .004]]) / .713)
        e = off[0] + rng.standard_normal((1000000, k)) @ np.linalg.cholesky(Q).T
        s = np.log1p(np.exp(e).sum(1))
        p, r, pm, E, J = np.zeros(k), np.zeros(k), np.zeros(k), np.zeros((k, k)), np.zeros((k, k))
        got = swings._averaged(off, 0, np.zeros(k), Q, p, r, E, pm, J)
        chance = np.exp(e - s[:, None])
        self.assertAlmostEqual(got, s.mean(), delta=5e-4)
        np.testing.assert_allclose(pm, chance.mean(0), rtol=0.012)
        np.testing.assert_allclose(J, np.diag(chance.mean(0)) - chance.T @ chance / len(e), atol=6e-4)

    def test_the_likelihood_against_brute_force(self):
        """One short match: the chance of its deliveries averaged over 400,000 draws of its swings, of about the size Tests have."""
        rng = np.random.default_rng(3)
        C = {"re_match": spread(.2, .15), "re_inn": spread(.25, .15, .2), "re_bat": spread(.3, .25)}
        for _ in range(3):
            f, y = matches(rng, 1, 30, C, men=2)
            D = swings.Matches(np.tile(BASE, (len(f), 1)), y, f["match_id"], f["inn"], units(f, *C))
            nll = D.run(C, rounds=8)[0][0]
            n, logs = 40000, []
            L = {b: np.linalg.cholesky(c) for b, c in C.items()}
            for _ in range(10):
                e = np.zeros((n, 4, 8)) + BASE                                     # four men's innings: 1 and 2 of innings one, 3 and 4 of innings two
                e += (rng.standard_normal((n, 8)) @ L["re_match"].T)[:, None]
                e += np.repeat(rng.standard_normal((n, 2, 8)) @ L["re_inn"].T, 2, axis=1) + rng.standard_normal((n, 4, 8)) @ L["re_bat"].T
                lz = np.log1p(np.exp(e).sum(2))
                u = 2 * (f["inn"].to_numpy() - 1) + f["batter"].astype(int).to_numpy()
                count = np.zeros((4, 8))
                np.add.at(count, (u[y >= 0], y[y >= 0]), 1)
                logs.append((e * count).sum((1, 2)) - lz @ np.bincount(u, minlength=4))
            logs = np.concatenate(logs)
            true = -(np.log(np.exp(logs - logs.max()).mean()) + logs.max())
            self.assertAlmostEqual(nll, true, delta=0.05)

    def test_the_averaged_rates_against_brute_force(self):
        """What a match's deliveries say of its own rates: the same draws of its swings, each counting by how likely it makes them."""
        rng = np.random.default_rng(8)
        C = {"re_match": spread(.2, .15), "re_inn": spread(.25, .15, .2), "re_bat": spread(.3, .25)}
        L = {b: np.linalg.cholesky(c) for b, c in C.items()}
        for _ in range(2):
            f, y = matches(rng, 1, 30, C, men=2)
            shuffle = rng.permutation(len(f))                                      # the answer comes back in the order given
            f, y = f.iloc[shuffle].reset_index(drop=True), y[shuffle]
            D = swings.Matches(np.tile(BASE, (len(f), 1)), y, f["match_id"], f["inn"], units(f, *C))
            rates, adds = D.averaged(C, rounds=8)
            u = 2 * (f["inn"].to_numpy() - 1) + f["batter"].astype(int).to_numpy()
            count, seen = np.zeros((4, 8)), []
            np.add.at(count, (u[y >= 0], y[y >= 0]), 1)
            for _ in range(10):
                n = 40000
                e = np.zeros((n, 4, 8)) + BASE + (rng.standard_normal((n, 8)) @ L["re_match"].T)[:, None]
                e += np.repeat(rng.standard_normal((n, 2, 8)) @ L["re_inn"].T, 2, axis=1) + rng.standard_normal((n, 4, 8)) @ L["re_bat"].T
                s = np.exp(e)
                like = np.exp((e * count).sum((1, 2)) - np.log1p(s.sum(2)) @ np.bincount(u, minlength=4) + 100)
                seen.append((like.sum(), np.einsum("i,ijk->jk", like, s / (1 + s.sum(2, keepdims=True))), np.einsum("i,ijk->jk", like, e)))
            total, p, e = (sum(x[k] for x in seen) for k in range(3))
            p, e = p / total, e / total
            np.testing.assert_allclose(rates, p[u], rtol=0.02)
            np.testing.assert_allclose(adds, (np.log(p / (1 - p.sum(1, keepdims=True))) - e)[u], atol=0.02)

    def test_what_the_swings_of_a_match_share_is_not_counted_twice(self):
        """600 made-up matches in which match, innings and man all swing. `settle` alone adds up what is unknown of each as if the others were
        known, and leaves the rates of an ordinary day too low; with the share that holds they come out nearer to the truth: the rates the
        matches were made with, and what their swings came to."""
        rng, balls = np.random.default_rng(2), 60
        C = {"re_match": spread(.25, .5, .3), "re_inn": spread(.25, .5, .3), "re_bat": spread(.35, .6, .4)}
        f, y = matches(rng, 600, balls, C, men=4)
        ten = {"wide": 0, "noball": 1, "byes": 2, "wicket": 3, "r1": 5, "r23": 6, "r4": 8, "r6": 9}
        out = np.where(y >= 0, np.array([ten[k] for k in swings.KINDS])[np.maximum(y, 0)], 10)
        out[(out == 10) & (rng.random(len(out)) < .01)] = NAMES.index("runout")    # an outcome that never happens has no level to settle
        f["y"] = np.array(FREE + [REF])[out]
        f["bat_team"], f["bowler"], f["over"] = f["inn"].astype(str), "b", 0
        D = Design()
        D.add("level", ["all"], "lv")
        cols = [np.zeros(len(f), int)]
        lam = dict(lv=1e-4, rm=10.0, ri=10.0, rbat=10.0, cs=1e6, rw=1.0, bat_wkt_mult=1.0)
        for b, key in (("re_match", "rm"), ("re_inn", "ri"), ("re_bat", "rbat")):
            code, names = pd.factorize(random_labels(f, b, lam))
            D.add(b, list(names), key)
            cols.append(code + D.blocks[b][0])
        D.add("cs", ["x|1"], "cs")
        n = len(f)
        X = sp.csr_matrix((np.ones(4 * n, np.float32), (np.tile(np.arange(n), 4), np.concatenate(cols))), shape=(n, D.p))
        F = PriorFitter(X, f["y"].to_numpy(), np.ones(n), D, lam, {"ridge_" + b: swings.widen(c) for b, c in C.items()})
        F.solve(None, 300, 1e-9)
        F.given = F.settle(F.W)
        at = [NAMES.index(k) for k in ("wide", "noball", "byes", "wicket", "r1", "r4", "r6")]
        true = (BASE + f.attrs["drawn"])[[0, 1, 2, 3, 4, 6, 7]] - np.log(.99)
        before = F.given[0, at] - true
        F.share = swings.share(F, f)
        self.assertTrue((F.share[at] < 1).all())
        self.assertEqual(F.share[NAMES.index("runout")], 1.0)                      # no swing of its own: nothing to correct
        F.given = F.settle(F.given)
        after = F.given[0, at] - true
        self.assertLess(np.abs(after).mean(), 0.8 * np.abs(before).mean())         # four seeds: .61 to .68
        self.assertLess(np.abs(after).mean(), 0.03)

    def test_the_slope_in_the_sizes(self):
        """The gradient a scoring step uses, against differences of the likelihood itself."""
        rng = np.random.default_rng(5)
        C = {"re_match": spread(.2, .15), "re_inn": spread(.2, .25), "re_bat": spread(.3)}
        f, y = matches(rng, 6, 80, C)
        w = np.where(f["match_id"] < 3, 1.0, 0.4)
        D = swings.Matches(np.tile(BASE, (len(f), 1)), y, f["match_id"], f["inn"], units(f, *C), w)
        run = lambda c: float(D.w @ D.run(c, rounds=25, tol=1e-10)[0])
        _, g, I, pinned = D.run(C, True, rounds=25, tol=1e-10)
        for t, b in enumerate(D.kinds):
            L, S = np.linalg.cholesky(C[b]), rng.normal(size=(8, 8))
            S = S + S.T
            up, down = (run({**C, b: L @ (np.eye(8) + h * S) @ L.T}) for h in (1e-4, -1e-4))
            self.assertAlmostEqual(-(up - down) / 2e-4, (g[t] * S).sum(), delta=0.02 * np.linalg.norm(g[t]) * np.linalg.norm(S))
        self.assertGreater(np.linalg.eigvalsh(I).min(), -1e-8)
        self.assertTrue((pinned > 0).all() and (pinned < D.n[:, None]).all())

    def test_the_belief_does_not_hold_the_sizes_down(self):
        """What a kind's outcomes are believed to do moves with its size, so the belief costs about as much at a quarter of the sizes as at four
        times them, and never less than nothing. (Until 23 December 2026 it lacked a term, and the search took every larger size for worse.)"""
        f, y = matches(np.random.default_rng(4), 30, 90, {"re_inn": spread(0.2)})
        D = swings.Matches(np.tile(BASE, (len(f), 1)), y, f["match_id"].astype(str), f["inn"], units(f, "re_match", "re_inn"))
        C, cost = {"re_match": spread(0.1, 0.2), "re_inn": spread(0.2)}, []
        for q in (0.25, 1.0, 4.0):
            nll, penalised, _ = swings.step(D, {b: q * c for b, c in C.items()})
            cost.append(penalised - nll)
        self.assertGreaterEqual(min(cost), 0.0)
        self.assertLess(max(cost) - min(cost), 60.0)                           # over 600 without that term

    def test_a_match_off_the_scale_is_taken_at_its_most_likely_swings(self):
        """Short matches with swings far wider than any real ones: the normal that is moved to the averaged posterior runs away in some."""
        f, y = matches(np.random.default_rng(1), 60, 40, {"re_inn": spread(0.9)}, men=4)
        D = swings.Matches(np.tile(BASE, (len(f), 1)), y, f["match_id"], f["inn"], units(f, "re_match", "re_inn", "re_bat"))
        for sd in (0.2, 0.9, 1.6):
            C = {b: spread(sd) for b in D.kinds}
            plain, (nll, g, _, pinned) = D.run(C, rounds=0)[0], D.run(C, 2)
            lost = D.lost > 0
            self.assertTrue(np.isfinite(nll).all() and np.isfinite(g).all() and (np.abs(nll - plain) < 4).all())
            np.testing.assert_allclose(nll[lost], plain[lost], rtol=1e-6)
            self.assertEqual((lost.any(), lost.all()), {0.2: (False, False), 0.9: (True, False), 1.6: (True, True)}.get(sd, lost.all()) if sd < 1.6 else (True, lost.all()))

    def test_the_gradient_alone_is_the_same(self):
        f, y = matches(np.random.default_rng(6), 20, 60, {"re_inn": spread(0.3)})
        D = swings.Matches(np.tile(BASE, (len(f), 1)), y, f["match_id"], f["inn"], units(f, "re_match", "re_inn", "re_bat"))
        C = {b: spread(0.2) for b in D.kinds}
        a, b = D.run(C, True), D.run(C, 2)
        for i in (0, 1, 3):
            np.testing.assert_allclose(a[i], b[i], rtol=1e-6, atol=1e-6)

    def test_what_fitting_the_rates_takes_from_the_swings_is_given_back(self):
        """Made-up matches of 160 men whose own levels are fitted to the same balls. Every man plays some 13 innings, so his level takes in a part of
        each day's luck: with the fitted rates a man's day comes out a tenth to a fifth less spread than with the rates the matches were made
        with. `refine` measures that on a world of its own making and gives it back."""
        rng, n, balls = np.random.default_rng(1), 260, 30
        f = pd.DataFrame({"match_id": np.repeat(np.arange(n), 8 * balls).astype(str), "inn": np.tile(np.repeat([1, 2], 4 * balls), n),
                          "batter": np.repeat(np.concatenate([rng.choice(160, 8, replace=False) for _ in range(n)]), balls).astype(str)})
        f["bat_team"], f["bowler"], f["over"] = f["inn"].astype(str), "b", 0
        D, cols = Design(), [np.zeros(len(f), int)]
        D.add("level", ["all"], "lv")
        D.add("cs", ["x|1"], "cs")
        lam = dict(lv=1e-4, ri=10.0, rbat=10.0, bat=10.0, cs=1e6, rw=1.0, bat_wkt_mult=1.0)
        for b, key in (("bat", "bat"), ("re_inn", "ri"), ("re_bat", "rbat")):
            code, names = pd.factorize(f["batter"] if b == "bat" else random_labels(f, b, lam))
            D.add(b, list(names), key)
            cols.append(code + D.blocks[b][0])
        X = sp.csr_matrix((np.ones(4 * len(f), np.float32), (np.tile(np.arange(len(f)), 4), np.concatenate(cols))), shape=(len(f), D.p))
        C = {"bat": spread(.3), "re_inn": spread(.15), "re_bat": spread(.2)}
        pri = {"ridge_" + b: swings.widen(c) for b, c in C.items()}
        make = lambda y, pri: PriorFitter(X, y, np.ones(len(f)), D, lam, pri)
        F, ten = make(np.zeros(len(f), np.int64), pri), {"wide": 0, "noball": 1, "byes": 2, "wicket": 3, "r1": 5, "r23": 6, "r4": 8, "r6": 9}
        W = np.zeros((D.p, 10))
        W[0] = np.log(.004 / .578)
        W[0, [ten[k] for k in swings.KINDS]] = BASE
        W[0, NAMES.index("r3")] = BASE[5] - 2
        for q in F.parts:
            if q.name[6:] in C:
                q.draw(rng, W)
        c, u = F.probs(W).cumsum(1), rng.random(len(f))
        f["y"] = np.where(c[:, -1] > u, np.array(FREE)[(c > u[:, None]).argmax(1)], REF)
        fit, known, quiet = swings.settled(make(f["y"].to_numpy(), pri), f, W), W.copy(), lambda s: None
        known[F.rows(["re_inn", "re_bat"])] = 0.0
        two, at = {b: C[b] for b in ("re_inn", "re_bat")}, [swings.KINDS.index(k) for k in ("wicket", "r1", "r23", "r4")]
        day = lambda C: np.log(np.diag(C["re_bat"]))[at] / 2
        true = day(swings.size(swings.layout(f, X @ known, np.ones(len(f)), list(two), lam), two, 5, say=quiet)[0])
        held = day(swings.size(swings.of_fit(fit, f), two, 5, say=quiet)[0])
        out = swings.refine(make, f, {k: c.tolist() for k, c in pri.items()}, W, 4, 1, quiet, seed=5)[0]
        mended = day({b: swings.narrow(out["ridge_" + b]) for b in two})
        self.assertLess((held - true).mean(), -0.10)
        self.assertLess(abs((mended - true).mean()), 0.05)
        self.assertEqual(out["ridge_bat"], pri["ridge_bat"].tolist())              # nobody else's size changes

    def test_a_made_up_world(self):
        """Men and swings anew, everything else and the outcomes' overall rates as they were."""
        rng, n = np.random.default_rng(9), 6000
        f = pd.DataFrame({"match_id": np.arange(n) // 60, "inn": 1})
        D = Design()
        for b, m, key in (("level", 1, "lv"), ("io", 6, "io"), ("bat", 50, "bat"), ("re_inn", n // 60, "ri"), ("cs", 1, "cs")):
            D.add(b, ["all"] if b == "level" else ["x|1"] if b == "cs" else [str(i) for i in range(m)], key)
        cols = [np.zeros(n, int), 1 + rng.integers(0, 6, n), 7 + rng.integers(0, 50, n), 57 + f["match_id"].to_numpy()]
        X = sp.csr_matrix((np.ones(4 * n, np.float32), (np.tile(np.arange(n), 4), np.concatenate(cols))), shape=(n, D.p))
        y = np.where(rng.random(n) < .4, REF, rng.choice(FREE, n))
        F = PriorFitter(X, y, np.ones(n), D, dict(lv=1e-4, io=1.0, bat=4.0, ri=25.0, cs=1e6, rw=1.0, bat_wkt_mult=1.0))
        F.given = np.zeros((D.p, 10))
        F.given[1:7] = rng.normal(0, .3, (6, 10))
        z, W = swings.made_up(F, 1)
        np.testing.assert_array_equal(W[1:7], F.given[1:7])
        self.assertAlmostEqual(W[7:57].std(), 0.5, delta=0.06)
        self.assertAlmostEqual(W[57:-1].std(), 0.2, delta=0.02)
        np.testing.assert_allclose(F.probs(W).mean(0), [(y == k).mean() for k in FREE], atol=1e-6)
        np.testing.assert_allclose([(z == k).mean() for k in FREE], [(y == k).mean() for k in FREE], atol=0.015)
        self.assertEqual(set(z) - {*FREE, REF}, set())
        self.assertTrue((swings.made_up(F, 1)[0] == z).all() and (swings.made_up(F, 2)[0] != z).any())

    def test_new_kinds_start_from_their_relations(self):
        c = np.eye(10).tolist()
        pri = {"ridge_re_inn": c, "ridge_re_bowl": c, "ridge_bat": c}
        blocks = dict.fromkeys(("re_inn", "re_late", "re_stage", "re_bowl", "re_spell", "bat"))
        q = {b: np.asarray(x)[0, 0] for b, x in swings.started(pri, blocks).items()}
        self.assertEqual({b: round(x, 9) for b, x in q.items()}, {"ridge_re_inn": 0.3, "ridge_re_late": 0.3, "ridge_re_stage": 0.6, "ridge_re_bowl": 1.0,
                                                                  "ridge_re_spell": 0.5, "ridge_bat": 1.0})
        self.assertEqual(pri["ridge_re_inn"], c)                               # what was handed in stays as it was
        full = swings.started(pri, blocks)
        self.assertEqual(swings.started(full, blocks), full)                   # and sizes that are there are left alone

    def test_known_sizes_come_back(self):
        rng = np.random.default_rng(11)
        C = {"re_match": spread(.35, .20, .25), "re_inn": spread(.2, .3), "re_bat": spread(.45, .3)}
        f, y = matches(rng, 120, 250, C)
        D = swings.Matches(np.tile(BASE, (len(f), 1)), y, f["match_id"], f["inn"], units(f, *C))
        start = {b: 0.09 * np.eye(8) for b in C}
        got, nll = swings.size(D, start, rounds=12, say=lambda s: None)
        self.assertLess(nll, float(D.run(start)[0].sum()) - 100)
        self.assertLess(nll, float(D.run(C)[0].sum()) + 10)                        # at least about as likely as the truth
        at = [swings.KINDS.index(n) for n in ("r1", "r4")]                         # what this many deliveries can say
        for b in C:
            np.testing.assert_allclose(np.sqrt(np.diag(got[b]))[at], np.sqrt(np.diag(C[b]))[at], atol=0.07, err_msg=b)

    def test_a_kind_without_swings_shrinks(self):
        rng = np.random.default_rng(13)
        C = {"re_match": spread(.3), "re_inn": spread(.3)}
        f, y = matches(rng, 100, 200, {"re_match": C["re_match"]})
        D = swings.Matches(np.tile(BASE, (len(f), 1)), y, f["match_id"], f["inn"], units(f, *C))
        got, _ = swings.size(D, C, rounds=10, say=lambda s: None)
        at = swings.KINDS.index("r1")
        self.assertLess(got["re_inn"][at, at], 0.12 ** 2)
        self.assertAlmostEqual(np.sqrt(got["re_match"][at, at]), 0.3, delta=0.07)


if __name__ == "__main__":
    unittest.main()
