"""The experiment harness of the ball model (models/intl/backtest/lab.py) and the fit options it tries."""
import pickle
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pandas as pd

from models.intl import config, prep
from models.intl.backtest import confirm, folds, lab
from models.intl.backtest.warm import warm_start_from
from models.intl.config import FORMATS, REGION, ROLES_BAT

try:
    from models.intl.fit import (DISMISSED, EXTRAS, FARM, PAIR, RULES, Design, RWFitter, fit_idx, forecast_part, old_rules, own_conditions,
                                 pair_group, pair_rows, random_labels)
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


    def test_dismissals_and_extras_can_have_ridges_of_their_own(self):
        D, f = self.fitter(ridge_bat_age=50.0, wkt_bat_age=0.5, ext_bat_age=4.0, walk_cs=100.0, wkt_walk_cs=3.0, bat_wkt_mult=1.0)
        o = D.blocks["bat_age"][0]
        runs = [k for k in range(config.K - 1) if k not in DISMISSED + EXTRAS]
        self.assertEqual([set(f.pen[o, c]) for c in (DISMISSED, EXTRAS, runs)], [{25.0}, {200.0}, {50.0}])
        walk = f.rw_l[f.rw_idx[1] == D.blocks["cs"][0] + 1][0]
        self.assertEqual([set(walk[c]) for c in (DISMISSED, EXTRAS, runs)], [{300.0}, {100.0}, {100.0}])
        self.assertEqual(set(f.rw_l[f.rw_idx[1] == D.blocks["gs"][0] + 1][0]), {3000.0})   # the other walk keeps the shared step

    def test_a_swing_from_an_old_match_is_held_down_as_its_balls_are(self):
        D = Design()
        D.add("io", ["a"], "l0")
        D.add("re_match", ["new", "old"], "rm")
        D.add("cs", ["A|1"], "cs")
        X = sp.csr_matrix(np.array([[1, 1, 0, 1], [1, 1, 0, 1], [1, 0, 1, 1], [1, 0, 1, 1]], np.float32))
        lam = dict(l0=1.0, cs=1.0, rw=1.0, rm=40.0, wkt_re_match=0.5)
        f = RWFitter(X, np.zeros(4, int), np.array([1.0, 1.0, 0.25, 0.25]), D, lam)
        k = DISMISSED[0]
        self.assertEqual([f.pen[1, 5], f.pen[2, 5], f.pen[1, k], f.pen[2, k], f.pen[0, 0]], [40.0, 10.0, 20.0, 5.0, 1.0])


