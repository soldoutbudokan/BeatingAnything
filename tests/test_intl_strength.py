"""Team strength and home edge (models/intl/strength): the residual algebra, the walk-forward rule, the margin
rating and the harness hook, on small synthetic inputs (no fitted data or node needed)."""
import unittest

import numpy as np
import pandas as pd

from models.intl.backtest import simulate
from models.intl.strength import hooks, offsets as O
from models.intl.strength import ratings as RT


def innings(rng, n_matches=120, teams=("X", "Y", "Z"), bat=None, home_scale=1.0, start="2023-01-01"):
    """Synthetic innings whose residuals follow r = G (bat[T] + conc[U]) + (home_scale - 1) h + noise."""
    bat = bat or {}
    rows, d0 = [], pd.Timestamp(start)
    for k in range(n_matches):
        a, b = rng.choice(teams, 2, replace=False)
        date = d0 + pd.Timedelta(days=7 * k)
        for i, (t, u) in enumerate(((a, b), (b, a), (a, b), (b, a))):
            G = np.array([[180.0, -25.0], [-2.5, 8.0]])
            edge = 1.0 if t == a else -1.0
            h = edge * np.array([4.0, -0.5])
            z = np.asarray(bat.get(t, (0.0, 0.0)))
            mu = G @ z + (home_scale - 1) * h
            V = np.array([[900.0, -10.0], [-10.0, 1.5]])
            r = mu + rng.multivariate_normal([0, 0], V)
            rows.append(dict(match_id=str(k), inn=i + 1, bat=t, bowl=u, date=date, country=a, n=150.0, runs=250 + r[0], xr=250.0,
                             w=8 + r[1], xw=8.0, vr=V[0, 0], vw=V[1, 1], vrw=V[0, 1], g_rr=G[0, 0], g_rw=G[0, 1], g_wr=G[1, 0],
                             g_ww=G[1, 1], h_r=h[0], h_w=h[1], edge=edge, fold="h2023a", held=True))
    inn = pd.DataFrame(rows)
    m = inn.drop_duplicates("match_id")[["match_id", "date"]].assign(last_date=lambda x: x["date"] + pd.Timedelta(days=4))
    return inn, m


class ResidualAlgebra(unittest.TestCase):
    def test_solve_recovers_team_offsets_and_home_scale(self):
        rng = np.random.default_rng(0)
        inn, _ = innings(rng, 400, bat={"X": (0.08, -0.10)}, home_scale=0.4)
        teams = ["X", "Y", "Z"]
        G, Om, r, h = O.arrays(inn, S=np.zeros((2, 2)))
        X = O.design(inn, teams, G, h)
        th, C = O.solve(X, np.linalg.inv(Om), r, np.ones(len(inn)), O.prior_prec(3) * 1e-6)
        self.assertAlmostEqual(1 + th[2], 0.4, delta=0.15)
        adj = O.team_adj(th, teams, "X", "Y") - O.team_adj(th, teams, "Y", "X")
        np.testing.assert_allclose(adj, [0.08, -0.10], atol=0.04)

    def test_team_adj_sums_level_bat_and_conceding(self):
        teams = ["X", "Y"]
        th = np.zeros(3 + 8)
        th[0:2] = [0.01, 0.02]
        th[3:5] = [0.1, 0.0]       # X batting
        th[3 + 4 + 2:3 + 4 + 4] = [0.0, 0.3]   # Y conceding
        np.testing.assert_allclose(O.team_adj(th, teams, "X", "Y"), [0.11, 0.32])
        np.testing.assert_allclose(O.team_adj(th, teams, "Q", "R"), [0.01, 0.02])   # unknown sides: level only


