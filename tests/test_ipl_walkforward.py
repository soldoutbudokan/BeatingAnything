"""IPL walk-forward: the Elo benchmark, the fold cut-off and what each step reads, and the scoring against prices."""
import contextlib
import io
import json
import pickle
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from models.intl.config import file_stamp
from models.ipl import newmen, process
from models.ipl import walkforward as wf
from models.ipl.market import walkforward_score as ws
from models.ipl.prep import AGE_LABELS

try:
    import numba
except ImportError:   # not in the locked test requirements
    numba = None


def season(rows):
    m = pd.DataFrame(rows, columns=["match_id", "date", "team1", "team2", "winner", "result"])
    m["date"] = pd.to_datetime(m["date"])
    m["year"] = m["date"].dt.year
    return m


class Elo(unittest.TestCase):
    def test_expected_score_is_made_before_the_update(self):
        m = season([("1", "2020-04-01", "A", "B", "A", "win"), ("2", "2020-04-02", "A", "B", "B", "win")])
        e = wf.elo(m, K=20, carry=1.0)
        self.assertAlmostEqual(e[0], 0.5)
        self.assertAlmostEqual(e[1], 1 / (1 + 10 ** (-20 / 400)))   # A +10, B -10 after the first match

    def test_only_wins_update_and_a_new_season_shrinks(self):
        m = season([("1", "2020-04-01", "A", "B", "A", "win"), ("2", "2020-04-02", "A", "B", "", "no result"),
                    ("3", "2020-04-03", "A", "B", "A", "tie"), ("4", "2021-04-01", "A", "B", "A", "win"),
                    ("5", "2021-04-02", "C", "A", "C", "win")])
        e = wf.elo(m, K=20, carry=0.5)
        self.assertAlmostEqual(e[1], e[2])                           # the no-result moved nothing
        self.assertAlmostEqual(e[3], 1 / (1 + 10 ** (-10 / 400)))    # half of the 20-point gap is carried
        self.assertLess(e[4], 0.5)                                   # a new side starts at the base, below A

    def test_a_later_result_cannot_move_an_earlier_forecast(self):
        a = season([("1", "2020-04-01", "A", "B", "A", "win"), ("2", "2020-04-02", "A", "B", "B", "win"),
                    ("3", "2021-04-01", "A", "B", "A", "win")])
        b = a.copy()
        b.loc[2, "winner"] = "B"
        np.testing.assert_allclose(wf.elo(a, 16, 0.7), wf.elo(b, 16, 0.7))

    def test_settings_are_picked_before_the_first_scored_season(self):
        rng = np.random.default_rng(1)
        rows = []
        for y in range(2012, 2026):
            for k in range(30):
                t1, t2 = rng.choice(["A", "B", "C", "D"], 2, replace=False)
                rows.append((f"{y}{k:02d}", f"{y}-04-{1 + k % 28:02d}", t1, t2, min(t1, t2) if rng.random() < 0.7 else max(t1, t2), "win"))
        m = season(rows).sort_values(["date", "match_id"]).reset_index(drop=True)
        cfg = wf.tune_elo(m, 2023)
        late = m["year"] >= 2023
        m2 = m.copy()
        m2.loc[late, "winner"] = np.where(m2.loc[late, "winner"] == m2.loc[late, "team1"], m2.loc[late, "team2"], m2.loc[late, "team1"])
        self.assertEqual(wf.tune_elo(m2, 2023), cfg)
        self.assertEqual(cfg["tune_seasons"], [2012, 2022])
        self.assertEqual(cfg["tune_matches"], 11 * 30)
        self.assertIn(cfg["K"], wf.ELO_GRID["K"])


class Folds(unittest.TestCase):
    def test_cutoff_is_the_first_match_of_the_season(self):
        m = season([("1", "2023-05-28", "A", "B", "A", "win"), ("2", "2024-03-22", "A", "B", "A", "win"),
                    ("3", "2024-03-23", "A", "B", "A", "win")])
        self.assertEqual(wf.cutoff(m, 2024), pd.Timestamp("2024-03-22"))
        with self.assertRaises(ValueError):
            wf.cutoff(m, 2025)

    def test_unseen_players_are_dropped_and_positions_kept(self):
        self.assertEqual(wf.seen_only({"a": 0, "b": 1, "c": 2}, {"a", "c", "z"}), {"a": 0, "c": 2})

    def test_the_shock_direction_is_the_one_that_goes_with_scoring(self):
        rng = np.random.default_rng(4)
        u = np.array([0.5, -0.5, 0.5, 0.0, 0.5])                     # what a higher-scoring season looks like
        years = list(range(2008, 2023))
        runs = {y: 1.3 + 0.01 * (y - 2008) for y in years}
        runs[2022] = runs[2017]                                      # two seasons that scored alike
        other = np.array([0.5, 0.5, 0.0, 0.7, 0.0])
        cs = np.stack([20 * (runs[y] - 1.3) * u + 0.02 * rng.normal(size=5) for y in years] + [9 * other])
        cs[years.index(2022)] += 0.3 * other                         # and differ in something else
        labels = [f"IPL|{y}" for y in years] + ["IPL|2023"]
        v = wf.scoring_direction(cs, labels, runs)
        self.assertAlmostEqual(float(v @ v), 1.0)
        self.assertGreater(float(v @ u), 0.97)
        pair = cs[labels.index("IPL|2022")] - cs[labels.index("IPL|2017")]
        self.assertLess(float(pair @ u) / np.sqrt(pair @ pair), 0.3)  # the two-season rule finds the wrong one
        moved = cs.copy()
        moved[-1] = -5 * other                                       # the forecast season itself is not read
        np.testing.assert_allclose(wf.scoring_direction(moved, labels, runs), v)


@contextlib.contextmanager
def stubs(**modules):
    """Stand-ins for modules that need numba: stubs(models__ipl__fit=dict(load=...))."""
    made = {}
    for name, attrs in modules.items():
        made[name.replace("__", ".")] = m = types.ModuleType(name.replace("__", "."))
        m.__dict__.update(attrs)
    with mock.patch.dict(sys.modules, made):
        yield


