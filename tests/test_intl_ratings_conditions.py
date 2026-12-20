"""Pitch and dew dials in the simulator parameters: always valid JSON, zero where the data cannot size them."""
import json
import unittest
import warnings

import numpy as np
import pandas as pd

try:
    from models.intl.ratings import build_conditions
except ImportError:   # the ratings need the model dependencies
    build_conditions = None


class Model:
    """The two pieces of a fitted model build_conditions reads: ground positions and the ground blocks."""
    def __init__(self, key="test"):
        self.fmt = type("F", (), {"key": key})()
        self.pos = {"venues": {f"v{i}": i for i in range(6)}}
        rng = np.random.default_rng(0)
        self.blocks = {"venue": rng.normal(0, 0.1, (6, 11)), "venue_spin": rng.normal(0, 0.1, (6, 11))}

    def blk(self, name):
        return self.blocks[name]


def grounds(since_2019):
    return pd.DataFrame({"venue": [f"v{i}" for i in range(6)], "matches_since_2019": since_2019,
                         "pace_wpo_mult": np.linspace(0.9, 1.2, 6), "spin_wpo_mult": np.linspace(1.2, 0.9, 6)})


def shock(sd):
    return {"S_match": np.diag([sd ** 2, sd ** 2]), "dir_r": np.linspace(-1, 1, 11), "dir_w": np.linspace(1, -1, 11),
            "chase_sd": 0.1}


@unittest.skipIf(build_conditions is None, "model dependencies not installed")
class Conditions(unittest.TestCase):
    def test_sized_from_the_data(self):
        c = build_conditions(Model(), grounds([10, 8, 6, 5, 4, 9]), shock(0.1))
        self.assertEqual(set(c["pitch"]), {"normal", "flat", "green", "turning", "tough"})
        self.assertTrue(any(abs(x) > 1e-3 for x in c["pitch"]["green"]["pace"]))
        json.dumps(c, allow_nan=False)

    def test_no_ground_or_no_shock_gives_a_dial_that_does_nothing(self):
        # an early backtest fold: no ground has four Tests since 2019 and the in-sample shock is unknown
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            for key in ("test", "odi"):
                c = build_conditions(Model(key), grounds([0, 1, 0, 2, 0, 3]), shock(np.nan) | {"chase_sd": np.nan})
                json.dumps(c, allow_nan=False)
                for opts in c.values():
                    for t in opts.values():
                        for v in t.values():
                            self.assertEqual(v, [0.0] * 11)


if __name__ == "__main__":
    unittest.main()
