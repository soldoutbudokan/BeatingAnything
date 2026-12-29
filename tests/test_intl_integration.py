"""Stream 10 (integration): what the published Test build adopted, and that the ODI build and the backtest folds
are not touched by it. Needs no gitignored data; tests that need numba, pyarrow, node or the published exports skip
without them."""
# %% imports
import copy
import dataclasses
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl.backtest import folds
from models.intl.config import FORMATS, STATIC
from models.intl.schedule import known_sub, lineup

ROOT = Path(__file__).resolve().parents[1]
HAS_NODE = shutil.which("node") is not None
try:
    from models.intl import ratings
except ImportError:   # numba is not in the locked test requirements
    ratings = None
try:
    import pyarrow  # noqa: F401
    HAS_PARQUET = True
except ImportError:
    HAS_PARQUET = False


# %% format records
class FormatSettings(unittest.TestCase):
    def test_both_adopt_newcomers_and_neither_a_shock_file(self):
        t, o = FORMATS["test"], FORMATS["odi"]
        self.assertEqual((t.debut_prior, t.sub_unrated, t.shock_file), ("both", True, ""))
        self.assertEqual((o.debut_prior, o.sub_unrated, o.shock_file), ("both", True, ""))

    def test_the_live_odi_model_is_the_one_that_was_confirmed(self):
        """static/hyper_odi.json and the live record against the variant that met 2019 to 2026 (reports/cricket-sized-2026-12-29.md)."""
        from models.intl.backtest import odi
        from models.intl.config import STATIC, sized
        h, spec = json.loads((STATIC / "hyper_odi.json").read_text()), odi.SPECS["odi_sized"]
        self.assertEqual(h["half_life"], spec["half_life"])
        self.assertEqual(sized(h["terms"], h["priors"], **h["more"]), spec["lam"])
        self.assertEqual({k: getattr(FORMATS["odi"], k) for k in spec["fmt"]}, spec["fmt"])

    def test_the_live_test_model_is_the_one_that_was_confirmed(self):
        """static/hyper_test.json and the live record against the variant that met 2019 to 2026, the drawing in included."""
        from models.intl.backtest import variants
        from models.intl.config import STATIC, sized
        h, spec = json.loads((STATIC / "hyper_test.json").read_text()), variants.get("sized")
        self.assertEqual((h["half_life"], sized(h["terms"], h["priors"], **h["more"])), variants.hyper_of(spec))
        self.assertEqual(h["narrow"], spec["narrow"])
        self.assertEqual({k: getattr(FORMATS["test"], k) for k in spec["fmt"]}, spec["fmt"])

    def test_folds_pin_the_adopted_inputs_off(self):
        fm = folds.fold_formats("x", "h2023a", base=tempfile.gettempdir())["test"]
        self.assertEqual((fm.debut_prior, fm.sub_unrated, fm.shock_file), ("", False, ""))
        on = folds.fold_formats("x", "h2023a", base=tempfile.gettempdir(), fmt_over={"debut_prior": "bat", "sub_unrated": True})["test"]
        self.assertEqual((on.debut_prior, on.sub_unrated, on.shock_file), ("bat", True, ""))
        with self.assertRaises(ValueError):   # the static file pools every fold: never inside a fold
            folds.fold_formats("x", "h2023a", base=tempfile.gettempdir(), fmt_over={"shock_file": "shocks_test.json"})

    def test_adopted_variant(self):
        from models.intl.backtest import variants
        a, c = variants.get("adopted"), variants.get("adopted_nodebut")
        self.assertEqual(a["fit_from"], "baseline")
        self.assertEqual(a["fmt"], {"debut_prior": "bat", "sub_unrated": True})
        self.assertEqual(c["fmt"], {"sub_unrated": True})
        self.assertEqual(variants.hyper_of(a), variants.hyper_of(variants.get("baseline")))   # same ball model