class NothingFromTheSeason(unittest.TestCase):
    """What each step of a fold reads, with the heavy parts replaced by stand-ins."""
    CUT = pd.Timestamp("2023-03-31")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        for q in (mock.patch.object(wf, "PROC", self.tmp), mock.patch.object(wf, "OUT", self.tmp),
                  mock.patch.object(wf, "FORECASTS", self.tmp / "forecasts.csv"), mock.patch.object(pd.DataFrame, "to_parquet"),
                  mock.patch.object(wf, "stamp", lambda: "of" + wf.DESIGN)):
            q.start()
            self.addCleanup(q.stop)
        for y in (2022, 2023):                                               # what write_sim_params leaves, which is a stand-in here
            wf.params_path(y).write_text(f'{{"season": {y}}}')
        rows = [("2021-04-10", 1, "a", "w"), ("2022-04-10", 2, "b", "x"), ("2023-03-30", 0, "c", "y"),    # another league, the day before
                ("2023-03-31", 6, "d", "z"), ("2024-04-10", 6, "d", "z")]
        self.f = pd.DataFrame(rows, columns=["date", "runs_total", "batter", "bowler"]).assign(venue="v", reduced=False)
        self.f["date"] = pd.to_datetime(self.f["date"])
        self.f["comp"] = np.where(self.f["runs_total"] == 0, "BBL", "IPL")

    @staticmethod
    def saved(fitr, D, idx, H, lam, ref, **more):
        return dict(W=fitr.W, blocks=D.blocks, ref_date=str(ref.date()), **more)

    def test_a_sized_fold_starts_from_the_one_before_and_keeps_its_own_files(self):
        got, m = {}, season([("1", "2023-03-31", "A", "B", "A", "win")])
        fitted = types.SimpleNamespace(W=np.ones((2, 2)), n=3, nit=4, res=types.SimpleNamespace(nit=3, fun=1.0, message="done"))
        fit_model = lambda *a, **k: got.update(k) or (fitted, types.SimpleNamespace(blocks={"level": (0, ["all"], "lv")}, p=2), "index")
        final = dict(best_hyper=lambda path: got.update(path=path) or (4.0, {"priors": "t20"}, {"narrow": {"bat": 0.9}}), STATIC=self.tmp, saved=self.saved,
                     drawn_in=lambda m, f, cov, sizes: got.update(seen=f, sizes=sizes) or m)
        with mock.patch.object(wf, "DESIGN", "_t20"), mock.patch.object(wf, "ipl_matches", return_value=m), \
                mock.patch.object(wf, "fold_covariates", return_value=pd.DataFrame(index=["a"])), \
                stubs(models__ipl__fit=dict(fit_model=fit_model, indices=None, load=None), models__ipl__final_fit=final):
            W, blocks = wf.fit_fold(2023, self.f, "full data", pd.DataFrame(), warm=("W", "blocks"), verbose=False)
        self.assertEqual((got["start"], got["path"].name), (("W", "blocks"), "hyper_t20.json"))
        self.assertEqual(got["sizes"], {"bat": 0.9})
        self.before(got["seen"])                                             # men are drawn to the average of those bowled at by then
        self.assertNotIn("checkpoint", got)                                  # the published design's checkpoint is not touched
        self.assertEqual((W.tolist(), list(blocks)), (np.ones((2, 2)).tolist(), ["level"]))
        self.assertEqual([p.name for p in self.tmp.glob("model*")], ["model_wf_t20_2023.pkl"])

    def before(self, frame):
        self.assertEqual(len(frame), 3)
        self.assertLess(frame["date"].max(), self.CUT)

    def test_the_fit_reads_only_deliveries_before_the_first_match(self):
        got = {}
        fitted = types.SimpleNamespace(W=np.zeros((2, 2)), n=3, opts={}, nit=4, hessian_diag=lambda: np.ones((2, 2)),
                                       res=types.SimpleNamespace(nit=3, fun=1.0, message="done"))

        def fit_model(train, cov, lam, H, ref, **k):
            got.update(train=train, ref=ref, used=cov)
            return fitted, types.SimpleNamespace(blocks={}, p=2), None

        def covariates(train, styles, cov_all):
            got.update(cov=train)
            return pd.DataFrame(index=["a"])
        m = season([("1", "2023-03-31", "A", "B", "A", "win"), ("2", "2023-04-01", "A", "B", "A", "win")])
        with mock.patch.object(wf, "ipl_matches", return_value=m), mock.patch.object(wf, "fold_covariates", side_effect=covariates), \
                stubs(models__ipl__fit=dict(fit_model=fit_model, indices=lambda f: {}, load=None),
                      models__ipl__final_fit=dict(best_hyper=lambda path: (10.0, {}, None), STATIC=self.tmp, saved=self.saved, drawn_in=lambda m, *a: m)):
            wf.fit_fold(2023, self.f, "full data", pd.DataFrame(), verbose=False)
        self.before(got["train"])
        self.before(got["cov"])
        self.assertEqual(list(got["used"].index), ["a"])                     # the fold's covariates, not the full data's
        self.assertEqual(got["ref"], pd.Timestamp("2023-03-30"))
        saved = pickle.loads((self.tmp / "model_wf_2023.pkl").read_bytes())
        self.assertEqual((saved["cutoff"], saved["ref_date"], saved["stamp"]), ("2023-03-31", "2023-03-30", "of"))

    def test_covariates_come_from_the_training_deliveries(self):
        full = pd.DataFrame({"overs_per_match": [9.0, 9.0], "dob": ["1990-01-01", "1995-01-01"]}, index=["a", "later"])
        with stubs(models__ipl__prep=dict(player_covariates=lambda train, styles: pd.DataFrame({"overs_per_match": [1.0]}, index=["a"]))):
            c = wf.fold_covariates("train", "styles", full)
        self.assertEqual(c.to_dict("index"), {"a": {"overs_per_match": 1.0, "dob": "1990-01-01"}})    # only the date of birth is carried over

    def test_the_simulator_parameters_read_only_those_deliveries(self):
        M = types.SimpleNamespace(sized=False, m={"cutoff": "2023-03-31", "iters": 3, "stamp": "of"}, blk=lambda k: np.array([[1.0, 0], [2, 0], [9, 9]]),
                                  blocks={"cs": (None, ["IPL|2021", "IPL|2022", "IPL|2023"])},
                                  bat_pos={"a": 0, "b": 1, "c": 2, "d": 3}, bowl_pos={"w": 0, "x": 1, "y": 2, "z": 3})
        got, read = {}, []

        def shock(M, train, *a, since, direction):
            got.update(shock=train, since=since, direction=direction)
            return dict(sd=0.3, innings_sd=0.4, dir=direction, n_matches=2, runs_per_ball_per_unit=0.1)
        ratings = dict(Model=lambda path, given: M, estimate_match_shock=shock, lost_and_strike=None, ipl_day=None,
                       extras_dists=lambda train, since: got.update(extras=train, extras_since=since) or ({}, {}),
                       folded_players=lambda *a, **k: got.update(ref=k["ref_date"]) or (0, 0, 0, 0),
                       last_played=lambda train: got.update(last=train), load_people=lambda: None,
                       write_sim_params=lambda M, *a, **k: got.update(pool=a[5], venues=a[6], bat=M.bat_pos, **k))
        with stubs(models__ipl__ratings=ratings), \
                mock.patch.object(pd, "read_parquet", side_effect=lambda path: read.append(Path(path).name) or pd.DataFrame()):
            info = wf.write_params(2023, self.f, pd.DataFrame())
            M.m["iters"] = wf.MAXITER
            self.assertFalse(wf.write_params(2023, self.f, pd.DataFrame())["converged"])
        self.assertTrue(info["converged"])
        self.assertEqual((info["stamp"], info["params"]), ("of", file_stamp(self.tmp / "sim_params_roll_2023.json")))
        self.assertEqual(set(read), {"covariates_wf_2023.parquet"})
        self.assertEqual((got["since"], got["extras_since"]), ("2019-01-01", "2020-01-01"))
        for k in ("shock", "extras", "last"):
            self.before(got[k])
        self.assertEqual(got["ref"], self.CUT)
        self.assertEqual(got["pool"], list("abcwxy"))                        # d and z first play in the season itself
        self.assertEqual((got["env_alias"], got["default_env"]), ({"IPL|2023": "IPL|2022"}, "IPL|2022"))
        np.testing.assert_allclose(got["direction"], [1.0, 0.0])

    def test_the_lineups_use_the_folds_own_covariates_and_parameters(self):
        m = season([("1", "2022-04-01", "A", "B", "A", "win"), ("2", "2023-04-01", "A", "B", "B", "win"), ("3", "2023-04-02", "A", "B", "", "no result")])
        H = types.SimpleNamespace(m=m.assign(reduced=False, venue="v"), bat_first={"2": "B"}, t1={"2": 170.0}, cov="full data")
        read, calls = [], []

        def forecast(P, H, r, state, n, seed):
            calls.append((P.name, H.cov, r.match_id, state, n))
            return {"p_team1": 0.5}
        with mock.patch.object(process, "History", return_value=H), mock.patch.object(process, "forecast", side_effect=forecast), \
                mock.patch("models.ipl.sim.Params.load", side_effect=lambda path: types.SimpleNamespace(name=Path(path).name, shock_sd=0.1, shock_inn_sd=0.2)), \
                mock.patch.object(wf.os, "replace"), \
                mock.patch.object(pd, "read_parquet", side_effect=lambda path: read.append(Path(path).name) or "fold's"):
            out = wf.forecast_season(2023, verbose=False)
        self.assertEqual(read, ["covariates_wf_2023.parquet"])
        self.assertEqual(calls, [("sim_params_roll_2023.json", "fold's", "2", st, process.N_SIMS) for st in ("pre_news", "post_toss")])
        self.assertEqual(out["team1_won"].tolist(), [0.0, 0.0])
        self.assertEqual(set(out["made_from"]), {file_stamp(self.tmp / "sim_params_roll_2023.json")})

    def test_the_table_tunes_elo_before_the_first_scored_season(self):
        rng = np.random.default_rng(1)
        rows = [(f"{y}{k:02d}", f"{y}-04-{1 + k:02d}", *rng.choice(["A", "B", "C"], 2, replace=False)) for y in range(2012, 2025) for k in range(28)]
        m = season([(*r, min(r[2:]) if rng.random() < 0.7 else max(r[2:]), "win") for r in rows]).assign(reduced=False)
        turned = m.copy()
        late = turned["year"] >= 2023
        turned.loc[late, "winner"] = np.where(turned["winner"] == turned["team1"], turned["team2"], turned["team1"])[late]

        def make(t, years=(2023, 2024), unprojected=()):
            s = t[t["year"].isin(years)]
            d = pd.concat([s.assign(state=st, p_team1=0.5, team1_won=(s["winner"] == s["team1"]).astype(float), venue="v", team1_bat_first=1.0,
                                    overlap1=1.0, overlap2=1.0) for st in wf.STATES])
            d = d[~((d["state"] == "pre_news") & d["match_id"].isin(unprojected))]
            with mock.patch.object(wf, "ipl_matches", return_value=t.copy()), \
                    mock.patch.object(pd, "read_parquet", side_effect=lambda path: d[d["year"] == int(Path(path).stem[-4:])]):
                return wf.table(list(years))
        (a, cfg), (b, cfg2) = make(m), make(turned)
        self.assertEqual(cfg, cfg2)
        self.assertEqual(cfg["tune_seasons"], [2012, 2022])
        self.assertEqual(len(a), 56)
        self.assertEqual(a["p_elo"].iloc[0], b["p_elo"].iloc[0])             # the season's first match: ratings from before it
        self.assertGreater((a["p_elo"] - b["p_elo"]).abs().max(), 0.05)
        # an earlier block stops tuning before its own first season; a match with no projected side is left out and named
        c, cfg3 = make(m, (2015, 2016), unprojected=("201503",))
        self.assertEqual(cfg3["tune_seasons"], [2012, 2014])
        self.assertEqual((len(c), c.attrs["left_out"], "201503" in set(c["match_id"])), (55, ["201503"], False))
        self.assertEqual(json.loads((self.tmp / "meta_2015_2016.json").read_text())["no_projected_lineup"], ["201503"])

    def test_each_block_has_its_own_table(self):
        self.assertEqual(wf.table_paths([2023, 2024])[0].name, "forecasts.csv")
        self.assertEqual([p.name for p in wf.table_paths([2016, 2015])], ["forecasts_2015_2016.csv", "meta_2015_2016.json"])
        with self.assertRaises(ValueError):
            wf.table_paths([2022, 2023])
        for n in ("process_2022.parquet", "process_2023.parquet", "process_2023_shock.parquet"):
            (self.tmp / n).touch()
        self.assertEqual((wf.seasons_done(), wf.seasons_done("_shock")), ([2022, 2023], [2023]))

    def test_the_forecast_commands_simulate_as_declared_and_say_nothing_about_results(self):
        m = season([("2", "2022-04-01", "A", "B", "B", "win"), ("3", "2023-04-01", "A", "B", "A", "win")])
        H = lambda: types.SimpleNamespace(m=m.assign(reduced=False, venue="v"), bat_first={}, t1={}, cov=None)
        ran, kept, last = [], {}, {}

        def forecast(P, H, r, state, n, seed):
            ran.append((r.year, n))
            return {"p_team1": 0.6}

        def to_parquet(frame, path, **k):
            Path(path).touch()
            last["d"] = frame.copy()

        def replace(a, b):
            kept[Path(b).name] = last.pop("d")
        with mock.patch.object(process, "History", side_effect=H), mock.patch.object(process, "forecast", side_effect=forecast), \
                mock.patch("models.ipl.sim.Params.load", side_effect=lambda path: types.SimpleNamespace()), \
                mock.patch("models.ipl.form.load", side_effect=lambda y: types.SimpleNamespace(before=lambda d: (None, None, 0.0))), \
                mock.patch("models.ipl.form.unit_of", return_value=1.0), mock.patch("models.ipl.form.Adjusted", side_effect=lambda P, *a: P), \
                mock.patch.object(pd, "read_parquet", return_value=None), \
                mock.patch.object(pd.DataFrame, "to_parquet", to_parquet), mock.patch.object(wf.os, "replace", replace), \
                contextlib.redirect_stdout(io.StringIO()) as said:
            wf.main(["forecast", "2022", "2023"])
            wf.main(["repaired", "2022"])
            wf.params_path(2022).with_name("sim_params_roll_t20_2022.json").write_text("{}")
            with mock.patch.object(wf, "DESIGN", ""), mock.patch("models.ipl.newmen.words"), mock.patch("models.ipl.newmen.born"), mock.patch("models.ipl.newmen.facts"):
                wf.main(["sized", "forecast", "2022"])
        self.assertEqual(ran, [(2022, wf.SIMS_LONG)] * 2 + [(2023, 4000)] * 2 + [(2022, 4000)] * 4 + [(2022, 4000)] * 2)     # the newer design as often as the repaired
        self.assertEqual(set(kept), {"process_2022.parquet", "process_2023.parquet", "process_2022_plan.parquet", "process_2022_form.parquet", "process_2022_t20.parquet"})
        self.assertIn(f"2022 1 matches forecast, {wf.SIMS_LONG} simulations each", said.getvalue())
        self.assertNotIn("loss", said.getvalue())