@unittest.skipIf(RWFitter is None, "numba / scipy not installed")
class Swings(unittest.TestCase):
    """Terms a match, a side's batting in it, or an innings has to itself (fit.RANDOM)."""

    def rows(self):
        return pd.DataFrame({"match_id": [1, 1, 1, 1, 2], "bat_team": ["X", "Y", "X", "Y", "X"], "inn": [1, 2, 3, 4, 1],
                             "batter": ["a", "b", "a", "b", "a"], "bowler": ["d", "c", "d", "c", "d"]})

    def test_a_side_keeps_its_swing_over_both_its_innings(self):
        f = self.rows()
        self.assertEqual([random_labels(f, b).nunique() for b in ("re_match", "re_side", "re_inn")], [2, 3, 5])
        side = random_labels(f, "re_side").tolist()
        self.assertTrue(side[0] == side[2] and side[1] == side[3] and len({side[0], side[1], side[4]}) == 3)

    def test_a_mans_swing_lasts_one_innings(self):
        f = pd.concat([self.rows(), self.rows().assign(batter="z")], ignore_index=True)
        self.assertEqual([random_labels(f, b).nunique() for b in ("re_bat", "re_bowl")], [10, 5])

    def test_the_late_innings_can_have_swings_of_their_own(self):
        f = self.rows()
        both = [random_labels(f, b, {"ri": 1.0, "rl": 1.0}).tolist() for b in ("re_inn", "re_late")]
        self.assertEqual(both, [["1|1", "1|2", "", "", "2|1"], ["", "", "1|3", "1|4", ""]])
        idx = fit_idx(f, dict(ri=15.0, rl=15.0), "2020-01-01", idx={"bat": []})
        self.assertEqual((idx["re_inn"], idx["re_late"]), (["1|1", "1|2", "2|1"], ["1|3", "1|4"]))

    def test_swings_that_pass(self):
        """A stage is so many overs of an innings; a spell ends when its bowler has been off for more than three overs, whoever bowls between."""
        over = [0, 2, 4, 8, 9, 12, 13, 40, 1, 3, 0]
        f = pd.DataFrame({"match_id": [1] * 10 + [2], "inn": 1, "bat_team": "X", "batter": "a", "bowler": ["d"] * 8 + ["c"] * 2 + ["d"], "over": over})
        self.assertEqual(random_labels(f, "re_stage", {"rst": 1.0, "stage_overs": 10}).tolist(), [f"1|1|{o // 10}" for o in over[:10]] + ["2|1|0"])
        f4, lam = pd.concat([f, f.assign(inn=4)], ignore_index=True), {"rst": 1.0, "rls": 1.0, "stage_overs": 20}
        both = [random_labels(f4, b, lam).tolist() for b in ("re_stage", "re_lstage")]
        self.assertEqual((both[0][11:], both[1][:11], both[0][7], both[1][18]), ([""] * 11, [""] * 11, "1|1|2", "1|4|2"))
        self.assertEqual(random_labels(f, "re_short", {"rsh": 1.0, "short_overs": 5}).tolist()[:8], [f"1|1|{o // 5}" for o in over[:8]])
        self.assertEqual(random_labels(f, "re_spell").tolist(), [f"1|1|d|{n}" for n in (0, 0, 0, 1, 1, 1, 1, 2)] + ["1|1|c|0"] * 2 + ["2|1|d|0"])
        mixed = f.sample(frac=1, random_state=1)
        self.assertEqual(random_labels(mixed, "re_spell").sort_index().tolist(), random_labels(f, "re_spell").tolist())

    def test_only_the_swings_asked_for_get_labels(self):
        f = self.rows()
        idx = fit_idx(f, dict(rm=40.0, ri=15.0), "2020-01-01", idx={"bat": []})
        self.assertEqual((sorted(idx), len(idx["re_match"]), len(idx["re_inn"])), (["bat", "re_inn", "re_match"], 2, 5))
        self.assertEqual(fit_idx(f, dict(bat=1.0), "2020-01-01", idx={"bat": []}), {"bat": []})

    def test_a_forecast_carries_no_swings(self):
        W = np.arange(12.0).reshape(6, 2)
        m = dict(W=W, sd=W, p=6, lam=dict(bat=1.0, rm=2.0, rbat=3.0), idx=dict(bat=["a", "b"], re_match=["1"], re_bat=["1|1|a"] * 3),
                 blocks=dict(bat=(0, ["a", "b"], "bat"), re_match=(2, ["1"], "rm"), re_bat=(3, ["1|1|a"] * 3, "rbat")), ref_date="2020-01-01")
        g = forecast_part(m)
        self.assertEqual((g["p"], list(g["blocks"]), g["lam"], list(g["idx"]), g["ref_date"]), (2, ["bat"], dict(bat=1.0), ["bat"], "2020-01-01"))
        np.testing.assert_array_equal(g["W"], W[:2])
        self.assertEqual(len(m["W"]), 6)                     # the fit itself is left as it was
        self.assertIs(forecast_part(g), g)

    def test_the_overall_level_goes_into_the_block_of_overs(self):
        W = np.arange(12.0).reshape(6, 2)
        m = dict(W=W, p=6, lam=dict(l0=1.0, lv=1e-4, ri=2.0), idx=dict(re_inn=["1"]), sd=W,
                 blocks=dict(level=(0, ["all"], "lv"), io=(1, ["o1", "o2"], "l0"), bat=(3, ["a", "b"], "bat"), re_inn=(5, ["1"], "ri")))
        g = forecast_part(m)
        np.testing.assert_array_equal(g["W"], [W[1] + W[0], W[2] + W[0], W[3], W[4]])
        self.assertEqual({b: v[0] for b, v in g["blocks"].items()}, dict(io=0, bat=2))
        self.assertEqual((g["lam"], g["p"], len(g["sd"])), (dict(l0=1.0), 4, 4))
        D = Design()                                       # the next fit starts from the whole of this one, swings and all
        for name, (_, labels, key) in m["blocks"].items():
            D.add(name, labels[::-1], key)
        W0, n = warm_start_from(g, D)
        self.assertEqual(n, 6)
        np.testing.assert_array_equal(W0, W[[0, 2, 1, 4, 3, 5]])

    def test_wickets_down_go_into_the_rows_the_simulator_reads(self):
        W = np.arange(28.0).reshape(14, 2)
        m = dict(W=W, given=W * 2, p=14, lam=dict(l0=1.0, wk=9.0), idx={}, sd=W,
                 blocks=dict(ipw=(0, [f"i{i}_w{w}" for i in (1, 2, 3) for w in range(3)], "l0"), wk=(9, ["w0", "w1", "w2"], "wk"), bat=(12, ["a", "b"], "bat")))
        g = forecast_part(m)
        np.testing.assert_array_equal(g["W"][:9], W[:9] + np.tile(W[9:12], (3, 1)))
        np.testing.assert_array_equal(g["W"][9:], np.concatenate([np.zeros((3, 2)), W[12:]]))      # taken out where it was
        np.testing.assert_array_equal(g["given"], 2 * g["W"])
        np.testing.assert_array_equal(forecast_part(g)["W"], g["W"])                             # and not added twice