# %% the tracked shock file
class ShockFile(unittest.TestCase):
    def test_static_file(self):
        p = STATIC / "shocks_test.json"
        self.assertTrue(p.exists(), "models/intl/static/shocks_test.json is tracked")
        sf = json.loads(p.read_text())
        self.assertEqual(len(sf["folds"]), 8)
        self.assertGreaterEqual(sf["matches"], 100)
        for k in ("L_match", "L_side", "L_inn"):
            L = np.asarray(sf[k])
            self.assertEqual(L.shape, (2, 2))
            self.assertEqual(L[0, 1], 0.0)                       # lower Cholesky factor
            self.assertGreaterEqual(L[0, 0], 0.0)
        self.assertGreater(sf["sd"]["side_w"], sf["sd"]["match_w"])   # the side shock on wickets is the largest term
        self.assertLessEqual(sf["last"], str(pd.Timestamp.today().date()))

    @unittest.skipUnless(HAS_PARQUET, "pyarrow not installed")
    def test_static_sizes_pool_every_fold(self):
        from models.intl.uncertainty import sizing
        from tests.test_intl_uncertainty import synthetic_resid
        with tempfile.TemporaryDirectory() as td:
            for f, d in synthetic_resid(n_match=30).items():
                p = folds.fold_dir("synth", f, td)
                p.mkdir(parents=True)
                d.to_parquet(p / "resid.parquet", index=False)
            out = sizing.static_sizes("synth", base=td, written="2026-12-12")
            pooled = sizing.pool([sizing.moments(sizing.fold_innings("synth", f, td)) for f in folds.FOLDS])
            S = sizing.sizes(pooled)
        self.assertEqual(out["folds"], folds.FOLDS)
        self.assertEqual(out["matches"], 8 * 30)
        self.assertEqual(out["L_side"], sizing.chol(S["side"]))
        self.assertAlmostEqual(out["sd"]["side_r"], 0.3, delta=0.08)   # synthetic scoring-axis side SD


# %% ratings: held-out shocks, unrated-bowler blend
@unittest.skipIf(ratings is None, "numba not installed")
class RatingsInputs(unittest.TestCase):
    def shock(self):
        z = np.zeros((2, 2))
        return {"dir_r": np.ones(11), "dir_w": np.ones(11), "L_match": z, "L_inn": z, "S_match": z, "S_inn": z, "G": np.eye(2),
                "C_match": z, "C_total": z, "n_innings": 10, "n_pairs": 5, "summary": {"match_sd_r": 0.0}, "source": "in-sample since 2019"}

    def test_held_out_shock(self):
        sf = {"L_match": [[0.1, 0], [0.1, 0.05]], "L_side": [[0.09, 0], [0.2, 0.1]], "L_inn": [[0.17, 0], [-0.02, 0]],
              "variant": "baseline", "folds": ["a"], "matches": 153, "innings": 567, "first": "2023-01-02", "last": "2026-11-27",
              "written": "2026-12-12"}
        out = ratings.held_out_shock(dataclasses.replace(FORMATS["test"], shock_file="shocks_test.json"), self.shock(), sf)
        self.assertTrue(np.allclose(out["S_side"], np.asarray(sf["L_side"]) @ np.asarray(sf["L_side"]).T))
        self.assertEqual(out["insample"]["source"], "in-sample since 2019")
        self.assertIn("held-out", out["source"])
        self.assertAlmostEqual(out["summary"]["side_sd_w"], round(float(np.hypot(0.2, 0.1)), 3))

    def test_no_shock_file_in_a_fold_or_for_odi(self):
        fm = folds.fold_formats("x", "h2023a", base=tempfile.gettempdir())["test"]
        self.assertIsNone(ratings.load_shock_file(fm))
        self.assertIsNone(ratings.load_shock_file(FORMATS["odi"]))
        sh = self.shock()
        self.assertIs(ratings.held_out_shock(FORMATS["odi"], sh), sh)

    def test_sub_unrated_blend(self):
        f = pd.DataFrame({"date": pd.to_datetime(["2020-01-01"] * 4 + ["2026-01-01"] * 6),
                          "bowl_subtype": ["OB"] * 4 + ["pace_R", "pace_R", "pace_L", "OB", "SLA", "pace_U"], "legal": True})
        sh = ratings.sub_shares(f)   # the 2020 balls are more than four years before the last
        self.assertEqual(sh["pace"], {"pace_R": 2 / 3, "pace_L": 1 / 3})
        self.assertEqual(sh["spin"], {"OB": 0.5, "LB": 0.0, "SLA": 0.5, "SLW": 0.0})
        v = lambda x: [x] * 11
        sp = {"sub": {s: v(k) for k, s in enumerate(["pace_R", "pace_L", "OB", "LB", "SLA", "SLW"])},
              "sub_lhb": {s: v(0.0) for s in ["pace_R", "pace_L", "OB", "LB", "SLA", "SLW"]},
              "sub_phase": {s: [v(0.0), v(0.0), v(0.0)] for s in ["pace_R", "pace_L", "OB", "LB", "SLA", "SLW"]}}
        ratings.add_sub_unrated(sp, sh)
        self.assertEqual(sp["sub_unrated"], {"pace": "pace_X", "spin": "spin_X"})
        self.assertAlmostEqual(sp["sub"]["pace_X"][0], 1 / 3, places=4)
        self.assertAlmostEqual(sp["sub"]["spin_X"][0], 0.5 * 2 + 0.5 * 4, places=4)