class HeldOut(unittest.TestCase):
    @unittest.skipIf(numba is None, "numba not installed")
    def test_the_diagnostics_hold_out_the_season_of_the_design_in_use(self):
        from models.ipl import holdout
        m = season([("1", "2026-03-28", "A", "B", "A", "win"), ("2", "2026-03-29", "A", "B", "B", "win"), ("3", "2025-03-22", "A", "B", "A", "win")])
        with mock.patch.object(wf, "ipl_matches", lambda: m):
            with mock.patch.object(holdout, "best_hyper", lambda: (4.0, {}, {})):
                F = holdout.fold()
            self.assertEqual((F.sized, F.season, F.cut, F.model.name, F.cov), (False, 2026, holdout.CUTOFF, "model_holdout.pkl", None))
            with mock.patch.object(holdout, "best_hyper", lambda: (4.0, {"priors": "t20"}, {})):
                F = holdout.fold()
        self.assertEqual((F.sized, F.season, F.cut), (True, 2026, pd.Timestamp("2026-03-28")))
        self.assertEqual([p.name for p in (F.model, F.cov, F.params)], ["model_wf_t20_2026.pkl", "covariates_wf_t20_2026.parquet", "sim_params_roll_t20_2026.json"])
        self.assertEqual(wf.model_path(2026).name, "model_wf_2026.pkl")                 # and the names are the older design's again


