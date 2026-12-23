"""The one comparison of the new ball model with the old: what it refuses, what can stop the new model, and that it runs once."""
# %% imports
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from models.intl.backtest import confirm, folds, odi, report, scoring, simulate, variants
from models.intl.config import CLASSES, file_stamp
from models.intl.uncertainty import sizing

try:
    import pyarrow  # noqa: F401
except ImportError:                                       # not in the locked test requirements
    pyarrow = None


def quantiles(names, width=100.0, middle=300.0):
    """Five equal steps about `middle` for each named first innings."""
    return {f"q{q:02d}_{c}": middle + width * k for c in names for q, k in zip((5, 25, 50, 75, 95), (-2, -1, 0, 1, 2))}


# %% what a result may be made from
class MadeFrom(unittest.TestCase):
    def test_a_fit_is_known_by_what_its_file_of_sizes_holds(self):
        """The same name with other numbers in it is another fit; a fit with plain ridges is known as before."""
        spec = {"half_life": 9.0, "terms": ["bat"], "priors": "x", "fmt": {}}
        with tempfile.TemporaryDirectory() as t, mock.patch.object(variants, "STATIC", Path(t)):
            p = Path(t) / "priors_x.json"
            p.write_text("{}")
            a = variants.fingerprint(spec)
            p.write_text('{"ridge_bat": 1}')
            self.assertNotEqual(a, variants.fingerprint(spec))
        self.assertNotIn("sizes", json.loads(variants.fingerprint(variants.get("baseline"))))

    @unittest.skipIf(pyarrow is None, "pyarrow not installed")
    def test_simulations_of_other_parameters_are_refused(self):
        with tempfile.TemporaryDirectory() as t:
            params, out = Path(t) / "sim_params.json", Path(t) / "sim_base.parquet"
            params.write_text("{}")
            pd.DataFrame({"match_id": ["1"], "made_from": file_stamp(params)}).to_parquet(out)
            self.assertEqual(len(simulate.saved(out, params)), 1)
            params.write_text('{"base": 1}')
            with self.assertRaisesRegex(RuntimeError, "--force"):
                simulate.saved(out, params)
            pd.DataFrame({"match_id": ["1"]}).to_parquet(out)          # made before anyone wrote it down
            self.assertEqual(len(simulate.saved(out, params)), 1)

    def test_a_fit_of_another_design_is_refused(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(folds, "fold_dir", lambda v, f: Path(t)):
            for fp, fine in ((odi.fingerprint(confirm.NEW["odi"]), True), ("{}", False)):
                (Path(t) / "meta.json").write_text(json.dumps({"fingerprint": fp}))
                if fine:
                    confirm.one_design("odi", ["h2019a"])
                else:
                    with self.assertRaisesRegex(RuntimeError, "other settings or sizes"):
                        confirm.one_design("odi", ["h2019a"])

    def test_a_test_without_a_frozen_elo_stops_the_comparison(self):
        sims = pd.DataFrame({"match_id": ["1", "2"], "date": pd.to_datetime(["2019-02-01", "2024-02-01"]), "p_A": .5, "p_B": .3, "p_draw": .2, "q_A": .5, "q_B": .3, "q_draw": .2})
        elo = pd.DataFrame({"match_id": ["1", "2"], "elo_A": .5, "elo_cut_A": [np.nan, .6]})
        with mock.patch.object(simulate, "load_sims", return_value=sims):
            with self.assertRaisesRegex(RuntimeError, "other folds"):
                report.frame(["x"], elo=elo)
            self.assertEqual(report.frame(["x"], elo=elo.fillna(.4))["elo_cut_A"].tolist(), [.4, .6])

    def test_the_old_swings_come_from_the_years_before(self):
        """One set for all sixteen folds, and none for the years it is measured on."""
        g = pd.DataFrame({"x": [1]})
        with mock.patch.object(sizing, "early_innings", side_effect=lambda f: g) as seen, mock.patch.object(sizing, "moments", return_value={}), \
                mock.patch.object(sizing, "pool", side_effect=lambda m: m), mock.patch.object(sizing, "sizes", return_value={a: np.diag([.04, .09]) for a in sizing.AXES}):
            sp = sizing.edit_early({"shock": {"L_match": 0, "easy": 1}}, "h2019a")
            self.assertEqual([c.args[0] for c in seen.call_args_list], list(folds.TUNE))
            with self.assertRaises(ValueError):
                sizing.edit_early({"shock": {}}, "y2016")
        self.assertEqual(sp["shock"], {"easy": 1, **{f"L_{a}": [[.2, 0.0], [0.0, .3]] for a in sizing.AXES}})


# %% the measures
class Measures(unittest.TestCase):
    def test_the_loss_of_a_range(self):
        """300 against 100, 200, 300, 400, 500 at the 5, 25, 50, 75 and 95% points: twice the mean of 10, 25, 0, 25, 10."""
        d = pd.DataFrame({"t1A": [300.0, 300.0, np.nan], "t1B": [np.nan, 500.0, np.nan], **quantiles(["t1A", "t1B"])})
        a, b = 2 * (10 + 25 + 0 + 25 + 10) / 5, 2 * (.05 * 400 + .25 * 300 + .5 * 200 + .75 * 100 + 0) / 5
        got = scoring.innings_loss(d)
        np.testing.assert_allclose(got[:2], [a, (a + b) / 2])
        self.assertTrue(np.isnan(got[2]))
        np.testing.assert_allclose(scoring.innings_loss(pd.DataFrame({"t1": [300.0], **quantiles(["t1"])}), [""]), [a])

    def frame(self, new, old, n=200):
        """n Tests: side A wins all but every fifth, which is drawn; three-way and innings losses as given."""
        res = np.where(np.arange(n) % 5 == 0, "draw", "A")
        d = pd.DataFrame({"fold": "h2019a", "match_id": np.arange(n).astype(str), "first": np.where(np.arange(n) % 2 == 0, "A", "B"), "res": res, "y": np.where(res == "A", 1.0, np.nan), "elo": .5})
        for t, (p, three, innings) in (("new", new), ("old", old)):
            d[t], d[f"{t}_published"], d[f"{t}_toss"], d[f"{t}_draw"], d[f"{t}_three"], d[f"{t}_innings"] = p, p, p, .2, three, innings
        return d

    def test_each_measure_can_stop_the_new_model(self):
        same = (.6, 1.0, 40.0)
        for new, stops in ((same, []), ((.5, 1.0, 40.0), ["two_way"]), ((.6, 1.1, 40.0), ["three_way"]), ((.6, 1.0, 41.0), ["first_innings"]), ((.7, .9, 39.0), [])):
            with tempfile.TemporaryDirectory() as t, mock.patch.object(confirm, "rows", return_value=self.frame(new, same)):
                (Path(t) / "test").mkdir()
                r = confirm.matches("test", ["h2019a"], Path(t))
                self.assertEqual(r["stopped_by"], stops)
                self.assertEqual((r["two_way"]["matches"], r["three_way"]["matches"], r["first_innings"]["matches"]), (160, 200, 200))
                self.assertEqual(len(pd.read_csv(Path(t) / "test" / "sized_matches.csv")), 200)

    def test_after_the_toss(self):
        """Side A wins every decided match and bats first in half of them, so the side batting first wins half; it was said to win 6 and 4 in 10 in turn."""
        r = confirm.after_toss(self.frame((.6, 1, 1), (.8, 1, 1)))
        self.assertEqual(r["matches"], 160)
        self.assertAlmostEqual(r["batting_first_won"], .5)
        self.assertAlmostEqual(r["batting_first_said_new"], .5)
        self.assertAlmostEqual(r["new"], -np.log(.6))
        self.assertAlmostEqual(r["new_minus_old"]["diff"], np.log(.8 / .6))


# %% once
class Once(unittest.TestCase):
    def test_a_second_run_needs_a_reason(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(confirm, "context", side_effect=[{"x": 1}, {"x": 2}]) as run, mock.patch("builtins.print"):
            confirm.once("odi", "context", Path(t), fl=["h2019a"])
            with self.assertRaisesRegex(SystemExit, "made once"):
                confirm.once("odi", "context", Path(t), fl=["h2019a"])
            self.assertEqual(run.call_count, 1)
            confirm.once("odi", "context", Path(t), again="a crash", fl=["h2019a"])
            s = json.loads((Path(t) / "odi" / "sized.json").read_text())
        self.assertEqual((s["context"]["x"], s["earlier"][0]["x"], s["earlier"][0]["run_again_because"]), (2, 1, "a crash"))
        self.assertEqual(set(s["context"]["made"]), {"at", "commit", "changed_since"})


# %% the page's table of outcomes
class Calibration(unittest.TestCase):
    def test_what_was_said_against_what_came(self):
        """Deliveries drawn from known chances: right chances come out at one, chances with too few wickets do not."""
        calibration = scoring.calibration
        rng, n, k = np.random.default_rng(3), 40000, len(CLASSES)
        P = rng.dirichlet(np.full(k, 2.0), n)
        y = (P.cumsum(1) > rng.random(n)[:, None]).argmax(1)
        worth = np.arange(k) / 5.0
        r = pd.DataFrame(dict(match_id=np.repeat(np.arange(n // 200), 200).astype(str), inn=1, y=y, runs_total=worth[y],
                              bat_team=np.repeat(["India", "Oman"], n // 2), bowl_team="England"))
        c = calibration(P, r, P @ worth, [{"from": "2019-01-01"}])
        self.assertEqual([g["group"] for g in c["groups"]], ["Between full members", "With an associate side"])
        for g in c["groups"]:
            self.assertAlmostEqual(g["runs_ratio"], 1.0, delta=0.02)
            self.assertAlmostEqual(g["wkts_ratio"], 1.0, delta=0.04)
        self.assertAlmostEqual(sum(x["pred"] for x in c["classes"]), 1.0, places=6)
        for x in c["classes"]:      # and where an outcome is said to be most likely it comes most often
            self.assertAlmostEqual(x["pred"], x["obs"], delta=0.006)
            self.assertAlmostEqual(x["slope"], x["slope_obs"], delta=0.015)
        w = CLASSES.index("wicket")
        Q = P.copy()
        Q[:, w] *= 0.5
        Q /= Q.sum(1, keepdims=True)
        self.assertLess(calibration(Q, r, Q @ worth, [])["groups"][0]["wkts_ratio"], 0.9)


if __name__ == "__main__":
    unittest.main()