# %% schedule: a bowler's own subtype
def players():
    return {"bt": {"id": "bt", "bowl_group": "spin", "bowl_subtype": "LB", "bat": {"role": "top"}},
            "un": {"id": "un", "bowl_subtype": "pace_U"}}


class ScheduleSubtype(unittest.TestCase):
    def test_known_sub(self):
        self.assertEqual(known_sub(FORMATS["test"], players(), "bt"), "LB")
        self.assertIsNone(known_sub(FORMATS["test"], players(), "un"))        # unknown type: fall back to the blend
        self.assertEqual(known_sub(FORMATS["odi"], players(), "bt"), "LB")
        self.assertIsNone(known_sub(dataclasses.replace(FORMATS["odi"], sub_unrated=False), players(), "bt"))

    def test_announced_xi_roles(self):
        base = {"order": [f"p{k}" for k in range(10)] + ["bt"], "plan": [{"id": "p9", "nb": 50, "mid": 50, "old": 50},
                {"id": "bt", "nb": 50, "mid": 50, "old": 50}], "date": "2026-01-01", "country": "India"}
        team = {"name": "India", "default": base, "last_match": "2026-01-01",
                "squad": [{"id": p, "usage": [0.3, 0.3, 0.3] if p in ("p7", "p8", "p9", "bt") else [0.0, 0.0, 0.0]} for p in base["order"]]}
        ann = [{"cricinfo": str(100 + k), "name": f"N{k}", "pos": "Batter"} for k in range(11)]
        ids = {str(100 + k): p for k, p in enumerate(base["order"])}
        rated = {"bat": set(base["order"]), "bowl": {f"p{k}" for k in range(10)}}   # bt: rated batter, no bowling rating
        lu = lineup(FORMATS["test"], team, "2026-01-09", ann, ids, None, players(), rated)
        self.assertEqual(lu["roles"]["bt"], {"bat": "eleven", "bowl": "spin_front", "sub": "LB"})   # by where he bats, as the fit has a newcomer
        self.assertEqual(lu["source"], "announced XI")
        self.assertEqual(sorted(e["id"] for e in lu["plan"]), ["bt", "p7", "p8", "p9"])   # no extra plan entry for him
        odi = lineup(FORMATS["odi"], team, "2026-01-09", ann, ids, None, players(), rated)
        self.assertEqual((odi["roles"], odi["method"]), ({}, "usual XI"))                  # four bowlers are too few for a plan


# %% calibration offsets retired
class CalibRetired(unittest.TestCase):
    def test_calib_edit_raises(self):
        from models.intl.uncertainty import calib
        with self.assertRaises(RuntimeError):
            calib.make_edit()

    def test_sim_js_has_no_calib(self):
        self.assertNotIn("calib", (ROOT / "docs/models/cricket/sim.js").read_text())