class UsualOvers(unittest.TestCase):
    def work(self, *rows):
        d, ipl, ov = zip(*rows)
        return {"p": (np.array(d, "datetime64[D]"), np.array(ipl), np.array(ov, float))}

    def test_a_man_who_played_and_did_not_bowl_gets_no_overs(self):
        w = self.work(("2023-12-01", False, (4, 0, 0)), ("2024-04-01", True, (0, 0, 0)), ("2024-04-05", True, (0, 0, 0)))
        self.assertEqual(process.usual_overs(w, "p", pd.Timestamp("2024-04-09"), 2024), [0.0, 0.0, 0.0])

    def test_a_newcomer_gets_his_overs_per_match_played(self):
        w = self.work(("2020-01-01", False, (4, 0, 0)), ("2023-10-01", False, (2, 0, 0)), ("2023-10-03", False, (0, 0, 0)), ("2024-04-09", False, (4, 0, 0)))
        self.assertEqual(process.usual_overs(w, "p", pd.Timestamp("2024-04-09"), 2024), [1.0, 0.0, 0.0])     # neither 2020 nor today
        self.assertIsNone(process.usual_overs(w, "p", pd.Timestamp("2019-04-09"), 2019))
        self.assertIsNone(process.usual_overs(w, "nobody", pd.Timestamp("2024-04-09"), 2024))

    def test_recent_ipl_matches_count_more(self):
        w = self.work(("2022-05-01", True, (4, 0, 0)), ("2023-05-01", True, (4, 0, 0)), ("2024-04-01", True, (0, 0, 0)))
        half = 0.5 ** (1 / process.WORK_HALF_LIFE) * process.WORK_PREV                  # one match back, last season; 2022 is out
        self.assertAlmostEqual(process.usual_overs(w, "p", pd.Timestamp("2024-04-09"), 2024)[0], 4 * half / (1 + half))

    def test_men_with_no_record_take_the_overs_left(self):
        four = {f"b{i}": [1.0, 2.0, 1.0] for i in range(4)}
        q = process.newcomers_overs({**four, "bat": [0.0] * 3, "new": None})
        self.assertAlmostEqual(sum(q["new"]), 3.5)
        q = process.newcomers_overs({**four, "b4": [1.0, 2.0, 0.0], "new": None})
        self.assertEqual(q["new"], [0.0] * 3)                                            # the others have all but one over covered
        q = process.newcomers_overs({**four, "new": None, "new2": None})
        self.assertAlmostEqual(sum(q["new"]), 2.0)

    def test_workload_counts_matches_without_an_over(self):
        m = pd.DataFrame(dict(match_id=["1", "2"], date=pd.to_datetime(["2024-01-02", "2024-01-01"]), comp=["IPL", "SMA"],
                              players=[json.dumps({"A": ["p", "q"]}), json.dumps({"A": ["p"]})]))
        f = pd.DataFrame(dict(match_id=["1"] * 7, bowler=["q"] * 7, phase=[0] * 6 + [2], legal=[True] * 6 + [False]))
        w = process.workload(m, f)
        self.assertEqual((w["p"][1].tolist(), w["p"][2].tolist()), ([False, True], [[0.0] * 3, [0.0] * 3]))
        self.assertEqual(w["q"][2].tolist(), [[1.0, 0.0, 0.0]])


