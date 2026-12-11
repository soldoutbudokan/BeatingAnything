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

    def test_diag_records(self):
        job = dict(simcheck.fixtures("test")[0], n=50)
        r = simcheck.run_cli(simcheck.synthetic_params("test"), [dict(job, opts=dict(job["opts"], diag=True))], hists=[])["home"]
        inn, mt = np.array(r["diag"]["inn"]), np.array(r["diag"]["match"])
        self.assertEqual(len(mt), 50)
        self.assertTrue(set(inn[:, 0]) <= {1, 2, 3, 4})
        self.assertAlmostEqual(r["summary"]["match_runs"], inn[:, 2].sum() / 50)
        self.assertEqual(int(mt[:, 1].sum()), int(inn[:, 4].sum()))   # every legal ball belongs to an innings
