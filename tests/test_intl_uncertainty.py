"""Stream 6 (simulator uncertainty): sim.js options are optional and bit-identical when absent; shock sizing
from held-out residuals never looks ahead. Node-dependent tests skip without node; nothing needs the gitignored data."""
# %% imports
import shutil
import unittest

import numpy as np
import pandas as pd

from models.intl.uncertainty import simcheck

HAS_NODE = shutil.which("node") is not None


# %% simulator options
@unittest.skipUnless(HAS_NODE, "node not installed")
class SimOptions(unittest.TestCase):
    def test_absent_options_bit_identical(self):
        for fmt in ("test", "odi"):
            self.assertEqual(simcheck.digests(fmt), simcheck.GOLDEN[fmt], fmt)

    def test_neutral_options_bit_identical(self):
        p = simcheck.synthetic_params("test")
        p["shock"]["L_side"] = [[0, 0], [0, 0]]
        neutral = {"homeScale": 1, "teamAdj": {"A": [0, 0], "B": [0, 0]}, "availQ": None, "diag": True}
        self.assertEqual(simcheck.digests("test", extra_opts=neutral, params=p), simcheck.GOLDEN["test"])
        po = simcheck.synthetic_params("odi")
        self.assertEqual(simcheck.digests("odi", extra_opts={"homeScale": 1}, params=po), simcheck.GOLDEN["odi"])

    def test_options_take_effect(self):
        p = simcheck.synthetic_params("test")
        job = dict(simcheck.fixtures("test")[0], n=600)

        def run(params=p, **opts):
            return simcheck.run_cli(params, [dict(job, opts=dict(job["opts"], **opts))], hists=[])["home"]["summary"]

        base = run()
        q = simcheck.synthetic_params("test")
        q["shock"]["L_side"] = [[0.1, 0], [0.2, 0.1]]
        self.assertNotEqual(run(q)["p_A"], base["p_A"])
        up = run(teamAdj={"A": [0.3, -0.3], "B": [0, 0]})
        self.assertGreater(up["A"]["t1_mean"], base["A"]["t1_mean"] + 50)
        self.assertGreater(up["p_A"], base["p_A"])
        self.assertLess(run(homeScale=0)["p_A"], base["p_A"])
        short = run(availQ=[150, 160])
        self.assertLess(short["overs_mean"], 161)
        self.assertGreater(short["p_draw"], base["p_draw"])
        self.assertLess(run(availQ=[150, 160], overs=400)["p_draw"], short["p_draw"])   # overs wins over availQ

    def test_unrated_bowler_subtype_and_no_calib(self):
        p = simcheck.synthetic_params("test")
        job = dict(simcheck.fixtures("test")[1], n=400)      # side B has an unrated pace bowler

        def runs(params, roles_sub=None):
            j = json_copy(job)
            if roles_sub:
                j["B"]["roles"]["Ynew"]["sub"] = roles_sub
            return simcheck.run_cli(params, [j], hists=[])["neutral"]["summary"]["A"]["t1_mean"]

        base = runs(p)
        q = json_copy(p)
        q["sub"]["pace_X"] = [v - 1.0 if k != 5 else 0.0 for k, v in enumerate(q["sub"]["pace_R"])]
        q["sub_lhb"]["pace_X"], q["sub_phase"]["pace_X"] = q["sub_lhb"]["pace_R"], q["sub_phase"]["pace_R"]
        q["sub_unrated"] = {"pace": "pace_X"}
        self.assertNotEqual(runs(q), base)
        self.assertEqual(runs(q, "pace_U"), base)            # roles[id].sub wins over sub_unrated
        self.assertEqual(runs(p, "nonsense"), base)          # an unknown subtype falls back
        c = json_copy(p)
        c["calib"] = {"wk": [[0.2, -0.3]] * 10}          # the wickets-fallen offsets failed their test and were removed
        self.assertEqual(runs(c), base)

    def test_diag_records(self):
        job = dict(simcheck.fixtures("test")[0], n=50)
        r = simcheck.run_cli(simcheck.synthetic_params("test"), [dict(job, opts=dict(job["opts"], diag=True))], hists=[])["home"]
        inn, mt = np.array(r["diag"]["inn"]), np.array(r["diag"]["match"])
        self.assertEqual(len(mt), 50)
        self.assertTrue(set(inn[:, 0]) <= {1, 2, 3, 4})
        self.assertAlmostEqual(r["summary"]["match_runs"], inn[:, 2].sum() / 50)
        self.assertEqual(int(mt[:, 1].sum()), int(inn[:, 4].sum()))   # every legal ball belongs to an innings