class TwelfthMan(unittest.TestCase):
    """A side that used no Impact Player is listed with eleven names, and it is usually the side that won."""

    def history(self, year=2024):
        d = pd.to_datetime([f"{year}-03-25", f"{year}-03-29", f"{year}-04-02"])
        apps = [(k, d[k], year, "A", f"p{i}") for k in range(3) for i in range(14) if i < 12 or i - 12 < k]   # p12 played twice, p13 once
        cov = pd.DataFrame({"overs_per_match": 0.0, "bat_pos_med": 8.0}, index=[f"p{i}" for i in range(20)])
        work = {p: (np.array([a[1] for a in apps if a[4] == p], "datetime64[D]"), np.ones(sum(a[4] == p for a in apps), bool),
                    np.array([[1.0, 2.0, 1.0] if 6 <= int(p[1:]) < 12 else [0.0] * 3 for a in apps if a[4] == p])) for p in {a[4] for a in apps}}
        f = pd.DataFrame([(a[0], a[1], "IPL", a[4], a[3], 6 * int(a[4][1:])) for a in apps], columns=["match_id", "date", "comp", "batter", "bat_team", "legal_before"])
        f = f.assign(innings=1, inn=1, wkts_before=0, non_striker=f.groupby("match_id")["batter"].shift(-1).fillna("p0"))
        return types.SimpleNamespace(
            apps=pd.DataFrame(apps, columns=["match_id", "date", "year", "team", "id"]), cov=cov, work=work, places=process.places(f),
            pos=pd.DataFrame([(a[0], a[4], int(a[4][1:]) + 1) for a in apps], columns=["match_id", "batter", "bat_pos"]),
            overseas=lambda pid: pid in {"p0", "p1", "p2", "p3", "p11"})

    def project(self, fixed, **k):
        return process.project(self.history(), "A", pd.Timestamp("2024-04-06"), 2024, fixed=fixed, **k)

    def test_eleven_names_are_completed_with_the_next_most_used_player(self):
        eleven = [f"p{i}" for i in range(11)]
        self.assertEqual(self.project(eleven)["xii"], eleven)                                # as before unless asked
        # p11 has played every match but would be a fifth overseas player
        self.assertEqual(self.project(eleven, fill=True)["xii"], eleven + ["p12"])
        self.assertEqual(self.project(eleven, fill=True, unavailable={"p12"})["xii"], eleven + ["p13"])
        self.assertEqual(self.project([f"p{i}" for i in range(1, 12)], fill=True)["xii"][-1], "p12")
        s = self.project(eleven, fill=True)
        self.assertEqual((len(s["order"]), len(set(s["order"]))), (11, 11))

    def test_a_side_is_eleven_before_the_impact_player_rule(self):
        self.assertEqual((process.side_size(2022), process.side_size(2023)), (11, 12))
        for year, n in ((2022, 11), (2023, 12)):
            H, day = self.history(year), pd.Timestamp(f"{year}-04-06")
            self.assertEqual(len(process.project(H, "A", day, year)["xii"]), n)
            eleven = [f"p{i}" for i in range(11)]
            self.assertEqual(len(process.project(H, "A", day, year, fixed=eleven, fill=True)["xii"]), n)

    def test_a_lineup_reads_earlier_matches_only(self):
        H, day = self.history(), pd.Timestamp("2024-04-02")                  # the day of the third match
        want = process.project(H, "A", day, 2024)
        cut = lambda w: tuple(x[w[0] < np.datetime64("2024-04-02")] for x in w)
        early = types.SimpleNamespace(**{**vars(H), "apps": H.apps[H.apps["date"] < day], "pos": H.pos[H.pos["match_id"] < 2], "work": {p: cut(w) for p, w in H.work.items()}})
        self.assertEqual(process.project(early, "A", day, 2024), want)
        # the newer design's rules too: a man's place, and which men, are read off the matches before
        words = dict(words={"p13": "Bowler"})
        new = process.project(types.SimpleNamespace(**vars(H), **words), "A", day, 2024)
        # that match is turned upside down: other players, the order reversed, others bowling
        apps = H.apps.copy()
        apps.loc[apps["match_id"] == 2, "id"] = [f"q{i}" for i in range(int((apps["match_id"] == 2).sum()))]
        pos = H.pos.copy()
        pos.loc[pos["match_id"] == 2, "bat_pos"] = 20 - pos["bat_pos"]
        # one man is said to have bowled nearly all of it
        last = {p: np.where((w[0] == np.datetime64("2024-04-02"))[:, None], [30.0, 0.0, 0.0] if p == "p9" else [0.0, 0.0, 0.1], w[2]) for p, w in H.work.items()}
        work = {p: (w[0], w[1], last[p]) for p, w in H.work.items()}
        there = lambda w, old, new: np.where(w[0] == np.datetime64("2024-04-02"), new, old)
        turned = {p: (w[0], w[1], there(w, w[2], 20.0 - w[2]), w[3], there(w, w[4], 1.0 - w[4])) for p, w in H.places.items()}
        later = {**vars(H), "apps": apps, "pos": pos, "work": work, "places": turned}
        self.assertEqual(process.project(types.SimpleNamespace(**later), "A", day, 2024), want)
        self.assertEqual(process.project(types.SimpleNamespace(**later, **words), "A", day, 2024), new)

    def test_the_usual_places_go_down_the_order_of_the_eleven(self):
        """Place, time and spread, in that order; the man who bowls but does not bat has none, and of one who has never batted only the place is a guess."""
        H, day = self.history(), pd.Timestamp("2024-04-06")
        H.words, unknown = {"p13": "Bowler"}, "p4"
        del H.places[unknown]
        s = process.project(H, "A", day, 2024)
        self.assertEqual((len(s["xii"]), len(s["order"]), len(s["coming"])), (12, 11, 11))
        rest = {p: process.usual_spot(H.places, p, "A", day, 2024) for p in s["xii"] if p != unknown}
        out = ({*s["xii"]} - {*s["order"]}).pop()
        self.assertLess(rest[out][0], max(v[0] for v in rest.values()))                       # there are men due after him
        self.assertEqual([tuple(x) for x in s["coming"]], [rest.get(p, (newmen.place(None), None, None)) for p in s["order"]])
        del H.places["p7"]                                                                    # two of whom nothing is known: by their ids, not as the match lists them
        eleven = [f"p{i}" for i in range(11)]
        one, other = (process.project(H, "A", day, 2024, fixed=x)["order"] for x in (eleven, eleven[::-1]))
        self.assertEqual((one, one.index("p7")), (other, one.index("p4") + 1))

    def test_the_newer_design_names_the_last_side(self):
        # p0 and p1 played every match but the last; four new men played that one with the other ten
        H = self.history(2022)
        H.apps.loc[H.apps["match_id"] == 2, "id"] = [f"p{i}" for i in range(2, 12)] + ["n1", "n2", "n3", "n4"]
        H.overseas = lambda pid: False
        side = lambda **k: set(process.project(types.SimpleNamespace(**vars(H), **k), "A", pd.Timestamp("2022-04-06"), 2022)["xii"])
        self.assertTrue({"p0", "p1"} & side())                                               # the older rule: how often lately
        self.assertFalse({"p0", "p1"} & side(words={}))
        # and before a season's first match the men it picked most in the last one, whether the year has turned or not
        H = types.SimpleNamespace(**vars(H), words={})
        for day, year, more in (("2023-04-01", 2023, {}), ("2022-06-01", 2022, dict(over=True))):
            self.assertTrue({"p0", "p1"} & set(process.project(H, "A", pd.Timestamp(day), year, **more)["xii"]))

    def test_a_place_is_where_he_has_batted_lately_and_for_this_side(self):
        f = pd.DataFrame([(k, pd.Timestamp(d), c, t, "x" if i == p else f"o{i}", "x" if i == p - 1 else f"o{i + 1}", 10 * i - 10) for k, (d, c, p, t) in enumerate([
            ("2010-01-01", "T20I", 1, "Elsewhere"), ("2023-04-01", "IPL", 8, "B"), ("2023-04-05", "IPL", 6, "A"), ("2024-03-25", "IPL", 5, "A"), ("2024-04-02", "IPL", 3, "A")])
            for i in range(1, 9)], columns=["match_id", "date", "comp", "bat_team", "batter", "non_striker", "legal_before"]).assign(innings=1, inn=1, wkts_before=0)
        at = lambda day, year=2024, team="A", w=process.places(f): (process.usual_spot(w, "x", team, pd.Timestamp(day), year) or [None])[0]
        self.assertIsNone(at("2009-06-01"))
        self.assertEqual(at("2015-06-01", 2015), 1.0)                                          # nothing in four years: his career
        lately, before = at("2024-04-06"), at("2024-04-02")
        self.assertTrue(3.0 < lately < 5.0 < before < 7.0)                                     # the match of the day itself is not read
        self.assertLess(at("2024-03-20", team="A"), at("2024-03-20", team="B"))
        self.assertIsNone(process.usual_spot({}, "x", "A", pd.Timestamp("2024-04-06"), 2024))

    def test_each_state_is_given_only_what_was_known(self):
        day = pd.Timestamp("2024-04-06")
        r = types.SimpleNamespace(match_id="9", date=day, year=2024, venue="v", team1="A", team2="B", players=json.dumps({"A": ["a1", "a2", "sub"], "B": ["b1", "b2"]}))
        # the man who came on as A's Impact Player is not known at the toss
        out = lambda team, date, by: {"hurt"} if (date, by) == (day, day + process.NEWS_BY) else set()
        H = types.SimpleNamespace(bat_first={"9": "B"}, unavailable=out, subs={("9", "A"): {"sub"}, ("8", "B"): {"b1"}})
        asked, toss = [], []

        def project(H, team, date, year, fixed, unavailable, fill):
            asked.append((team, fixed, unavailable))
            self.assertTrue(fill)
            return dict(order=[], coming=[team], plan=[], attack=[team], xii=["a1", "b1"], n_prior=3)

        def sim(P, A, B, venue, n, seed, bat_first, home):
            toss.append(bat_first)
            self.assertIsNone(home)                                          # this fit has no home term
            self.assertEqual((A["attack"], B["attack"]), (["A"], ["B"]))     # the usual overs a captain goes by
            self.assertEqual((A["coming"], B["coming"]), (["A"], ["B"]))     # the places and times by which the next man is chosen
            return {"winA": np.array([1.0, 0.0]), "first": ["A"], "A": {"score": np.array([1, 2])}}
        with mock.patch.object(process, "project", side_effect=project), mock.patch.object(process, "sim_match", side_effect=sim):
            for state in wf.STATES:
                f = process.forecast(types.SimpleNamespace(raw={}), H, r, state)
        self.assertEqual(asked, [("A", None, {"hurt"}), ("B", None, {"hurt"}), ("A", ["a1", "a2"], {"hurt"}), ("B", ["b1", "b2"], {"hurt"})])
        self.assertEqual(toss, [None, "B"])
        self.assertEqual((f["p_team1"], f["overlap1"]), (0.5, 0.5))

    def test_a_fit_with_a_home_term_is_told_who_is_at_home(self):
        r = types.SimpleNamespace(date=pd.Timestamp("2024-04-06"), year=2024, venue="v", team1="A", team2="B", players=json.dumps({"A": ["a1"], "B": ["b1"]}))
        H = types.SimpleNamespace(bat_first={}, unavailable=lambda *a: set(), subs={}, home={"1": "A", "2": "B", "3": None})
        sides, home = dict(order=[], coming=None, plan=[], attack=[], xii=["a1"], n_prior=3), []
        sim = lambda *a, **k: home.append(k["home"]) or {"winA": np.array([1.0]), "first": ["A"], "A": {"score": np.array([1])}}
        with mock.patch.object(process, "project", return_value=sides), mock.patch.object(process, "sim_match", side_effect=sim):
            for r.match_id in ("1", "2", "3"):
                process.forecast(types.SimpleNamespace(raw={"ha": {}}), H, r, "pre_news")
        self.assertEqual(home, ["A", "B", None])

    def test_a_full_list_and_a_side_with_no_history_are_left_alone(self):
        twelve = [f"p{i}" for i in range(8)] + ["p12", "p13", "p14", "p15"]
        self.assertEqual(self.project(twelve, fill=True)["xii"], twelve)
        H = self.history()
        new = process.project(H, "New side", pd.Timestamp("2024-04-06"), 2024, fixed=[f"p{i}" for i in range(11)], fill=True)
        self.assertEqual((len(new["xii"]), new["n_prior"]), (11, 0))
        self.assertIsNone(process.project(H, "New side", pd.Timestamp("2024-04-06"), 2024))


