"""Draws against the market: the noise tests, the stacking, and the two candidate fixes (synthetic data)."""
import unittest

import numpy as np
import pandas as pd

try:
    from models.intl.backtest import scoring
    from models.intl.market import draw_fix as X
    from models.intl.market import draws as D
except ImportError:
    D = None


def frame(n=120, seed=0, folds=("h2019a", "f2019", "h2020a", "f2020", "h2023a", "f2023")):
    r = np.random.default_rng(seed)
    d = r.uniform(0.03, 0.35, n)
    a = (1 - d) * r.uniform(0.2, 0.8, n)
    res = np.where(r.random(n) < d, "draw", np.where(r.random(n) < a / (1 - d), "A", "B"))
    F = pd.DataFrame(dict(match_id=[str(i) for i in range(n)], date=pd.date_range("2019-01-05", periods=n, freq="20D"),
                          fold=np.repeat(folds, n // len(folds)), A="India", B="England", country=np.where(np.arange(n) % 2, "India", "England"),
                          res=res, p_A=a, p_B=1 - d - a, p_draw=d, q_A=a, q_B=1 - d - a, q_draw=d))
    F["drawn"] = (F["res"] == "draw").astype(float)
    return F


@unittest.skipIf(D is None, "model dependencies not installed")
class Noise(unittest.TestCase):
    def test_count_distribution_matches_the_binomial(self):
        from scipy.stats import binom
        f = D.pb_pmf(np.full(12, 0.2))
        self.assertAlmostEqual(f.sum(), 1.0)
        np.testing.assert_allclose(f, binom.pmf(np.arange(13), 12, 0.2), atol=1e-12)

    def test_p_value_is_two_sided_and_exact(self):
        p = np.full(10, 0.1)                       # expectation 1
        self.assertAlmostEqual(D.pb_pvalue(p, 1), 1.0)
        f = D.pb_pmf(p)
        self.assertAlmostEqual(D.pb_pvalue(p, 3), f[3:].sum())           # 0 is only 1 from the expectation, 3 is 2 away
        self.assertAlmostEqual(D.pb_pvalue(p, 0), f[0] + f[2:].sum())
        self.assertLess(D.pb_pvalue(np.full(42, 0.09), 12), 0.01)

    def test_scan_allows_for_having_picked_the_block(self):
        p = np.full(200, 0.1)
        y = np.zeros(200)
        y[::10] = 1                                # exactly as said everywhere ...
        y[-20:-12] = 1                             # ... but the last 20 hold 8 more
        last, mx, pv = D.scan_pvalue(p, y, 20, n_sim=4000)
        self.assertAlmostEqual(last, y[-20:].sum() - 2.0)
        self.assertAlmostEqual(mx, last)
        self.assertLess(pv, 0.01)
        calm = np.zeros(200)
        calm[::10] = 1
        calm[-1] = 1
        self.assertGreater(D.scan_pvalue(p, calm, 20, n_sim=4000)[2], 0.5)
        self.assertGreater(D.scan_pvalue(p, calm, 20, n_sim=4000)[2], D.pb_pvalue(p[-20:], calm[-20:].sum()) / 2)

    def test_max_surplus_handles_many_simulations(self):
        y = np.array([[1, 0, 0, 1, 1], [0, 0, 0, 0, 0]], float)
        np.testing.assert_allclose(D.max_surplus(y, np.full(5, 0.2), 2), [1.6, -0.4])


@unittest.skipIf(D is None, "model dependencies not installed")
class Scores(unittest.TestCase):
    def test_draw_losses(self):
        ll, br = D.draw_losses([0.2, 0.2], [1, 0])
        np.testing.assert_allclose(ll, [-np.log(0.2), -np.log(0.8)])
        np.testing.assert_allclose(br, [0.64, 0.04])

    def test_new_draw_keeps_the_two_way_price(self):
        a, b, d = D.with_draw([0.6], [0.3], [0.25])
        self.assertAlmostEqual(float((a + b + d)[0]), 1.0)
        self.assertAlmostEqual(float((a / (a + b))[0]), 0.6 / 0.9)
        self.assertAlmostEqual(float(d[0]), 0.25)

    def test_three_way_change_is_the_draw_only_change(self):
        F = frame()
        new = np.clip(F["p_draw"].to_numpy() * 1.4, 0.01, 0.9)
        res = F["res"].to_numpy()
        three = lambda dd: scoring.ll3_each(*D.with_draw(F["p_A"], F["p_B"], dd), res)
        d3 = three(new) - three(F["p_draw"].to_numpy())
        d1 = D.draw_losses(new, F["drawn"])[0] - D.draw_losses(F["p_draw"], F["drawn"])[0]
        np.testing.assert_allclose(d3, d1, atol=1e-9)

    def test_stack_finds_the_forecaster_that_knows(self):
        r = np.random.default_rng(1)
        true = r.uniform(0.05, 0.5, 600)
        y = (r.random(600) < true).astype(float)
        noise = r.uniform(0.05, 0.5, 600)
        a, c = D.draw_stack([noise], y, loo=False), D.draw_stack([noise, true], y, loo=False)
        b = D.draw_stack([true], y, loo=False)
        self.assertLess(D.lr_p(a, c), 0.001)                  # the true chance adds to the noise
        self.assertGreater(D.lr_p(b, c), 0.01)                # the noise adds nothing to the true chance
        self.assertAlmostEqual(c["coef"][2], 1.0, delta=0.35)
        self.assertAlmostEqual(c["coef"][1], 0.0, delta=0.35)

    def test_leave_one_out_is_never_better_than_in_sample_on_average(self):
        F = frame(60)
        s = D.draw_stack([F["p_draw"]], F["drawn"])
        self.assertEqual(len(s["loo"]), 60)
        self.assertGreaterEqual(s["loo"].mean(), s["ins"].mean())

    def test_average_logodds(self):
        self.assertAlmostEqual(float(D.average_logodds(0.2, 0.2)), 0.2)
        self.assertAlmostEqual(float(D.average_logodds(0.1, 0.4, 1.0)), 0.1)
        v = float(D.average_logodds(0.1, 0.4))
        self.assertAlmostEqual(np.log(v / (1 - v)), (np.log(1 / 9) + np.log(4 / 6)) / 2)


@unittest.skipIf(D is None, "model dependencies not installed")
class Fixes(unittest.TestCase):
    def results(self):
        rows = [("England", "2015-06-01", 1), ("England", "2016-06-01", 0), ("England", "2018-12-29", 1),
                ("India", "2010-01-01", 1), ("India", "2017-01-01", 0), ("India", "2018-01-01", 0)]
        m = pd.DataFrame(rows, columns=["country", "date", "drawn"])
        m["date"] = pd.to_datetime(m["date"])
        m["last_date"] = m["date"] + pd.Timedelta(days=4)
        return m.assign(drawn=m["drawn"].astype(float))

    def test_host_record_uses_only_finished_tests_inside_the_window(self):
        h, g = X.host_rates(self.results(), "2019-01-01", years=8, k=20)
        # the England Test of 29 December ends on 2 January: not known at the cut-off. India's 2010 Test is too old.
        self.assertAlmostEqual(g, 1 / 4)
        self.assertAlmostEqual(h["England"], (1 + 20 * 0.25) / (2 + 20))
        self.assertAlmostEqual(h["India"], (0 + 20 * 0.25) / (2 + 20))
        h2, _ = X.host_rates(self.results(), "2019-01-03")
        self.assertGreater(h2["England"], h["England"])
        with self.assertRaises(ValueError):
            X.host_rates(self.results(), "2001-01-01")

    def test_blend_weights(self):
        d = np.array([0.05, 0.3])
        np.testing.assert_allclose(X.blend(d, 0.2, 0.0), d)
        np.testing.assert_allclose(X.blend(d, 0.2, 1.0), [0.2, 0.2])
        self.assertTrue(0.05 < X.blend(d, 0.2)[0] < 0.2 < X.blend(d, 0.2)[1] < 0.3)

    def test_f1_freezes_the_record_at_the_cut_off(self):
        F = frame()
        m = self.results()
        rate, p, q = X.f1(F, m)
        first = F["fold"] == "h2019a"
        self.assertEqual(len(set(np.round(rate[first & (F["country"] == "England")], 9))), 1)
        later = m.assign(drawn=np.where(m["date"] >= "2018-12-01", 0.0, m["drawn"]))      # a result not known on 1 January 2019
        np.testing.assert_allclose(X.f1(F, later)[0][first], rate[first])
        np.testing.assert_allclose(p, X.blend(F["p_draw"].to_numpy(), rate))
        live = X.f1(F, m, live=True)[0]
        self.assertFalse(np.allclose(live[first], rate[first]))

    def test_f2_keeps_early_folds_and_never_looks_ahead(self):
        F = frame()
        fl = list(pd.unique(F["fold"]))
        p, q, C = X.f2(F, fl)
        early = F["fold"].isin(fl[:3]).to_numpy()              # 20 Tests a fold: 60 earlier Tests from the fourth fold on
        np.testing.assert_allclose(p[early], F.loc[early, "p_draw"])
        self.assertEqual(C[fl[2]], [0.0, 1.0])
        self.assertNotEqual(C[fl[3]], [0.0, 1.0])
        G = F.copy()
        last = (G["fold"] == fl[-1]).to_numpy()
        G.loc[last, "drawn"] = 1.0                             # change the last fold's results
        p2, _, C2 = X.f2(G, fl)
        np.testing.assert_allclose(p2, p)
        self.assertEqual(C2, C)

    def test_f2_minimum_sets_how_many_folds_stay_unchanged(self):
        F = frame()
        fl = list(pd.unique(F["fold"]))
        p, _, C = X.f2(F, fl, min_fit=40)                      # 40 earlier Tests from the third fold on
        self.assertEqual([f for f in fl if C[f] == [0.0, 1.0]], fl[:2])
        np.testing.assert_allclose(X.f2(F, fl, min_fit=X.MIN_FIT)[0], X.f2(F, fl)[0])
        late = F["fold"].isin(fl[3:]).to_numpy()               # folds fitted under both minimums get the same fit
        np.testing.assert_allclose(p[late], X.f2(F, fl)[0][late])

    def test_fitted_f1_never_looks_ahead(self):
        F = frame()
        fl = list(pd.unique(F["fold"]))
        rate = np.full(len(F), 0.15)
        p, _, W = X.fitted_f1(F, rate, fl)
        self.assertEqual(W[fl[0]], [0.5, 0.5])
        G = F.copy()
        G.loc[(G["fold"] == fl[-1]).to_numpy(), "drawn"] = 1.0
        np.testing.assert_allclose(X.fitted_f1(G, rate, fl)[0], p)

    def test_score_applies_the_pass_rule(self):
        F = frame(240, seed=3)
        P = F.iloc[-40:].assign(toss=True, mkt_d=lambda x: x["p_draw"], mkt_two=0.5, mod_d=lambda x: x["q_draw"],
                                mod_A=lambda x: x["q_A"], mod_B=lambda x: x["q_B"])
        same = X.score_one(F, P, F["p_draw"].to_numpy(), F["q_draw"].to_numpy(), "same")
        self.assertEqual(same["minus_simulator"]["mean"], 0.0)
        self.assertFalse(same["passes"])                       # no gain is not a pass
        worse = np.full(len(F), 0.9)
        bad = X.score_one(F, P, worse, worse, "worse")
        self.assertGreater(bad["minus_simulator"]["lo"], 0)
        self.assertFalse(bad["passes"])
        truth = np.where(F["drawn"] == 1, 0.9, 0.02)           # a forecast that knows the results passes every rule
        good = X.score_one(F, P, truth, truth, "oracle")
        self.assertTrue(good["passes"])
        self.assertAlmostEqual(good["three_way"] - good["three_way_simulator"], good["minus_simulator"]["mean"])


@unittest.skipIf(D is None, "model dependencies not installed")
class Priced(unittest.TestCase):
    def test_consensus_draw_and_the_toss_rule(self):
        F = frame(12)
        F["q_draw"] = F["p_draw"] + 0.01

        def row(mid, source, age, pd_, state="close"):
            return dict(match_id=mid, source=source, state=state, structure="three_binary", team1="England", team2="India",
                        p_team1=0.3, p_team2=1 - 0.3 - pd_, p_draw=pd_, p_team1_two_way=0.3 / (1 - pd_), p_team1_half=np.nan,
                        raw_team1=0.3, raw_team2=1 - 0.3 - pd_, raw_draw=pd_, spread=0.01, age_min=age)
        prices = pd.DataFrame([row("0", "kalshi", 5, 0.20), row("0", "polymarket", 10, 0.10), row("0", "coral", 600, 0.50),
                               row("1", "polymarket", 600, 0.12), row("1", "coral", 600, 0.18), row("2", "kalshi", 5, 0.3, "h24")])
        P = D.priced(F, prices, "close")
        self.assertEqual(P["match_id"].tolist(), ["0", "1"])
        self.assertAlmostEqual(P.loc[0, "mkt_d"], 0.15)                   # the stale book is left out once a price saw the toss
        self.assertAlmostEqual(P.loc[0, "mod_d"], F.loc[0, "q_draw"])     # ... and the model's toss-known chance is used
        self.assertAlmostEqual(P.loc[1, "mkt_d"], 0.15)
        self.assertAlmostEqual(P.loc[1, "mod_d"], F.loc[1, "p_draw"])
        # oriented to side A (India): 1 - England's two-way, the median of the two feeds that saw the toss
        self.assertAlmostEqual(P.loc[0, "mkt_two"], (0.5 / 0.8 + 0.6 / 0.9) / 2)
        self.assertEqual(D.priced(F, prices, "h24")["match_id"].tolist(), ["2"])


if __name__ == "__main__":
    unittest.main()