class WalkForward(unittest.TestCase):
    def test_a_match_never_sees_itself_or_a_match_still_in_play(self):
        rng = np.random.default_rng(1)
        inn, m = innings(rng, 60)
        th, teams = O.walk(inn, inn.iloc[:0], m, prior=1.0)
        inn2 = inn.copy()
        late = inn2["date"] >= inn2["date"].iloc[len(inn2) // 2]
        inn2.loc[late, "runs"] += 500.0   # change every result from the middle on
        th2, _ = O.walk(inn2, inn2.iloc[:0], m, prior=1.0)
        first_late = inn2.loc[late, "match_id"].iloc[0]
        for mid in inn.loc[~late, "match_id"].unique():
            np.testing.assert_allclose(th[mid], th2[mid])
        np.testing.assert_allclose(th[first_late], th2[first_late])   # its own result is not used
        self.assertFalse(np.allclose(th[inn.loc[late, "match_id"].iloc[-1]], th2[inn.loc[late, "match_id"].iloc[-1]]))


class Live(unittest.TestCase):
    def test_live_options_ignore_matches_after_the_date_and_find_the_stronger_side(self):
        try:
            from models.intl.strength import live
        except ImportError as e:   # the fit code needs numba, which CI does not install
            self.skipTest(f"model dependencies not installed: {e}")
        rng = np.random.default_rng(3)
        inn, _ = innings(rng, 300, bat={"X": (0.10, -0.12)})
        tbl = live.fit(inn, "2030-01-01")
        o = live.options(tbl, "X", "Y")
        self.assertGreater(o["teamAdj"]["A"][0] - o["teamAdj"]["B"][0], 0.03)
        self.assertLess(o["teamAdj"]["A"][1] - o["teamAdj"]["B"][1], -0.03)
        early = live.fit(inn, inn["date"].iloc[40])
        changed = inn.copy()
        changed.loc[changed["date"] >= inn["date"].iloc[40] - pd.Timedelta(days=5), "runs"] += 300
        np.testing.assert_allclose(live.fit(changed, inn["date"].iloc[40])["theta"], early["theta"])


class MarginRating(unittest.TestCase):
    def test_a_result_counts_only_after_the_match_ends(self):
        m = pd.DataFrame({"date": pd.to_datetime(["2020-01-01", "2020-01-03", "2020-01-10"]),
                          "last_date": pd.to_datetime(["2020-01-05", "2020-01-07", "2020-01-14"]),
                          "A": ["X", "X", "X"], "B": ["Y", "Y", "Y"], "home": [None, None, None], "sA": [1.0, 1.0, 1.0]})
        d, _ = RT.run(m, np.array([0.5, 0.5, 0.5]), K=0.1, H=0.0)
        self.assertEqual(d[1], 0.0)        # match 1 still in play when match 2 starts
        self.assertAlmostEqual(d[2], 0.18)   # both earlier results applied: +0.05 each way, then +0.04


class Hooks(unittest.TestCase):
    def test_job_edit_sets_options_on_both_runs_and_default_is_untouched(self):
        rows = pd.DataFrame([{"match_id": "7", "A": "X", "B": "Y"}])
        jobs = [{"id": "7", "opts": {"home": "A"}}, {"id": "7|toss", "opts": {"home": "A", "batFirst": "A"}}]
        self.assertIs(simulate.apply_job_edit(jobs, rows, "h2023a", None), jobs)
        seen = []
        out = simulate.apply_job_edit([dict(j, opts=dict(j["opts"])) for j in jobs], rows, "h2023a",
                                      lambda j, r, f: seen.append((r["match_id"], r["variant"], f)) or hooks.deriv(j, r, f), "v")
        self.assertEqual(seen, [("7", "v", "h2023a")] * 2)
        for j in out:
            np.testing.assert_allclose(j["opts"]["teamAdj"]["A"], hooks.DX / 2 * hooks.U)
            np.testing.assert_allclose(j["opts"]["teamAdj"]["B"], -hooks.DX / 2 * hooks.U)
        self.assertAlmostEqual(float(np.dot([0.934, -0.969], hooks.U)), 1.0, places=2)


if __name__ == "__main__":
    unittest.main()