class NewMen(unittest.TestCase):
    """Men with no T20 ball on record before the match."""

    def test_overs_follow_the_word_for_the_man(self):
        three = {f"b{i}": [1.0, 2.0, 1.0] for i in range(3)}
        q = newmen.overs({**three, "opener": None, "quick": None}, {"opener": "Opening Batter", "quick": "Bowler"})
        self.assertAlmostEqual(sum(q["quick"]), newmen.MOST)                              # eight overs left, and no man is counted on for more
        self.assertAlmostEqual(sum(q["opener"]), .1)
        self.assertEqual({p: q[p] for p in three}, three)
        five = {**three, "b3": [1.0, 2.0, 1.0], "b4": [1.0, 2.0, 1.0]}
        self.assertAlmostEqual(sum(newmen.overs({**five, "quick": None}, {"quick": "Bowler"})["quick"]), 3.0)     # picked to bowl, whoever else can
        self.assertAlmostEqual(sum(newmen.overs({**five, "who": None}, {})["who"]), newmen.NO_WORD[1])
        self.assertEqual(sum(newmen.overs({**three, "keeper": None}, {"keeper": "Wicketkeeper Batter"})["keeper"]), 0.0)

    def test_a_new_opener_goes_in_up_the_order_and_a_new_bowler_low(self):
        H = TwelfthMan().history()
        eleven = [f"p{i}" for i in range(9)] + ["opener", "quick"]
        side = lambda **k: process.project(types.SimpleNamespace(**vars(H), **k), "A", pd.Timestamp("2024-04-06"), 2022 + 2, fixed=eleven)
        new = side(words={"opener": "Opening Batter", "quick": "Bowler"})
        self.assertEqual(new["order"].index("opener"), 3)
        self.assertEqual(new["order"].index("quick"), 10)
        self.assertIn("quick", [b["id"] for b in new["plan"]])
        self.assertNotIn("opener", [b["id"] for b in new["plan"]])
        self.assertEqual(set(side()["order"][-2:]), {"opener", "quick"})                  # the published forecasts send both in last

    def test_ratings_come_from_the_place_and_the_style(self):
        pri = {r: {"b": [k], "hand": "R"} for k, r in enumerate(newmen.BAT_SLOT_ROLE)}
        bowl = {f"{g}_{l}": {"b": [g, l], "sub": f"{g}_U", "spin": int(g == "spin")} for g in ("pace", "spin") for l in ("part", "reg", "front")}
        P = types.SimpleNamespace(raw=dict(batters={"known": {}}, bowlers={"known": {}}, batter_priors=pri, bowler_priors=bowl, sub={"SLA": 0, "pace_U": 0}))
        order = ["known", "left"] + [f"x{i}" for i in range(8)] + ["quick"]
        out = newmen.records(P, order, [{"id": i} for i in ("known", "left", "quick", "sub")], {"left": "L"}, {"left": "SLA", "quick": "??"}, {"left": True})
        self.assertNotIn("known", out)
        self.assertEqual((out["left"]["bat"]["b"], out["left"]["bat"]["hand"]), (pri["open"]["b"], "L"))
        self.assertEqual((out["left"]["bowl"]["sub"], out["left"]["bowl"]["b"]), ("SLA", ["spin", "part"]))
        self.assertEqual((out["quick"]["bat"]["b"], out["quick"]["bat"]["hand"]), (pri["eleven"]["b"], "R"))
        self.assertEqual((out["quick"]["bowl"]["sub"], out["quick"]["bowl"]["b"]), ("pace_U", ["pace", "front"]))
        self.assertEqual(set(out["sub"]), {"bowl"})                                       # the twelfth man bowls and does not bat
        self.assertEqual(bowl["spin_part"]["sub"], "spin_U")                              # the priors themselves stay as they are

    def test_a_newcomer_is_rated_at_his_age(self):
        born = {"boy": pd.Timestamp("2005-06-01"), "old": pd.Timestamp("1985-01-01")}
        age = newmen.ages(born, ["boy", "who", "old", "boy"], "2024-04-06")
        self.assertEqual({p: AGE_LABELS[k] for p, k in age.items()}, {"boy": "<20", "old": "38+"})
        steps = [[float(k)] for k in range(len(AGE_LABELS))]
        P = types.SimpleNamespace(raw=dict(batters={}, bowlers={}, sub={}, batter_priors={r: {"b": [100.0]} for r in newmen.BAT_SLOT_ROLE},
                                           bowler_priors={f"{g}_{l}": {"b": [0.0]} for g in ("pace", "spin") for l in ("part", "reg", "front")},
                                           new_age={"bat": steps, "bowl_pace": steps, "bowl_spin": [[-x[0]] for x in steps]}))
        out = newmen.records(P, ["boy", "who", "old"], [{"id": "old"}], {}, {}, {"old": True}, age)
        self.assertEqual([out[p]["bat"]["b"] for p in ("boy", "who", "old")], [[100.0], [100.0], [110.0]])
        self.assertEqual(out["old"]["bowl"]["b"], [-10.0])
        self.assertEqual(P.raw["batter_priors"]["open"]["b"], [100.0])                    # the priors stay as they are
        del P.raw["new_age"]                                                              # parameters written before 28 December 2026
        self.assertEqual(newmen.records(P, ["old"], [], {}, {}, {}, age)["old"]["bat"]["b"], [100.0])

    def test_a_style_read_off_his_figures_is_not_used(self):
        st = pd.DataFrame(dict(bat_hand=["L", None], bowl_subtype=["SLA", "OB"], bowl_group=["spin", "spin"], style_inferred=[False, True]), index=["a", "b"])
        hand, subtype, spin = newmen.facts(st)
        self.assertEqual((hand, subtype, spin), ({"a": "L"}, {"a": "SLA"}, {"a": True}))

    def test_the_simulator_uses_them_only_for_men_it_does_not_know(self):
        from models.ipl.sim import Params
        P = Params.__new__(Params)
        P.raw = dict(batters={"a": "his own"}, bowlers={}, batter_priors={"middle": "middle"}, bowler_priors={"pace_reg": "regular"})
        P.new = {"a": {"bat": "no"}, "b": {"bat": "opener", "bowl": "spinner"}, "c": {"bowl": "spinner"}}
        self.assertEqual([P.batter(p) for p in "abcd"], ["his own", "opener", "middle", "middle"])
        self.assertEqual([P.bowler(p) for p in "abcd"], ["regular", "spinner", "spinner", "regular"])