@unittest.skipIf(RWFitter is None, "numba / scipy not installed")
class Export(unittest.TestCase):
    """What the simulator is given of a fit (models/intl/ratings.py)."""

    def model(self, key="odi", **m):
        blk = m.pop("blk", {})
        return SimpleNamespace(m=m, fmt=FORMATS[key], blk=blk.get, blocks=dict.fromkeys(blk), lam={})

    def test_the_latest_years_shape_of_an_innings(self):
        from models.intl import ratings
        K, rng = ratings.K, np.random.default_rng(3)
        b = dict(io=rng.normal(size=(100, K)), cell=np.zeros((1000, K)), gs_ov=rng.normal(size=(30, K)))      # three years of ten blocks
        got = ratings.base_rates(self.model(blk=b))
        self.assertEqual(got.shape, (2, 50, 10, K))
        np.testing.assert_allclose(got[1, 7, 4], b["io"][57] + b["gs_ov"][21])                                 # over 7 of the chase: the second block
        np.testing.assert_allclose(got[0, 49, 0], b["io"][49] + b["gs_ov"][29])
        del b["gs_ov"]
        np.testing.assert_allclose(ratings.base_rates(self.model(blk=b))[0, 49, 0], b["io"][49])

    def test_the_simulator_reads_the_rates_given_the_swings(self):
        """A fit with swings holds two sets of rates: one-ball forecasts and tables read `W`, the simulator `given`. One without has the first."""
        from models.intl import ratings
        n, idx = ratings.K - 1, {k: [] for k in ("bat", "bowl", "venues", "comps", "comp_seasons", "years", "teams")}
        m = dict(W=np.ones((2, n)), given=np.full((2, n), 2.0), sd=np.ones((2, n)), lam={}, blocks=dict(io=(0, ["a", "b"], "l0")), idx=idx, ref_date="2019-01-01")
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(FORMATS, odi=replace(FORMATS["odi"], proc_dir=t)):
            for keep, want in ((m, 2.0), ({**m, "given": None}, 1.0), ({k: v for k, v in m.items() if k != "given"}, 1.0)):
                (Path(t) / "model.pkl").write_bytes(pickle.dumps(keep))
                a, b = ratings.Model("odi"), ratings.Model("odi", given=True)
                np.testing.assert_array_equal(np.delete(a.W, ratings.REF, 1), 1.0)
                np.testing.assert_array_equal(np.delete(b.W, ratings.REF, 1), want)
                self.assertTrue((b.W[:, ratings.REF] == 0).all())

    def test_a_fit_is_scored_only_with_the_design_it_was_made_with(self):
        def design(*a):
            return SimpleNamespace(blocks=dict(io=(0, ["a", "b"], "l0"), bat=(2, ["x"], "bat"))), sp.csr_matrix((1, 3))
        price = mock.Mock(side_effect=AssertionError("priced"))
        ask = lambda blocks: lab.held_out(None, None, None, None, None, None, design, price, price, blocks)
        for old in (dict(io=(0, ["a", "b"], "l0"), bat=(2, ["y"], "bat")), dict(io=(0, ["a", "b", "c"], "l0"), bat=(3, ["x"], "bat")), dict(io=(0, ["a", "b"], "l0"))):
            with self.assertRaisesRegex(ValueError, "fit it again"):
                ask(old)
        with self.assertRaisesRegex(AssertionError, "priced"):      # the same rows under another penalty are the same design
            ask(dict(io=(0, ["a", "b"], "ridge"), bat=(2, ["x"], "bat")))

    def test_the_swings_and_what_the_fit_does_not_know(self):
        """Each kind of swing the fit had comes with its covariance, the doubt on top; the kinds it had not are not mentioned."""
        from models.intl import ratings
        n = ratings.K - 1
        C = {b: s * np.eye(n) for b, s in (("re_match", .01), ("re_inn", .02), ("re_side", .03), ("re_short", .04), ("re_bat", .05), ("re_bowl", .06), ("re_spell", .07),
                                           ("re_late", .08), ("re_stage", .09), ("re_lstage", .10))}
        def cov(x):
            A = np.array(x)
            return np.delete(np.delete(A.T @ A, ratings.REF, 0), ratings.REF, 1)
        m = dict(given=1, swings=["re_match", "re_inn", "re_short", "re_bat", "re_bowl", "re_spell"], priors={"ridge_" + b: c for b, c in C.items()}, doubt=dict(bat=.01 * np.eye(n), side=.005 * np.eye(n)))
        s = ratings.swing_vectors(self.model(**m))
        self.assertEqual(set(s), {"match", "side", "inn", "short", "bat", "bowl", "spell"})
        for k, v in dict(match=.01, inn=.025, short=.04, bat=.06, bowl=.06, spell=.07).items():      # a side bats once: its doubt goes with the innings
            np.testing.assert_allclose(cov(s[k]), v * np.eye(n), atol=2e-3, err_msg=k)
        self.assertEqual(s["side"], [])
        s = ratings.swing_vectors(self.model("test", **{**m, "swings": list(C)}))
        self.assertEqual(set(s), {"match", "side", "inn", "late", "stage", "late_stage", "short", "bat", "bat_doubt", "bowl", "spell"})
        np.testing.assert_allclose(cov(s["bat"]), .05 * np.eye(n), atol=2e-3)                   # what is not known of a man lasts the whole Test
        np.testing.assert_allclose(cov(s["bat_doubt"]), .01 * np.eye(n), atol=2e-3)
        np.testing.assert_allclose(cov(s["late_stage"]), .10 * np.eye(n), atol=2e-3)
        np.testing.assert_allclose(cov(s["side"]), .035 * np.eye(n), atol=2e-3)
        self.assertIsNone(ratings.swing_vectors(self.model(**{**m, "swings": []})))


