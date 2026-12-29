"""Men and grounds drawn in on a saved fit (models/intl/narrow.py)."""
import unittest

import numpy as np
import pandas as pd
import scipy.sparse as sp

from models.intl.narrow import narrow, total

try:
    from models.ipl.fit import Design
except ImportError:         # GitHub's runner has no numba
    Design = None

MEN, GROUNDS = ["a", "b", "c", "d"], ["g", "h"]


def design(f):
    """A place in the order, a man, his age, his turn against spin and the ground."""
    D, n = Design(), len(f)
    cols = []
    for name, labels, at in (("bat_role", ["0", "1"], f["role_bat_row"]), ("bat_age", ["young", "old"], f["age"]), ("bat", MEN, f["batter"].map(MEN.index)),
                             ("bat_spin", MEN, f["batter"].map(MEN.index)), ("venue", GROUNDS, f["venue"].map(GROUNDS.index))):
        D.add(name, labels, "l0")
        cols.append(D.off(name) + at.to_numpy(int))
    return D, sp.csr_matrix((np.ones(n * len(cols)), (np.tile(np.arange(n), len(cols)), np.concatenate(cols))), shape=(n, D.p))


@unittest.skipIf(Design is None, "needs numba")
class Narrow(unittest.TestCase):
    def setUp(self):
        self.f = pd.DataFrame({"batter": list("aabcabcd"), "role_bat_row": [0, 0, 0, 1, 0, 0, 1, 1], "age": [0, 0, 1, 0, 0, 1, 0, 1], "venue": list("ghghghgg")})
        D, _ = design(self.f)
        W = np.random.default_rng(3).normal(0, 0.3, (D.p, 10))
        self.m = {"W": W, "given": 1.1 * W, "blocks": D.blocks}
        self.counted = np.array([True] * 7 + [False])

    def whole(self, m, key):
        D, X = design(self.f)
        return total(D, X.tocsc(), m["blocks"], m[key], ["bat_age", "bat"])

    def test_men_come_closer_to_the_average_man_of_their_kind(self):
        new = narrow(self.m, self.f, design, {"bat": 0.8}, self.counted)
        for k in ("W", "given"):
            a, b = self.whole(self.m, k), self.whole(new, k)
            for role in (0, 1):
                i = (self.f["role_bat_row"] == role).to_numpy()
                mean = a[i & self.counted].mean(0)
                np.testing.assert_allclose(b[i], mean + 0.8 * (a[i] - mean))
        o, labels = self.m["blocks"]["bat_spin"][:2]
        np.testing.assert_allclose(new["W"][o:o + 4], 0.8 * self.m["W"][o:o + 4])

    def test_everything_else_stays(self):
        new = narrow(self.m, self.f, design, {"bat": 0.8}, self.counted)
        for b in ("bat_role", "bat_age", "venue"):
            o, labels = self.m["blocks"][b][:2]
            np.testing.assert_array_equal(new["W"][o:o + len(labels)], self.m["W"][o:o + len(labels)])
        np.testing.assert_array_equal(narrow(self.m, self.f, design, {"bat": 1.0}, self.counted)["W"], self.m["W"])

    def test_grounds_keep_their_average(self):
        new = narrow(self.m, self.f, design, {"venue": 0.5}, self.counted)
        o = self.m["blocks"]["venue"][0]
        a, b, w = self.m["W"][o:o + 2], new["W"][o:o + 2], np.array([4, 3]) / 7
        np.testing.assert_allclose(w @ a, w @ b)
        np.testing.assert_allclose(b[0] - b[1], 0.5 * (a[0] - a[1]))


if __name__ == "__main__":
    unittest.main()
