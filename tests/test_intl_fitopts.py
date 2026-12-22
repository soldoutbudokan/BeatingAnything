"""Stream 8 options of the Test ball model: Huber and extra random walks, named steps from the breaks file, the
player-recent window, the outcome screen and the registered variants. Synthetic inputs; the one check on real
data skips when the processed frame is not there."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl import tune
from models.intl.backtest import variants

try:
    import scipy.sparse as sp
    from models.intl.fit import KM, Design, RWFitter, fit_idx, rw_pairs, rw_walk, step_defs, steps_on
except ImportError:  # numba is not in the locked test requirements
    RWFitter = None

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipIf(RWFitter is None, "numba / scipy not installed")
class Walks(unittest.TestCase):
    def toy(self, **extra):
        D = Design()
        D.add("io", ["a", "b"], "l0")
        D.add("gs", ["2024", "2025", "2026"], "gs")
        D.add("cs", ["A|1", "A|2", "B|1", "B|2", "B|3"], "cs")
        D.add("ha_y", ["2024", "2024_spin", "2025", "2025_spin", "2026", "2026_spin"], "l0")
        D.add("ts_bat", ["X|2025", "X|2026", "Y|2025", "Y|2026"], "ts")
        rng = np.random.default_rng(0)
        n = 400
        X = sp.csr_matrix((rng.random((n, D.p)) < 0.3).astype(np.float32))
        lam = dict(l0=1.0, gs=20.0, cs=200.0, rw=3000.0, rw_ha=500.0, ts=10.0, rw_ts=800.0, **extra)
        return D, RWFitter(X, rng.integers(0, KM + 1, n), np.ones(n), D, lam), lam

    def test_new_walk_blocks_pair_within_groups(self):
        D, fitr, lam = self.toy()
        prev, cur, key, blk = rw_walk(D.blocks)
        oh, ot = D.blocks["ha_y"][0], D.blocks["ts_bat"][0]
        ha = sorted((int(a - oh), int(b - oh)) for a, b, k in zip(prev, cur, blk) if k == "ha_y")
        self.assertEqual(ha, [(0, 2), (1, 3), (2, 4), (3, 5)])   # edge to edge, spin to spin, year after year
        ts = [(int(a - ot), int(b - ot)) for a, b, k in zip(prev, cur, blk) if k == "ts_bat"]
        self.assertEqual(ts, [(0, 1), (2, 3)])   # never from team X to team Y
        self.assertEqual(len(rw_pairs(D.blocks)), 3)
        lam_of = dict(zip(blk, fitr.rw_l[:, 0]))
        self.assertEqual((lam_of["cs"], lam_of["ha_y"], lam_of["ts_bat"], lam_of["gs"]), (3000.0, 500.0, 800.0, 3000.0))
        self.assertTrue((fitr.pen[cur] == 0).all() and fitr.pen[D.blocks["ts_bat"][0], 0] == 10.0)
        self.assertIsNone(fitr.hub)

    def test_huber_is_quadratic_inside_the_knee_and_linear_outside(self):
        D, quad, _ = self.toy()
        _, hub, _ = self.toy(huber_cs=0.05)
        W = np.random.default_rng(1).normal(0, 0.01, (D.p, KM))   # every step inside the knee
        l0, g0 = quad.fg(W.ravel())
        l1, g1 = hub.fg(W.ravel())
        self.assertAlmostEqual(l0, l1, places=6)
        np.testing.assert_allclose(g0, g1, atol=1e-9)
        o = D.blocks["cs"][0]
        W[o + 1] += 1.0   # A|1 -> A|2 jumps by 1 on every class
        l0, _ = quad.fg(W.ravel())
        l1, g1 = hub.fg(W.ravel())
        self.assertLess(l1, l0 - 0.5 * 3000 * KM * 0.8)
        th = W.ravel().copy()
        for j in (o * KM, (o + 1) * KM + 3, D.blocks["ha_y"][0] * KM + 1):   # finite differences
            e = np.zeros_like(th)
            e[j] = 1e-5
            num = (hub.fg(th + e)[0] - hub.fg(th - e)[0]) / 2e-5
            self.assertAlmostEqual(num, g1[j], delta=1e-3 * max(1, abs(num)))

    def test_huber_on_team_walk_only_leaves_host_walk_quadratic(self):
        D, fitr, _ = self.toy(huber_ts=0.1)
        _, _, _, blk = rw_walk(D.blocks)
        self.assertTrue(np.isinf(fitr.hub[blk == "cs"]).all() and (fitr.hub[blk == "ts_bat"] == 0.1).all())


@unittest.skipIf(RWFitter is None, "numba / scipy not installed")
class StepsAndWindows(unittest.TestCase):
    def test_steps_come_from_the_breaks_file(self):
        d = step_defs()
        self.assertEqual(d["H15"], dict(kind="bat", who="England", date="2022-06-02", name=d["H15"]["name"]))
        self.assertEqual((d["H13"]["kind"], d["H13"]["who"], d["H13"]["date"]), ("host", "Pakistan", "2024-10-15"))
        self.assertEqual((d["H11"]["kind"], d["H11"]["who"]), ("host", "India"))
        self.assertNotIn("H01", d)   # 'host: Australia (ball)': a ball change, never a step
        self.assertNotIn("H10", d)   # global

    def test_a_new_break_is_a_data_entry(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "b.json"
            p.write_text(json.dumps({"hypotheses": [{"id": "X1", "date": "2030-01-01", "scope": "team: Ireland bowling", "name": "n"}]}))
            self.assertEqual(step_defs(p)["X1"]["kind"], "bowl")
        self.assertEqual(steps_on({"bat": 1, "step_H15": 3.0, "step_H13": 5.0}), ["H13", "H15"])

    def test_recent_window_is_set_only_when_asked(self):
        f = pd.DataFrame({"batter": ["a"], "bowler": ["b"], "venue": ["v"], "country": ["c"], "comp_season": ["c|1"],
                          "year": ["2020"], "bat_team": ["T"], "bowl_team": ["U"]})
        self.assertNotIn("recent_from", fit_idx(f, {"bat": 40}, pd.Timestamp("2024-01-01")))
        idx = fit_idx(f, {"bat_recent": 40, "recent_yrs": 2.0}, pd.Timestamp("2024-01-01"))
        self.assertEqual(idx["recent_from"], "2022-01-01")


class OutcomeScreen(unittest.TestCase):
    def resid(self, gap_true=0.3, n_match=200, seed=0):
        """Per-ball rows of matches between H (home) and V where the model expects H and V to be level."""
        rng = np.random.default_rng(seed)
        rows = []
        for m in range(n_match):
            for team, opp, home, rate in (("H", "V", True, np.exp(gap_true / 2)), ("V", "H", False, np.exp(-gap_true / 2))):
                n = 600
                rows.append(pd.DataFrame({"fold": "f" + str(m % 2), "match_id": f"m{m}", "bat_team": team, "bowl_team": opp,
                                          "bat_home": home, "bowl_home": not home, "runs_total": rng.poisson(0.5 * rate, n),
                                          "w": (rng.random(n) < 0.017).astype(float), "xr": 0.5, "xw": 0.017, "ll": 1.0}))
        return pd.concat(rows, ignore_index=True)

    def test_home_error_shows_a_missed_home_edge(self):
        r = self.resid()
        sides = tune.side_table(r)
        m = tune.match_table(sides, {f"m{k}": "H" if k % 3 else "V" for k in range(200)})
        self.assertTrue((m["A"] == "H").all() and np.allclose(m["xgap"], 0))
        st = tune.screen_stats(m, sides)
        self.assertGreater(st["home"], 0.15)   # home sides beat an expectation that gave them nothing
        self.assertEqual(st["decided"], 200)
        self.assertAlmostEqual(st["ball_ll"], 1.0)
        self.assertGreater(st["team_rms"], 0.1)

    def test_paired_difference_against_a_reference(self):
        r = self.resid()
        m, _ = tune.match_table(tune.side_table(r)), None
        better = m.assign(xgap=m["gap"] * 0.9)
        d, se = tune.paired(better, m, "se")
        self.assertLess(d, 0)
        self.assertGreater(se, 0)
        dl, _ = tune.paired(m.assign(ll=m["ll"] + m["n"] * 0.01), m, "ll")
        self.assertAlmostEqual(dl, 0.01)


@unittest.skipIf(RWFitter is None, "numba / scipy not installed")
class DebutPrior(unittest.TestCase):
    def test_debutant_prior_uses_the_ages_debutants_have(self):
        from types import SimpleNamespace
        from models.intl import ratings
        from models.intl.config import AGE_LABELS, K, ROLES_BAT, ROLES_BOWL
        na, ne = len(AGE_LABELS), 3
        age = np.zeros((na, K))
        age[:-1, 3] = -0.3   # every known age: fewer wickets; 'unknown' stays 0
        blk = {"bat_age": age, "bowl_age": np.vstack([age, age]), "bat_role": np.zeros((len(ROLES_BAT), K)), "bowl_role": np.zeros((6, K)),
               "bat_exp": np.zeros((len(ROLES_BAT) * ne, K)), "bowl_exp": np.zeros((6 * ne, K))}
        M = SimpleNamespace(fmt=SimpleNamespace(exp_edges=[0, 1, 2], ref_since="2020-01-01"), blocks=blk, blk=lambda n, sd=False: blk.get(n))
        M.exp_term = lambda side, role, e: ratings.Model.exp_term(M, side, role, e)
        M.role_term = lambda side, role: ratings.Model.role_term(M, side, role)
        n = 1000
        f = pd.DataFrame({"date": pd.Timestamp("2024-01-01"), "exp_bat_row": 0, "exp_bowl_row": 0, "role_bat_row": np.arange(n) % len(ROLES_BAT),
                          "role_bowl_row": np.arange(n) % 6, "age_bat_b": 3, "age_bowl_b": 4,
                          **{c: 0 for c in ("xb_b", "xb_a", "xb_o", "xw_b", "xw_a", "xw_o")}})
        pb, pw = ratings.debut_priors(M, f)
        self.assertEqual(set(pb), set(ROLES_BAT))
        self.assertEqual(set(pw), set(ROLES_BOWL))
        self.assertAlmostEqual(pb["open"][3], -0.3)
        self.assertAlmostEqual(pw["spin_front"][3], -0.3)


class Variants(unittest.TestCase):
    def test_every_variant_resolves_and_baseline_is_pinned(self):
        fp = variants.fingerprint(variants.get("baseline"))
        self.assertEqual(json.loads(fp), {"fmt": {}, "half_life": 14.0, "lam": variants.BASE_LAM})
        adopted = json.loads((ROOT / "models/intl/static/hyper_test.json").read_text())
        self.assertEqual((adopted["half_life"], adopted["lam"]), (14.0, variants.BASE_LAM))   # adopted file untouched
        for name in variants.VARIANTS:
            H, lam = variants.hyper_of(variants.get(name))
            self.assertGreater(H, 0)
            self.assertTrue(all(isinstance(v, (int, float)) for v in lam.values()), name)

    def test_rescaling_keeps_the_prior_against_the_data(self):
        r = variants.rescaled(5.0)
        self.assertAlmostEqual(r["bat"], round(40.0 * variants.EFF[5.0], 1))
        self.assertAlmostEqual(r["rw"], round(3000 * variants.EFF[5.0], 1))
        self.assertNotIn("venue", r)


@unittest.skipIf(RWFitter is None or not (ROOT / "data/processed/intl/test/frame.parquet").exists(), "needs numba and the processed Test frame")
class DesignOnData(unittest.TestCase):
    def test_options_add_blocks_and_leave_the_rest_alone(self):
        from models.intl.config import FORMATS
        from models.intl.fit import build_design, indices, load
        f = load("test")
        idx = indices(f)
        f = f[f["date"] >= "2024-06-01"].reset_index(drop=True)
        lam = dict(variants.BASE_LAM)
        D0, X0 = build_design(f, idx, FORMATS["test"], lam)
        lam1 = dict(lam, rw_ha=1000, ts=10, rw_ts=3000, step_H15=3.0, step_H13=5.0, bat_recent=40, bowl_recent=100)
        D1, X1 = build_design(f, fit_idx(f, lam1, f["date"].max(), idx), FORMATS["test"], lam1)
        self.assertNotIn("ha", D1.blocks)
        for b in ("ha_y", "ts_bat", "ts_bowl", "step_H15", "step_H13", "bat_recent", "bowl_recent"):
            self.assertIn(b, D1.blocks)
        for b, (o, labels, _) in D0.blocks.items():
            if b != "ha":
                o1 = D1.blocks[b][0]
                self.assertEqual((X0[:, o:o + len(labels)] != X1[:, o1:o1 + len(labels)]).nnz, 0, b)
        o = D1.blocks["step_H15"][0]
        eng = (f["bat_team"].astype(str) == "England").to_numpy()
        np.testing.assert_array_equal(X1[:, o].toarray().ravel(), eng.astype(np.float32))
        o, oh = D1.blocks["ha_y"][0], D0.blocks["ha"][0]
        np.testing.assert_allclose(np.asarray(X1[:, o:o + D1.blocks["ha_y"][1].__len__()].sum(1)).ravel(),
                                   np.asarray(X0[:, oh:oh + 2].sum(1)).ravel())


if __name__ == "__main__":
    unittest.main()