# %% shock sizing from held-out residuals
def synthetic_resid(n_match=60, sd=(0.15, 0.3, 0.2), balls=200, seed=0):
    """Per-ball held-out rows for the eight folds with known scoring-axis shocks (match, side, innings SD)."""
    from models.intl.backtest import folds
    rng = np.random.default_rng(seed)
    out = {}
    for fi, f in enumerate(folds.FOLDS):
        lo, _ = folds.window(f)
        rows = []
        for m in range(n_match):
            zm, zs = rng.normal(0, sd[0]), {t: rng.normal(0, sd[1]) for t in ("India", "England")}
            for inn, t in enumerate(("India", "England", "India", "England"), 1):
                z = zm + zs[t] + rng.normal(0, sd[2])
                rows.append(pd.DataFrame({"match_id": f"{f}-{m}", "date": lo + pd.Timedelta(days=m % 150), "inn": inn, "bat_team": t,
                                          "bowl_team": "England" if t == "India" else "India", "country": "India", "venue": "v",
                                          "runs_total": 0.5 + 0.5 * z + rng.normal(0, 1, balls), "xr": 0.5, "vr": 1.0,
                                          "w": 0.02 + rng.normal(0, 0.14, balls), "xw": 0.02, "vw": 0.0196, "vrw": 0.0,
                                          "g_rr": 0.5, "g_wr": 0.0, "g_rw": 0.0, "g_ww": 0.02, "legal": True}))
        out[f] = pd.concat(rows, ignore_index=True)
    return out


class Sizing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        from pathlib import Path
        from models.intl.backtest import folds
        try:
            import pyarrow  # noqa: F401
        except ImportError:
            try:
                import fastparquet  # noqa: F401
            except ImportError:
                raise unittest.SkipTest("no parquet engine installed")
        cls.td = tempfile.TemporaryDirectory()
        cls.base = Path(cls.td.name)
        for f, d in synthetic_resid().items():
            p = folds.fold_dir("synth", f, cls.base)
            p.mkdir(parents=True)
            d.to_parquet(p / "resid.parquet", index=False)

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def test_training_folds_never_include_the_scored_fold(self):
        from models.intl.backtest import folds
        from models.intl.uncertainty import sizing
        for f in folds.FOLDS:
            self.assertNotIn(f, sizing.training_folds(f, "lofo"))
            strict = sizing.training_folds(f, "strict")
            self.assertTrue(all(folds.window(g)[1] <= folds.cut_of(f) for g in strict))
        self.assertEqual(sizing.training_folds(folds.FOLDS[0], "strict"), [])
        self.assertEqual(sizing.training_folds(folds.FOLDS[-1], "strict"), folds.FOLDS[:-1])

    def test_pooled_moments_equal_one_pass(self):
        from models.intl.conditions.shocks import moments, sizes
        from models.intl.uncertainty import sizing
        gs = [sizing.fold_innings("synth", f, self.base) for f in ("h2023a", "f2023", "h2024a")]
        a, b = sizes(sizing.pool([moments(g) for g in gs])), sizes(moments(pd.concat(gs)))
        for k in a:
            np.testing.assert_allclose(a[k], b[k], atol=1e-12)

    def test_recovers_known_sizes(self):
        from models.intl.uncertainty import sizing
        s = sizing.fold_sizes("synth", "h2026b", "lofo", self.base)["S"]
        for k, true in zip(("match", "side", "inn"), (0.15, 0.3, 0.2)):
            self.assertAlmostEqual(np.sqrt(s[k][0, 0]), true, delta=0.35 * true)

    def test_edit(self):
        from models.intl.uncertainty import sizing
        sp = {"shock": {"L_match": [[0.05, 0], [0, 0.02]], "L_inn": [[0.1, 0], [0, 0.05]]}}
        e = sizing.make_edit("synth", "strict", base=self.base)
        first = e(json_copy(sp), "h2023a")
        self.assertEqual(first, sp)                       # strict, first fold: in-sample sizes kept, no side shock
        later = e(json_copy(sp), "h2025a")
        self.assertIn("L_side", later["shock"])
        L = np.array(later["shock"]["L_side"])
        self.assertAlmostEqual(L[0, 0], sizing.chol(sizing.fold_sizes("synth", "h2025a", "strict", self.base)["S"]["side"])[0][0])

    def test_chol(self):
        from models.intl.uncertainty import sizing
        S = np.array([[0.04, 0.01], [0.01, 0.0025]])     # rank one
        L = np.array(sizing.chol(S))
        np.testing.assert_allclose(L @ L.T, S, atol=1e-5)
        S = np.array([[0.04, 0.01], [0.01, 0.09]])
        L = np.array(sizing.chol(S))
        np.testing.assert_allclose(L @ L.T, S, atol=1e-5)


def json_copy(x):
    import json
    return json.loads(json.dumps(x))


class Unrated(unittest.TestCase):
    def test_blend(self):
        from models.intl.uncertainty import unrated
        sp = simcheck.synthetic_params("test")
        for s in ("pace_L", "LB", "SLA", "SLW"):
            for k in ("sub", "sub_lhb", "sub_phase"):
                sp[k][s] = sp[k]["pace_R" if s == "pace_L" else "OB"]
        out = unrated.add_blend(json_copy(sp), {"pace": {"pace_R": 0.75, "pace_L": 0.25}, "spin": {"OB": 0.5, "LB": 0.2, "SLA": 0.3, "SLW": 0.0}})
        np.testing.assert_allclose(out["sub"]["pace_X"], sp["sub"]["pace_R"], atol=1e-4)
        np.testing.assert_allclose(out["sub_phase"]["spin_X"], sp["sub_phase"]["OB"], atol=1e-4)
        self.assertEqual(out["sub_unrated"], {"pace": "pace_X", "spin": "spin_X"})