# %% walk-forward snapshot, diagnostics and method page
class Snapshot(unittest.TestCase):
    P = STATIC / "walkforward_test.json"

    @unittest.skipUnless(P.exists(), "walk-forward snapshot not written")
    def test_snapshot_shape(self):
        W = json.loads(self.P.read_text())
        o = W["outcomes"]
        names = [r["forecaster"] for r in o["table"]]
        self.assertTrue(any("as published" in n for n in names))
        self.assertIn("Elo (results only)", names)
        self.assertIn("Coin (50/50)", names)
        self.assertGreaterEqual(o["matches"], 150)
        for r in o["paired"]:
            self.assertLessEqual(r["lo"], r["diff"])
            self.assertLessEqual(r["diff"], r["hi"])
        self.assertLess(self.P.stat().st_size, 60000)

    @unittest.skipUnless(P.exists(), "walk-forward snapshot not written")
    def test_method_sections(self):
        try:
            from models.intl.method import test_sections, weaknesses
        except ImportError as e:   # the fit code needs numba, which CI does not install
            self.skipTest(f"model dependencies not installed: {e}")
        W = json.loads(self.P.read_text())
        dg = {"walkforward": dict(W["outcomes"], note=W["note"]), "market": W.get("market"),
              "shock": {"file": {"matches": 153, "first": "2023-01-02", "last": "2026-11-27"}}}
        head, body = test_sections(dg)
        self.assertIn("Walk-forward result", head)
        self.assertIn("## 11. Walk-forward backtest", body)
        self.assertIn("## 13. What was tested and rejected", body)
        if W.get("market"):
            self.assertIn("has not been shown to beat the market", body)
            self.assertIn("## 12. Against the market", body)
        self.assertIn("home edge is too large", weaknesses(dg))
        self.assertEqual(test_sections({}), ("", ""))


@unittest.skipUnless((FORMATS["test"].export / "sim_params.json").exists(), "published Test exports not present")
class PublishedTest(unittest.TestCase):
    def test_published_params_have_swings_and_no_shocks_beside_them(self):
        sp = json.loads((FORMATS["test"].export / "sim_params.json").read_text())
        self.assertEqual(set(sp["sub_unrated"]), {"pace", "spin"})
        self.assertTrue(sp["swings"])
        self.assertNotIn("L_side", sp["shock"])
        self.assertFalse(np.any(sp["shock"]["L_match"]) or np.any(sp["shock"]["L_inn"]))
        self.assertNotIn("calib", sp)

    @unittest.skipUnless((FORMATS["odi"].export / "sim_params.json").exists(), "published ODI exports not present")
    def test_odi_params_have_swings_and_blended_bowlers(self):
        sp = json.loads((FORMATS["odi"].export / "sim_params.json").read_text())
        self.assertEqual(set(sp["sub_unrated"]), {"pace", "spin"})
        self.assertTrue(sp["swings"])
        self.assertNotIn("L_side", sp["shock"])


@unittest.skipUnless(HAS_NODE, "node not installed")
class EngineFix(unittest.TestCase):
    def test_sub_unrated_changes_unrated_bowlers_only(self):
        from models.intl.uncertainty import simcheck
        p = simcheck.synthetic_params("test")
        job = dict(simcheck.fixtures("test")[1], n=300)          # side B has an unrated pace bowler
        q = copy.deepcopy(p)
        q["sub"]["pace_X"] = [v - 1.0 if k != 5 else 0.0 for k, v in enumerate(q["sub"]["pace_R"])]
        q["sub_lhb"]["pace_X"], q["sub_phase"]["pace_X"] = q["sub_lhb"]["pace_R"], q["sub_phase"]["pace_R"]
        q["sub_unrated"] = {"pace": "pace_X"}
        a = simcheck.run_cli(p, [job], hists=[])["neutral"]["summary"]
        b = simcheck.run_cli(q, [job], hists=[])["neutral"]["summary"]
        self.assertNotEqual(b["A"]["t1_mean"], a["A"]["t1_mean"])
        q.pop("sub_unrated")                                     # the blended rows alone change nothing
        self.assertEqual(simcheck.run_cli(q, [job], hists=[])["neutral"]["summary"], a)

if __name__ == "__main__":
    unittest.main()