class Scoring(unittest.TestCase):
    def test_paired_difference_and_interval(self):
        rng = np.random.default_rng(0)
        a = rng.normal(0.70, 0.2, 400)
        r = ws.paired(a, a - 0.05, n_boot=500)
        self.assertAlmostEqual(r["diff"], 0.05)
        self.assertAlmostEqual(r["lo"], 0.05)
        self.assertTrue(r["excludes_zero"])
        r = ws.paired(a, rng.normal(0.70, 0.2, 400), n_boot=500)
        self.assertLess(r["lo"], r["diff"])
        self.assertLess(r["diff"], r["hi"])
        self.assertEqual(ws.paired([], [])["n"], 0)

    def test_calibration_slope(self):
        rng = np.random.default_rng(2)
        z = rng.normal(0, 0.8, 6000)
        y = (rng.random(6000) < 1 / (1 + np.exp(-z))).astype(float)
        c = ws.calibration(1 / (1 + np.exp(-z)), y, n_boot=300)
        self.assertTrue(c["includes_one"])
        over = ws.calibration(1 / (1 + np.exp(-2 * z)), y, n_boot=300)     # twice as sure as it should be
        self.assertAlmostEqual(over["slope"], c["slope"] / 2, places=6)
        self.assertFalse(over["includes_one"])
        flip = ws.calibration(1 - 1 / (1 + np.exp(-z)), 1 - y, n_boot=300)   # naming the other side first
        self.assertAlmostEqual(flip["slope"], c["slope"], places=9)

    def test_reliability_reads_the_favourite(self):
        r = ws.reliability([0.8, 0.2, 0.52, 0.5], [1, 1, 0, 1])
        d = {x["band"]: x for x in r}
        self.assertEqual(d["0.70-1.00"]["n"], 2)
        self.assertAlmostEqual(d["0.70-1.00"]["won"], 0.5)       # 0.8 won, the 0.2 side's opponent lost
        self.assertEqual(d["0.50-0.55"]["n"], 2)
        self.assertEqual(d["all"]["n"], 4)

    def frames(self):
        fc = pd.DataFrame([
            dict(match_id=1, date="2024-04-01", year=2024, team1="Punjab Kings", team2="Mumbai Indians", team1_won=1.0,
                 p_pre_news=0.55, p_post_toss=0.60, p_elo=0.50, xii_overlap1=0.9, xii_overlap2=0.8),
            dict(match_id=2, date="2024-04-03", year=2024, team1="Delhi Capitals", team2="Mumbai Indians", team1_won=0.0,
                 p_pre_news=0.45, p_post_toss=0.40, p_elo=0.52, xii_overlap1=0.9, xii_overlap2=0.8),
            dict(match_id=3, date="2026-04-05", year=2026, team1="Delhi Capitals", team2="Punjab Kings", team1_won=1.0,
                 p_pre_news=0.50, p_post_toss=0.50, p_elo=0.48, xii_overlap1=0.9, xii_overlap2=0.8)])
        cs = pd.DataFrame([
            dict(match_id="1", date="2024-04-01", team1="Punjab Kings", team2="Mumbai Indians", winner="Punjab Kings"),
            dict(match_id="2", date="2024-04-03", team1="Delhi Capitals", team2="Mumbai Indians", winner="Mumbai Indians"),
            dict(match_id="3", date="2026-04-05", team1="Delhi Capitals", team2="Punjab Kings", winner="Delhi Capitals")])
        odds = pd.DataFrame([
            dict(date="2024-04-01", team1="Mumbai Indians", team2="Punjab", odds1=2.5, odds2=1.6),    # other side first
            dict(date="2024-04-03", team1="Delhi", team2="Mumbai Indians", odds1=1.2, odds2=1.3),     # margin 60%
            dict(date="2026-04-05", team1="Delhi Capitals", team2="Punjab Kings", odds1=1.8, odds2=2.1)])
        prices = pd.DataFrame([
            dict(source="betfair", team="Delhi Capitals", opponent="Punjab Kings", start="2026-04-05 14:00:00+00:00",
                 state="post_toss", price=0.56),
            dict(source="betfair", team="Punjab Kings", opponent="Delhi Capitals", start="2026-04-05 14:00:00+00:00",
                 state="post_toss", price=0.44),
            dict(source="kalshi", team="Punjab Kings", opponent="Delhi Capitals", start="2026-04-04 20:00:00+00:00",
                 state="pre_news", price=0.47)])   # 01:30 on the 5th in India: the same match
        return fc, cs, odds, prices

    def test_closing_price_is_turned_to_the_forecasts_team1(self):
        fc, cs, odds, _ = self.frames()
        d = ws.with_closing(fc, odds, cs)
        i1, i2 = 1 / 2.5, 1 / 1.6
        self.assertAlmostEqual(d.loc[0, "p_close"], i2 / (i1 + i2))
        self.assertTrue(np.isnan(d.loc[1, "p_close"]))
        self.assertAlmostEqual(d.loc[2, "p_close"], (1 / 1.8) / (1 / 1.8 + 1 / 2.1))
        self.assertEqual(len(d), 3)

    def test_captured_prices_join_on_sides_and_indian_date(self):
        fc, _, _, prices = self.frames()
        d = ws.with_captured(fc, prices)
        self.assertEqual(len(d), 3)
        self.assertAlmostEqual(d.loc[2, "betfair_post_toss"], 0.56)
        self.assertTrue(np.isnan(d.loc[2, "kalshi_pre_news"]))   # only the other side has a kalshi row
        self.assertTrue(d.loc[:1, "betfair_post_toss"].isna().all())

    def test_run_scores_each_test_on_its_own_matches(self):
        fc, cs, odds, prices = self.frames()
        out, d = ws.run(fc, odds, cs, prices)
        self.assertEqual(out["matches"], 3)
        self.assertEqual(out["with_closing"], 2)
        t1 = out["T1_post_toss_minus_closing"]
        self.assertEqual(t1["all"]["n"], 2)
        want = np.mean([-np.log(0.60) + np.log(d.loc[0, "p_close"]), -np.log(0.50) + np.log(d.loc[2, "p_close"])])
        self.assertAlmostEqual(t1["all"]["diff"], want)
        self.assertEqual(out["T3_pre_news_minus_elo"]["all"]["n"], 3)
        self.assertEqual(out["T3_pre_news_minus_elo"]["2024"]["n"], 2)
        k = out["T5_captured"]["2026|betfair|post_toss"]
        self.assertAlmostEqual(k["model_minus_source"]["diff"], -np.log(0.50) + np.log(0.56))
        self.assertAlmostEqual(k["mean_abs_gap"], 0.06)

    def test_shrink(self):
        np.testing.assert_allclose(ws.shrink([0.2, 0.5, 0.9], 1), [0.2, 0.5, 0.9])
        np.testing.assert_allclose(ws.shrink([0.2, 0.5, 0.9], 0), 0.5)
        np.testing.assert_allclose(ws.shrink([0.2, 0.8], 0.5), [1 / 3, 2 / 3])
        self.assertAlmostEqual(ws.paired([0.1, 0.2], [0.0, 0.0], n_boot=50, also=97.5)["hi_975"], 0.2)

    def closed(self):
        """Two seasons of forecasts twice as sure as they should be, one of them seen, with deliveries whose misses bear out half
        of what the corrections said."""
        rng = np.random.default_rng(3)
        n = 1200
        z = rng.normal(0, 0.8, n)
        y = (rng.random(n) < 1 / (1 + np.exp(-z))).astype(float)
        sure = 1 / (1 + np.exp(-2 * z))
        d = pd.DataFrame(dict(match_id=np.arange(n).astype(str), year=np.repeat([2022, 2023], n // 2), team1="Delhi Capitals", team2="Punjab Kings",
                              team1_won=y, p_elo=0.5, t1_actual=170.0, t1_plan=160.0, t1_form=168.0))
        for a in ("first_", "plan_", "p_"):
            d[a + "pre_news"], d[a + "post_toss"] = (0.5, 0.5) if a == "plan_" else (sure, sure)
        d["date"] = (pd.Timestamp("2015-01-01") + pd.to_timedelta(np.arange(n) * 4, unit="D")).strftime("%Y-%m-%d")
        cs = d[["match_id", "date", "team1", "team2"]].assign(winner=np.where(y == 1, "Delhi Capitals", "Punjab Kings"))
        odds = pd.DataFrame(dict(date=d["date"], team1="Delhi", team2="Punjab", odds1=1.9, odds2=1.9))[::2]
        k = 40000
        b = pd.DataFrame(dict(match_id=rng.integers(0, 80, k).astype(str), year=np.repeat([2022, 2023], k // 2), innings=rng.integers(1, 3, k),
                              phase=rng.integers(0, 3, k), groups_bat=rng.normal(0, 0.3, k), groups_bowl=0.0, own=rng.normal(0, 0.3, k), x=1.4, level=0.0))
        b["runs_total"] = 1.4 + 0.5 * (b["groups_bat"] + b["own"]) + 0.4 * b["innings"] + rng.normal(0, 0.5, k)
        return d, b, odds, cs

    def test_the_repaired_process_is_scored_as_declared(self):
        d, b, odds, cs = self.closed()
        with mock.patch.object(ws, "boot_counts", side_effect=lambda n, *a, f=ws.boot_counts: f(n, 200)):
            out, x = ws.repaired(d, b, odds, cs)
        # the seen season and the closed ones are kept apart, and only priced matches meet the price
        self.assertEqual(out["matches"]["new"], dict(matches=600, with_closing=300))
        self.assertEqual((out["N3_corrected_minus_closing"]["post_toss"]["new"]["n"], out["N2_corrected_minus_plans"]["pre_news"]["new"]["n"]), (300, 600))
        kept = out["N1_share_kept"]["new"]
        for name in ("all three", "groups, batters", "batters' own form"):
            self.assertAlmostEqual(kept[name]["slope"], 0.5, delta=0.05)
            self.assertLess(kept[name]["lo"], kept[name]["slope"])
        self.assertIsNone(kept["groups, bowlers"])                           # no correction, nothing to bear out
        self.assertLess(out["N4_slope"]["p_post_toss"]["new"]["hi"], 1)
        np.testing.assert_allclose(x["half_post_toss"], ws.shrink(d["p_post_toss"], 0.5))
        np.testing.assert_allclose(x["shrunk_first_pre_news"], ws.shrink(d["first_pre_news"], ws.OLD_SHRINK))
        self.assertLess(out["N5_half_minus_corrected"]["post_toss"]["new"]["hi_975"], 0)
        self.assertAlmostEqual(out["N2_corrected_minus_plans"]["pre_news"]["new"]["diff"], out["N6"]["p_pre_news_minus_coin"]["new"]["diff"])
        self.assertEqual(out["N6"]["p_pre_news_minus_first"]["all"]["diff"], 0.0)
        self.assertAlmostEqual(out["log_loss_priced"]["new"]["p_close"], np.log(2))
        self.assertAlmostEqual(out["first_innings"]["new"]["plans only"]["miss"], 10.0)
        self.assertAlmostEqual(out["first_innings"]["new"]["corrected"]["rms"], 2.0)


if __name__ == "__main__":
    unittest.main()
