"""The experiment harness of the ball model (models/intl/backtest/lab.py) and the fit options it tries."""
import unittest

import numpy as np
import pandas as pd

from models.intl import config, prep
from models.intl.backtest import folds, lab
from models.intl.config import FORMATS, REGION, ROLES_BAT

try:
    from models.intl.fit import Design, RWFitter, own_conditions
    from models.intl import ratings
    import scipy.sparse as sp
except ImportError:   # numba is not in the locked test requirements
    RWFitter = None


# %% deliveries of a few made-up matches
def balls():
    """Three Tests between X and Y a year apart: in each, X's men a (opener), t (nine) and w (ten) bat to Y's bowler v, then Y's man v
    bats at nine to X's bowler w, who bowls 30 overs in the first match and 2 in the others."""
    rows = []
    for k, day in enumerate(("2016-03-01", "2017-03-01", "2018-03-01")):
        for inn, bat, order, bowl, who, overs in ((1, "X", (("a", 1), ("t", 9), ("w", 10)), "Y", "v", 20), (2, "Y", (("v", 9),), "X", "w", 30 if k == 0 else 2)):
            for i in range(overs * 6):
                b, pos = order[i * len(order) // (overs * 6)]
                rows.append((f"m{k}", pd.Timestamp(day), inn, bat, bowl, b, pos, who, True, False))
    return pd.DataFrame(rows, columns=["match_id", "date", "inn", "bat_team", "bowl_team", "batter", "bat_pos", "bowler", "legal", "bowl_spin"])


class Variants(unittest.TestCase):
    def test_every_variant_resolves_to_plain_numbers(self):
        for key in ("odi", "test"):
            for name in lab.VARIANTS:
                hl, lam = lab.settings(key, name)
                self.assertGreater(hl, 0)
                self.assertTrue(all(isinstance(v, (int, float)) for v in lam.values()), name)
                self.assertNotIn("frame", lam)
                self.assertNotIn("warm", lam)
                self.assertIn(lab.VARIANTS[name].get("warm", "base"), lab.VARIANTS)

    def test_none_drops_a_penalty(self):
        lab.VARIANTS["_t"] = dict(sit=None, bat=7.0, half_life=3.0)
        try:
            hl, lam = lab.settings("test", "_t")
        finally:
            del lab.VARIANTS["_t"]
        self.assertEqual((hl, lam["bat"]), (3.0, 7.0))
        self.assertNotIn("sit", lam)

    def test_a_fit_starts_from_earlier_folds_only(self):
        self.assertEqual(lab.before("y2017")[:2], ["y2016", "y2015"])
        self.assertEqual(lab.before("y2015"), [])
        self.assertTrue(set(folds.TUNE) <= set(lab.before("h2023a")))


class HeldOutRoles(unittest.TestCase):
    """A held-out man bowls in the role his earlier matches gave him, under the old definition too."""

    def test_the_overs_of_the_match_itself_are_not_used(self):
        f = balls()
        w = (f["match_id"] == "m1") & (f["bowler"] == "w")
        first = lab.known_roles(f, (8, 22), "new")["role_bowl_row"][w.to_numpy()]
        self.assertEqual(set(first), {2})                  # 30 overs in the match before, 2 in this one
        f2 = f[~(w & (f.groupby(["match_id", "bowler"]).cumcount() >= 6))].reset_index(drop=True)
        again = lab.known_roles(f2, (8, 22), "new")["role_bowl_row"][((f2["match_id"] == "m1") & (f2["bowler"] == "w")).to_numpy()]
        self.assertEqual(set(again), {2})

    def test_the_old_model_has_no_number_nine(self):
        f = balls()
        i = ROLES_BAT.index
        nine = (f["batter"] == "t").to_numpy()
        self.assertEqual(set(lab.known_roles(f, (8, 22), "new")["role_bat_row"][nine]), {i("nine")})
        self.assertEqual(set(lab.known_roles(f, (8, 22), "old")["role_bat_row"][nine]), {i("lower")})
        self.assertEqual(set(lab.old_roles(f, (8, 22))["role_bat_row"][nine]), {i("lower")})

    def test_the_old_definition_let_a_match_count_for_itself(self):
        f = balls()
        w = ((f["match_id"] == "m0") & (f["bowler"] == "w")).to_numpy()
        self.assertEqual(set(lab.old_roles(f, (8, 31))["role_bowl_row"][w]), {1})    # 30 overs in this match
        self.assertEqual(set(prep.bowl_roles(f, (8, 31))["role_bowl_row"][w]), {2})  # a newcomer batting at ten


@unittest.skipIf(RWFitter is None, "numba / scipy not installed")
class Penalties(unittest.TestCase):
    def fitter(self, **lam):
        D = Design()
        D.add("io", ["a", "b"], "l0")
        D.add("gs", ["2024", "2025"], "gs")
        D.add("cs", ["A|1", "A|2"], "cs")
        D.add("bat_age", ["young", "old"], "cov")
        X = sp.csr_matrix(np.ones((5, D.p), np.float32))
        return D, RWFitter(X, np.zeros(5, int), np.ones(5), D, dict(l0=1.0, gs=20.0, cs=200.0, rw=3000.0, cov=2.0, **lam))

    def test_a_block_can_carry_its_own_ridge(self):
        D, f0 = self.fitter()
        _, f1 = self.fitter(ridge_bat_age=50.0, ridge_gs=7.0, ridge_nothing=9.0)
        o = D.blocks["bat_age"][0]
        self.assertTrue((f0.pen[o:o + 2] == 2.0).all() and (f1.pen[o:o + 2] == 50.0).all())
        self.assertEqual(f1.pen[D.blocks["io"][0], 0], 1.0)
        g = D.blocks["gs"][0]
        self.assertEqual((f1.pen[g, 0], f1.pen[g + 1, 0]), (7.0, 0.0))     # the walk's later years stay off the ridge


@unittest.skipIf(RWFitter is None, "numba / scipy not installed")
class NewTerms(unittest.TestCase):
    def test_own_conditions(self):
        side = pd.Series(["India", "England", "Sri Lanka", "Zimbabwe", "West Indies"])
        at = lambda c: own_conditions(side, pd.Series([c] * 5)).tolist()
        self.assertEqual(at("Pakistan"), [1, 0, 1, 0, 0])
        self.assertEqual(at("Australia"), [0, 1, 0, 1, 1])
        self.assertEqual({t for t, r in REGION.items() if r == "asia"} & {"India", "England"}, {"India"})

    def test_experience_is_shared_and_a_roles_own(self):
        from types import SimpleNamespace
        ne, K = len(FORMATS["test"].exp_edges), config.K
        rng = np.random.default_rng(0)
        blk = {"bat_exp": rng.normal(size=(len(ROLES_BAT) * ne, K)), "bat_exp_all": rng.normal(size=(2 * ne, K)), "bowl_exp": rng.normal(size=(6 * ne, K))}
        M = SimpleNamespace(fmt=FORMATS["test"], blocks=blk, blk=blk.get)
        t = lambda side, r, e: ratings.Model.exp_term(M, side, r, e)
        nine = ROLES_BAT.index("nine")
        np.testing.assert_allclose(t("bat", nine, 2), blk["bat_exp"][nine * ne + 2] + blk["bat_exp_all"][ne + 2])
        np.testing.assert_allclose(t("bat", 0, 2), blk["bat_exp"][2] + blk["bat_exp_all"][2])
        np.testing.assert_allclose(t("bowl", np.array([0, 3]), np.array([1, 1])), blk["bowl_exp"][[1, 3 * ne + 1]])


if __name__ == "__main__":
    unittest.main()