@unittest.skipIf(RWFitter is None, "numba / scipy not installed")
class NewTerms(unittest.TestCase):
    def test_own_conditions(self):
        side = pd.Series(["India", "England", "Sri Lanka", "Zimbabwe", "West Indies"])
        at = lambda c: own_conditions(side, pd.Series([c] * 5)).tolist()
        self.assertEqual(at("Pakistan"), [1, 0, 1, 0, 0])
        self.assertEqual(at("Australia"), [0, 1, 0, 1, 1])
        self.assertEqual({t for t, r in REGION.items() if r == "asia"} & {"India", "England"}, {"India"})

    def test_who_is_in_with_whom(self):
        """The better man with a ten or an eleven looks for the strike; one of two alike does not; two recognised men have no rows."""
        i = ROLES_BAT.index
        rows = lambda a, b, had: tuple(int(x) for x in pair_rows(pair_group([i(a)]), pair_group([i(b)]), np.array([had])))
        self.assertEqual(pair_group([i(r) for r in ("open", "top", "middle", "lower", "nine", "tail", "eleven")]).tolist(), [0, 0, 0, 1, 2, 3, 4])
        self.assertEqual(rows("open", "middle", 3), (-1, -1))
        pair, farm = rows("lower", "eleven", 5)
        self.assertEqual((pair, FARM[farm // 6], farm % 6), (1 * len(PAIR) + 4, "better_with_ten", 5))
        self.assertEqual([FARM[rows(a, b, 0)[1] // 6] for a, b in (("top", "nine"), ("eleven", "top"), ("nine", "top"))],
                         ["better_with_eight", "ten_with_better", "eight_with_better"])
        self.assertEqual(rows("nine", "nine", 2), (2 * len(PAIR) + 2, -1))

    def test_field_restrictions_of_earlier_years(self):
        f = pd.DataFrame([("2004-01-01", 12, 0, "first15"), ("2004-01-01", 20, 0, "middle_five_out"), ("2006-01-01", 12, 3, "fielding_pp"),
                          ("2010-01-01", 44, 2, "batting_pp"), ("2010-01-01", 45, 0, None), ("2014-01-01", 37, 2, "batting_pp_four_out"),
                          ("2014-01-01", 30, 0, None), ("2014-01-01", 45, 0, "death_four_out"), ("2020-01-01", 12, 1, None), ("2004-01-01", 5, 0, None)],
                         columns=["date", "over", "pp_type", "is"])
        self.assertEqual([RULES[k] if k >= 0 else None for k in old_rules(f)], f["is"].tolist())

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
        blk["bowl_new"] = rng.normal(size=(2, K))                             # men new to the format share a step, for two spans of experience
        for e in (0, 1):
            np.testing.assert_allclose(t("bowl", 3, e), blk["bowl_exp"][3 * ne + e] + blk["bowl_new"][e])
        np.testing.assert_allclose(t("bowl", np.array([0, 3]), np.array([2, 0])), [blk["bowl_exp"][2], blk["bowl_exp"][3 * ne] + blk["bowl_new"][0]])


# %% the one comparison on the sixteen folds
class Confirming(unittest.TestCase):
    def test_a_loss_per_delivery_and_its_interval(self):
        """Two matches of 10 and 30 balls whose losses change by -1 and -6: -7 in 40, drawn again a match at a time."""
        r = confirm.ratio([-1.0, -6.0], [10, 30])
        self.assertAlmostEqual(r["diff"], -7 / 40)
        self.assertAlmostEqual(r["lo"], -6 / 30)
        self.assertAlmostEqual(r["hi"], -1 / 10)
        self.assertEqual(r["matches"], 2)

    def test_misses_are_said_minus_made_per_100_balls(self):
        n = 3000
        d = pd.DataFrame(dict(match_id=np.repeat(np.arange(30), 100), bat="India", bowl="England", exp_bowl_row=1, exp_bat_row=1, bat_pos=1, bowl_spin=False,
                              bat_home=False, bowl_home=False, night=False, runs=0.5, wkts=0.01, x_runs=0.52, x_wkts=0.01), index=np.arange(n))
        d.loc[d["match_id"] >= 15, "bowl"] = "Nepal"
        r = confirm.misses(d, d.assign(x_runs=0.5)).set_index("deliveries of")
        self.assertNotIn("day-night match", r.index)                       # too few to say anything
        self.assertAlmostEqual(r.loc["all", "runs_old"], 2.0)
        self.assertAlmostEqual(r.loc["all", "runs_new"], 0.0)
        self.assertEqual(r.loc[["two full members", "an associate plays"], "balls"].tolist(), [1500, 1500])

    def test_the_new_model_has_the_terms_of_the_lab_variant_it_came_from(self):
        """Whatever was chosen on 2015 to 2018 is what the sixteen folds are fitted with."""
        from models.intl.backtest import odi, variants
        for key, terms, (memory, lam) in (("test", variants.VARIANTS["sized"]["terms"], variants.hyper_of(variants.get("sized"))),
                                          ("odi", odi.TERMS, (odi.SPECS["odi_sized"]["half_life"], odi.SPECS["odi_sized"]["lam"]))):
            years, tried = lab.settings(key, confirm.KIN[key])
            self.assertEqual(years, memory, key)
            more = ("stage_overs", "short_overs", "fade")                  # how long the swings last that pass, and what changes in a man
            mine = {k for k in tried if not any(k.startswith(x) for x in ("ridge_", "wkt_", "ext_", "walk_", "rw_")) and not k.endswith("_mult") and k not in more}
            self.assertEqual(mine, set(terms), key)
            for k in more:
                self.assertEqual(tried.get(k), lam.get(k), (key, k))


if __name__ == "__main__":
    unittest.main()
