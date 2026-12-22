"""The second ODI walk-forward's declared rules, on made-up matches whose answers are known."""
import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

try:
    from models.intl.backtest import folds, odi, odi_early as oe
except ImportError:                                       # numba and pyarrow are not installed everywhere
    oe = None
try:
    import pyarrow                                        # noqa: F401
except ImportError:
    pyarrow = None

Q = {"q05_t1": -1.645, "q25_t1": -0.674, "q50_t1": 0.0, "q75_t1": 0.674, "q95_t1": 1.645}
sig = lambda z: 1 / (1 + np.exp(-z))


def frame(n=1200, seed=1, said=30.0, fixed=60.0, true=60.0):
    """n matches of three to a series and eight folds to a run; totals spread by `true` runs, the base says `said` and the
    shock build `fixed`."""
    rng = np.random.default_rng(seed)
    z = rng.normal(0, 0.6, n)
    d = pd.DataFrame(dict(match_id=np.arange(n).astype(str), A="India", B=np.where(np.arange(n) % 3 == 0, "Nepal", "England"),
                          y=(rng.random(n) < sig(z)).astype(float), home=np.where(np.arange(n) % 2 == 0, "A", None),
                          series=(np.arange(n) // 3).astype(str), fold=(np.arange(n) * 16 // n).astype(str), f_pre=sig(z), f_pre_shock=sig(z), elo_A=sig(z),
                          t1_full=True, t1=250 + rng.normal(0, true, n)))
    for tag, sd in (("", said), ("_shock", fixed)):
        d["x_t1" + tag] = 250.0
        for q, v in Q.items():
            d[q + tag] = 250 + v * sd
    return d


@unittest.skipIf(oe is None, "model dependencies not installed")
class Numbers(unittest.TestCase):
    def run_tests(self, d, n_new=600, n_boot=400):
        return oe.tests(d, np.arange(len(d)) < n_new, n_boot=n_boot)

    def test_a_range_too_narrow_and_mended(self):
        out = self.run_tests(frame(), n_boot=800)
        r = out["rules"]
        self.assertTrue(r["R1 the range is too narrow"])
        self.assertTrue(r["R2 all four parts hold"], r)
        self.assertEqual(out["matches"]["new"], dict(odis=600, first_innings=600, associate=200, home=300))
        self.assertAlmostEqual(out["coverage"]["in_90"]["new, shock"]["mean"], 0.9, delta=0.03)
        self.assertAlmostEqual(out["coverage"]["in_50"]["new, shock"]["mean"], 0.5, delta=0.05)
        self.assertAlmostEqual(out["coverage"]["in_90"]["new, base"]["mean"], 0.59, delta=0.05)     # 1.645 x 30 / 60 either side
        self.assertLess(out["interval_score"]["new"]["shock_minus_base"]["hi"], 0)
        self.assertEqual(out["shock_minus_base"]["both"]["mean"], 0.0)
        self.assertFalse(r["R3 confirmed"] or r["R4 confirmed"] or r["R5 confirmed"])

    def test_every_number_comes_from_its_own_rows_and_columns(self):
        """The two runs, the two builds and every column differ; each mean is worked out again by hand."""
        rng = np.random.default_rng(4)
        d = frame(900, seed=3)
        for c in ("f_pre", "f_pre_shock", "elo_A"):
            d[c] = sig(rng.normal(0, 1, 900) + (np.arange(900) < 500) * 0.3)
        for tag in ("", "_shock"):
            d["x_t1" + tag] = rng.normal(250, 20, 900)
            for q, v in Q.items():
                d[q + tag] = d["x_t1" + tag] + v * rng.uniform(20, 70, 900)
        d["t1_full"] = rng.random(900) < 0.8
        d.loc[d.index % 7 == 0, "A"] = "Oman"                                       # sometimes both sides are associates
        d.loc[d.index % 11 == 0, "y"] = 0.5
        out = self.run_tests(d, 500, 200)
        ll = lambda p, y: -(y * np.log(p) + (1 - y) * np.log(1 - p))
        blend = sig((np.log(d.f_pre / (1 - d.f_pre)) + np.log(d.elo_A / (1 - d.elo_A))) / 2)
        assoc = (d.A == "Oman") | (d.B == "Nepal")
        for part, k in (("new", d.index < 500), ("first run", d.index >= 500), ("both", d.index >= 0)):
            f = k & d.t1_full
            for c, a, b in (("in_90", "q05_t1", "q95_t1"), ("in_50", "q25_t1", "q75_t1")):
                for name, tag in (("base", ""), ("shock", "_shock")):
                    self.assertAlmostEqual(out["coverage"][c][f"{part}, {name}"]["mean"], ((d.t1 >= d[a + tag]) & (d.t1 <= d[b + tag]))[f].mean(), places=9)
            w = {t: (d["q95_t1" + t] - d["q05_t1" + t]) + 20 * (d["q05_t1" + t] - d.t1).clip(0) + 20 * (d.t1 - d["q95_t1" + t]).clip(0) for t in ("", "_shock")}
            got = out["interval_score"][part]
            self.assertAlmostEqual(got["base"], w[""][f].mean(), places=7)
            self.assertAlmostEqual(got["shock_minus_base"]["mean"], (w["_shock"] - w[""])[f].mean(), places=7)
            self.assertAlmostEqual(out["shock_minus_base"][part]["mean"], (ll(d.f_pre_shock, d.y) - ll(d.f_pre, d.y))[k].mean(), places=9)
            r3 = out["R3_blend_minus_model_associates"][part]
            self.assertEqual(r3["n"], int((k & assoc).sum()))
            self.assertAlmostEqual(r3["mean"], (ll(blend, d.y) - ll(d.f_pre, d.y))[k & assoc].mean(), places=9)
            r4 = out["R4_home_won_minus_quoted"][part]
            self.assertEqual(r4["n"], int((k & (d.home == "A")).sum()))
            self.assertAlmostEqual(r4["mean"], (d.y - d.f_pre)[k & (d.home == "A")].mean(), places=9)
            r5 = out["R5_first_innings_minus_actual"][part]
            self.assertAlmostEqual(r5["mean"], (d.x_t1 - d.t1)[f].mean(), places=7)
            self.assertAlmostEqual(r5["folds_95"]["mean"], r5["mean"], places=7)
            self.assertLess(r5["folds_983"]["lo"], r5["folds_95"]["lo"])
            self.assertAlmostEqual(out["R6"]["model minus Elo"][part]["mean"], (ll(d.f_pre, d.y) - ll(d.elo_A, d.y))[k].mean(), places=9)
            self.assertAlmostEqual(out["R6"]["blend minus Elo"][part]["mean"], (ll(blend, d.y) - ll(d.elo_A, d.y))[k].mean(), places=9)
        for k in ("R3_blend_minus_model_associates", "R4_home_won_minus_quoted"):
            self.assertLess(out[k]["new"]["lo_wide"], out[k]["new"]["lo"])
            self.assertGreater(out[k]["new"]["hi_wide"], out[k]["new"]["hi"])

    def test_first_innings_are_resampled_by_series_and_win_chances_by_match(self):
        seen = []
        real = oe.mean_ci
        with mock.patch.object(oe, "mean_ci", side_effect=lambda x, groups=None, n_boot=0, also=None: seen.append((len(x), groups is not None)) or real(x, groups, 50, also)):
            d = frame(300)
            d["t1_full"] = np.arange(300) % 5 > 0
            self.run_tests(d, 100)
        by = pd.Series([g for _, g in seen], index=[n for n, _ in seen])
        self.assertTrue(by[[80, 160, 240]].all())                                   # full first innings of a run
        self.assertFalse(by[[100, 200, 300]].any())                                 # whole matches

    def test_short_innings_do_not_count(self):
        d = frame()
        d.loc[:299, "t1_full"] = False
        d.loc[:299, "t1"] = 5000.0
        out = self.run_tests(d)
        self.assertEqual(out["coverage"]["in_90"]["new, base"]["n"], 300)
        self.assertAlmostEqual(out["R5_first_innings_minus_actual"]["new"]["mean"], 0.0, delta=10)


@unittest.skipIf(oe is None, "model dependencies not installed")
class Rules(unittest.TestCase):
    """rules() on numbers written by hand: each decision reads one interval of one set of matches."""
    def setUp(self):
        ci = lambda lo, hi, **k: dict(n=9, mean=(lo + hi) / 2, lo=lo, hi=hi, lo_wide=lo - 0.01, hi_wide=hi + 0.01, **k)
        parts = ("new", "first run", "both")
        self.ok = {"coverage": {"in_90": {f"{p}, {b}": ci(*v) for p in parts for b, v in (("base", (0.80, 0.88)), ("shock", (0.87, 0.93)))}},
                   "shock_minus_base": {p: ci(-0.008, 0.001) for p in parts}, "interval_score": {p: {"shock_minus_base": ci(-9.0, 3.0)} for p in parts},
                   "R3_blend_minus_model_associates": {p: ci(-0.09, -0.02) for p in parts}, "R4_home_won_minus_quoted": {p: ci(0.02, 0.09) for p in parts},
                   "R5_first_innings_minus_actual": {p: dict(ci(-15, -3), folds_95=dict(lo=-17, hi=-2), folds_983=dict(lo=-20, hi=-1)) for p in parts}}
        self.keys = ["R1 the range is too narrow", "R2 all four parts hold", "R3 confirmed", "R4 confirmed", "R5 confirmed"]

    def said(self, change=lambda o: None):
        o = copy.deepcopy(self.ok)
        change(o)
        r = oe.rules(o)
        return "".join("Y" if r[k] else "n" for k in self.keys), "".join("Y" if r["R2 parts"][k] else "n" for k in "abcd")

    def test_all_hold(self):
        self.assertEqual(self.said(), ("YYYYY", "YYYY"))

    def test_each_decision_reads_its_own_number(self):
        cov = lambda key, **v: lambda o: o["coverage"]["in_90"][key].update(v)
        part = lambda k, p, **v: lambda o: o[k][p].update(v)
        cases = [
            (cov("new, base", hi=0.91), ("nnYYY", "nYYY")),                         # the mean is still below 90%
            (cov("new, shock", hi=0.89), ("YnYYY", "YnYY")),                        # still too narrow
            (cov("new, shock", lo=0.91, hi=0.95), ("YnYYY", "YnYY")),               # now too wide
            (part("shock_minus_base", "both", hi=0.0031), ("YnYYY", "YYnY")),
            (lambda o: o["interval_score"]["new"]["shock_minus_base"].update(lo=0.1), ("YnYYY", "YYYn")),
            (part("R3_blend_minus_model_associates", "new", hi_wide=0.001), ("YYnYY", "YYYY")),
            (part("R4_home_won_minus_quoted", "new", lo_wide=-0.001), ("YYYnY", "YYYY")),
            (part("R5_first_innings_minus_actual", "new", folds_983=dict(lo=-20, hi=0.5)), ("YYYYn", "YYYY")),
        ]
        for change, want in cases:
            self.assertEqual(self.said(change), want)

    def test_nothing_else_is_read(self):
        def elsewhere(o):
            for p in ("first run", "both"):
                o["coverage"]["in_90"][f"{p}, base"].update(hi=0.95)
                o["coverage"]["in_90"][f"{p}, shock"].update(lo=0.2, hi=0.3)
                o["interval_score"][p]["shock_minus_base"].update(lo=5.0, hi=9.0)
                o["R3_blend_minus_model_associates"][p].update(hi=0.5, hi_wide=0.6)
                o["R4_home_won_minus_quoted"][p].update(lo=-0.5, lo_wide=-0.6)
                o["R5_first_innings_minus_actual"][p].update(hi=9, hi_wide=9, folds_95=dict(lo=-1, hi=9), folds_983=dict(lo=-1, hi=9))
            for p in ("new", "first run"):
                o["shock_minus_base"][p].update(hi=0.2)
            o["R5_first_innings_minus_actual"]["new"].update(hi=9, hi_wide=9, folds_95=dict(lo=-1, hi=9))
        self.assertEqual(self.said(elsewhere), ("YYYYY", "YYYY"))


@unittest.skipIf(oe is None, "model dependencies not installed")
class Pieces(unittest.TestCase):
    def test_interval_score(self):
        np.testing.assert_allclose(oe.interval_score([200, 200, 200], [300, 300, 300], [250, 190, 302]), [100, 300, 140])

    def test_whole_series_are_resampled(self):
        x, g = np.repeat([0.0, 1.0] * 10, 5), np.repeat(np.arange(20), 5)
        a, b = oe.mean_ci(x, None, 500), oe.mean_ci(x, g, 500)
        self.assertGreater(b["hi"] - b["lo"], 1.5 * (a["hi"] - a["lo"]))

    def test_the_interval_on_fold_means(self):
        r = oe.fold_ci([1, 1, 3, 3, 5, 5], [0, 0, 1, 1, 2, 2], 95)                  # means 1, 3, 5: se 2 / sqrt(3), t with 2 df 4.303
        self.assertEqual((r["folds"], r["mean"]), (3, 3.0))
        self.assertAlmostEqual(r["hi"] - 3, 4.3027 * 2 / 3 ** 0.5, places=3)
        self.assertAlmostEqual(r["hi"] - 3, 3 - r["lo"])
        self.assertAlmostEqual(oe.fold_ci([0, 0, 0, 4, 8], [0, 0, 0, 1, 2], 95)["mean"], 2.4)       # weighted by size
        rng = np.random.default_rng(0)
        drift = np.repeat([-20.0, 20.0] * 4, 40) + rng.normal(0, 60, 320)            # half-years twenty runs either side of zero
        by_fold, by_match = oe.fold_ci(drift, np.repeat(np.arange(8), 40), 95), oe.mean_ci(drift, None, 500)
        self.assertGreater(by_fold["hi"] - by_fold["lo"], 1.3 * (by_match["hi"] - by_match["lo"]))

    def test_the_slope_finds_the_scale(self):
        rng = np.random.default_rng(1)
        z = rng.normal(0, 1, 20000)
        y = (rng.random(20000) < sig(z)).astype(float)
        self.assertAlmostEqual(oe.slope(sig(z), y)["slope"], 1.0, delta=0.05)
        self.assertAlmostEqual(oe.slope(sig(2 * z), y)["slope"], 0.5, delta=0.03)                 # twice too sure
        self.assertAlmostEqual(oe.slope(sig(rng.normal(0, 1, 20000)), y)["slope"], 0.0, delta=0.05)

    def test_by_members(self):
        d = pd.DataFrame(dict(A=["India", "India", "Oman", "Oman", "England", "India"], B=["England", "Oman", "India", "Nepal", "India", "England"],
                              y=[1.0, 0.0, 0.0, 1.0, 1.0, 0.5], f_pre=[0.6, 0.7, 0.2, 0.4, 0.3, 0.9], elo_A=0.5))
        r = {x["sides"]: x for x in oe.by_members(d)}
        self.assertEqual([r[k]["n"] for k in ("two full members", "one of each", "two associates")], [2, 2, 1])
        self.assertAlmostEqual(r["one of each"]["said"], 0.75)          # the full member's chance: 0.7 and 1 - 0.2
        self.assertAlmostEqual(r["one of each"]["won"], 0.5)
        self.assertAlmostEqual(r["two full members"]["said"], 0.65)     # the favourite's: 0.6 and 1 - 0.3
        self.assertAlmostEqual(r["two full members"]["won"], 0.5)
        self.assertAlmostEqual(r["two associates"]["loss_model"], -np.log(0.4))

    def test_the_base_shocks_read_four_years_or_since_2019(self):
        """An early fold's published recipe has no innings since 2019 to read; every later build is unchanged."""
        from types import SimpleNamespace
        from models.intl import config
        try:
            from models.intl import ratings
        except ImportError:
            self.skipTest("numba not installed")
        f = pd.DataFrame({"date": pd.date_range("2012-01-01", "2026-12-01", freq="7D")})

        def first(pool_since):
            M = SimpleNamespace(fmt=SimpleNamespace(pool_since=pool_since), idx=None, lam=None, W=np.zeros((1, 2)))
            with mock.patch.object(ratings, "build_design", side_effect=lambda r, *a: (None, np.zeros((len(r), 1)))):
                r, eta, source = ratings.shock_rows(M, f)
            self.assertEqual(len(r), len(eta))
            return r["date"].min(), source
        for fold, since in (("h2019a", "2015-01-01"), ("f2022", "2018-07-01"), ("h2023a", "2019-01-01"), ("h2026b", "2019-01-01")):
            d, source = first(odi.formats(odi.VARIANT, fold)["odi"].pool_since)
            self.assertTrue(pd.Timestamp(since) <= d < pd.Timestamp(since) + pd.Timedelta(days=7), (fold, d))
            self.assertEqual(source, f"in-sample since {since[:4]}")
        for fmt in config.FORMATS.values():
            self.assertEqual(first(fmt.pool_since)[1], "in-sample since 2019")
        self.assertEqual(len(folds.EARLY), 8)

    def test_the_shock_sizes_come_from_the_first_run(self):
        from models.intl.uncertainty import sizing
        seen = {}

        def fake(variant, fold, mode, base, fold_list):
            seen.update(fold=fold, folds=[f for f in fold_list if f != fold])
            return {"S": {a: np.eye(2) for a in sizing.AXES}, "folds": seen["folds"], "matches": 1}
        with mock.patch.object(sizing, "fold_sizes", side_effect=fake), mock.patch.object(odi.Path, "exists", return_value=True):
            odi.held_out_shocks("f2020")
        self.assertEqual(seen["folds"], folds.STANDARD)
        self.assertTrue(set(folds.EARLY).isdisjoint(seen["folds"]))


@unittest.skipIf(oe is None, "model dependencies not installed")
class Files(unittest.TestCase):
    @unittest.skipIf(pyarrow is None, "pyarrow not installed")
    def test_block_keeps_the_two_builds_apart(self):
        rows = pd.DataFrame(dict(match_id=["1", "2"], date=pd.to_datetime(["2019-02-01", "2019-03-01"]), A=["India", "Oman"], B=["England", "Nepal"],
                                 team1=["India", "Nepal"], team2=["England", "Oman"], event="x", season="2019", p_tie=0.02, q_tie=0.02))
        elo = pd.DataFrame(dict(match_id=[1, 2], A=["India", "Oman"], elo_A=[0.7, 0.4], elo_cut_A=[0.7, 0.4], elo0_A=[0.7, 0.4]))
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / odi.VARIANT / "h2019a"
            d.mkdir(parents=True)
            for name, k in (("base", 1.0), ("shock", 2.0)):
                x = rows.assign(p_A=[0.1 * k, 0.2 * k], q_A=[0.15 * k, 0.25 * k], x_t1=100 * k, sd_t1=10 * k)
                for j, q in enumerate(Q):
                    x[q] = 100 * k + j
                x.to_parquet(d / f"sim_{name}.parquet")
            b = oe.block(["h2019a"], elo, Path(tmp))
            np.testing.assert_allclose(b[["f_pre", "f_pre_shock", "f_toss_shock"]].iloc[0], [0.11, 0.21, 0.31])
            np.testing.assert_allclose(b[["q05_t1", "q95_t1", "q05_t1_shock", "q95_t1_shock", "x_t1", "x_t1_shock"]].iloc[1], [100, 104, 200, 204, 100, 200])
            np.testing.assert_allclose(b["elo_A"], [0.7, 0.4])
            pd.read_parquet(d / "sim_shock.parquet").iloc[:1].to_parquet(d / "sim_shock.parquet")
            with self.assertRaisesRegex(ValueError, "held-out shocks"):
                oe.block(["h2019a"], elo, Path(tmp))

    def test_main_scores_the_early_folds_as_the_new_ones(self):
        calls = {}
        cols = ["date", "team1", "team2", "country", "venue", "first", "res", "reduced", "unrated", "p_A", "p_B", "p_tie", "q_A", "q_B", "q_tie", "f_toss", "f_toss_shock", "elo_cut_A"]
        elo = pd.DataFrame([dict(K=1, H=2, decay=0, assoc=3, tune_ll=4, tune_n=5, tuned_to="2019-01-01")])

        def fake_block(fold_list, e, base=None):
            early = list(fold_list) == list(folds.EARLY)
            calls["early" if early else "first"] = (list(fold_list), e)
            d = frame(40 if early else 60, seed=int(early)).assign(**{c: 0 for c in cols})
            return d.assign(match_id=("e" if early else "f") + d["match_id"])

        def fake_tests(d, new):
            calls["new"] = d["match_id"][new].tolist()
            calls["old"] = d["match_id"][~new].tolist()
            return {}
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for f in folds.EARLY:
                (tmp / f).mkdir()
                (tmp / f / "meta.json").write_text(json.dumps(dict(fold=f, cut="x", iters=3, secs=1, message="ok")))
            with mock.patch.object(oe.odi, "build_elo", side_effect=lambda fl, out: calls.update(elo=(list(fl), out)) or elo), \
                    mock.patch.multiple(oe, block=fake_block, tests=fake_tests, RESULTS=tmp / "r.json", FORECASTS=tmp / "f.csv"), \
                    mock.patch.object(oe.folds, "fold_dir", side_effect=lambda v, f: tmp / f), contextlib.redirect_stdout(io.StringIO()):
                oe.main()
            saved, r = pd.read_csv(tmp / "f.csv"), json.loads((tmp / "r.json").read_text())
        self.assertEqual(calls["elo"], (list(folds.EARLY), oe.ELO))
        self.assertIs(calls["early"][1], elo)
        self.assertEqual((calls["first"][0], calls["first"][1]), (folds.STANDARD, None))
        self.assertTrue(len(calls["new"]) == 40 and all(x.startswith("e") for x in calls["new"]) and all(x.startswith("f") for x in calls["old"]))
        self.assertTrue(len(saved) == 40 and saved["match_id"].str.startswith("e").all())
        self.assertEqual(([x["fold"] for x in r["folds"]], r["elo"]["tuned_to"]), (list(folds.EARLY), "2019-01-01"))


if __name__ == "__main__":
    unittest.main()
