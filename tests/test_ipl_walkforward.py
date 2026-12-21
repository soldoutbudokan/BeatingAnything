"""IPL walk-forward: the Elo benchmark, the fold cut-off and what each step reads, and the scoring against prices."""
import contextlib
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

from models.ipl import process
from models.ipl import walkforward as wf
from models.ipl.market import walkforward_score as ws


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
                  mock.patch.object(wf, "FORECASTS", self.tmp / "forecasts.csv"), mock.patch.object(pd.DataFrame, "to_parquet")):
            q.start()
            self.addCleanup(q.stop)
        rows = [("2021-04-10", 1, "a", "w"), ("2022-04-10", 2, "b", "x"), ("2023-03-30", 0, "c", "y"),    # another league, the day before
                ("2023-03-31", 6, "d", "z"), ("2024-04-10", 6, "d", "z")]
        self.f = pd.DataFrame(rows, columns=["date", "runs_total", "batter", "bowler"]).assign(venue="v", reduced=False)
        self.f["date"] = pd.to_datetime(self.f["date"])
        self.f["comp"] = np.where(self.f["runs_total"] == 0, "BBL", "IPL")

    def before(self, frame):
        self.assertEqual(len(frame), 3)
        self.assertLess(frame["date"].max(), self.CUT)

    def test_the_fit_reads_only_deliveries_before_the_first_match(self):
        got = {}
        fitted = types.SimpleNamespace(W=np.zeros((2, 2)), n=3, opts={}, nit=4, hessian_diag=lambda: np.ones((2, 2)),
                                       res=types.SimpleNamespace(nit=3, fun=1.0, message="done"))

        def fit_model(train, cov, lam, H, ref, **k):
            got.update(train=train, ref=ref)
            return fitted, types.SimpleNamespace(blocks={}, p=2), None

        def covariates(train, styles, cov_all):
            got.update(cov=train)
            return pd.DataFrame(index=["a"])
        m = season([("1", "2023-03-31", "A", "B", "A", "win"), ("2", "2023-04-01", "A", "B", "A", "win")])
        with mock.patch.object(wf, "ipl_matches", return_value=m), mock.patch.object(wf, "fold_covariates", side_effect=covariates), \
                stubs(models__ipl__fit=dict(fit_model=fit_model, indices=lambda f: {}, load=None),
                      models__ipl__final_fit=dict(best_hyper=lambda: (10.0, {}, None))):
            wf.fit_fold(2023, self.f, None, pd.DataFrame(), verbose=False)
        self.before(got["train"])
        self.before(got["cov"])
        self.assertEqual(got["ref"], pd.Timestamp("2023-03-30"))
        saved = pickle.loads((self.tmp / "model_wf_2023.pkl").read_bytes())
        self.assertEqual((saved["cutoff"], saved["ref_date"]), ("2023-03-31", "2023-03-30"))

    def test_the_simulator_parameters_read_only_those_deliveries(self):
        M = types.SimpleNamespace(m={"cutoff": "2023-03-31", "iters": 3}, blk=lambda k: np.array([[1.0, 0], [2, 0], [9, 9]]),
                                  blocks={"cs": (None, ["IPL|2021", "IPL|2022", "IPL|2023"])},
                                  bat_pos={"a": 0, "b": 1, "c": 2, "d": 3}, bowl_pos={"w": 0, "x": 1, "y": 2, "z": 3})
        got = {}

        def shock(M, train, *a, since, direction):
            got.update(shock=train, since=since, direction=direction)
            return dict(sd=0.3, innings_sd=0.4, dir=direction, n_matches=2, runs_per_ball_per_unit=0.1)
        ratings = dict(Model=lambda path: M, estimate_match_shock=shock, extras_dists=lambda train, since: got.update(extras=train) or ({}, {}),
                       folded_players=lambda *a, **k: got.update(ref=k["ref_date"]) or (0, 0, 0, 0),
                       last_played=lambda train: got.update(last=train), load_people=lambda: None,
                       write_sim_params=lambda M, *a, **k: got.update(pool=a[5], venues=a[6], bat=M.bat_pos, **k))
        with stubs(models__ipl__ratings=ratings), mock.patch.object(pd, "read_parquet", return_value=pd.DataFrame()):
            wf.write_params(2023, self.f, pd.DataFrame())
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

        def forecast(P, H, r, state, n, seed, fill):
            calls.append((P, H.cov, r.match_id, state, fill))
            return {"p_team1": 0.5}
        with mock.patch.object(process, "History", return_value=H), mock.patch.object(process, "forecast", side_effect=forecast), \
                mock.patch("models.ipl.sim.Params.load", side_effect=lambda path: Path(path).name), \
                mock.patch.object(pd, "read_parquet", side_effect=lambda path: read.append(Path(path).name) or "fold's"):
            out = wf.forecast_season(2023, verbose=False)
        self.assertEqual(read, ["covariates_wf_2023.parquet"])
        self.assertEqual(calls, [("sim_params_roll_2023.json", "fold's", "2", st, True) for st in ("pre_news", "post_toss")])
        self.assertEqual(out["team1_won"].tolist(), [0.0, 0.0])

    def test_the_table_tunes_elo_before_the_first_scored_season(self):
        rng = np.random.default_rng(1)
        rows = [(f"{y}{k:02d}", f"{y}-04-{1 + k:02d}", *rng.choice(["A", "B", "C"], 2, replace=False)) for y in range(2012, 2025) for k in range(28)]
        m = season([(*r, min(r[2:]) if rng.random() < 0.7 else max(r[2:]), "win") for r in rows])
        turned = m.copy()
        late = turned["year"] >= 2023
        turned.loc[late, "winner"] = np.where(turned["winner"] == turned["team1"], turned["team2"], turned["team1"])[late]

        def make(t):
            s = t[t["year"] >= 2023]
            d = pd.concat([s.assign(state=st, p_team1=0.5, team1_won=(s["winner"] == s["team1"]).astype(float), venue="v", team1_bat_first=1.0,
                                    overlap1=1.0, overlap2=1.0) for st in wf.STATES])
            with mock.patch.object(wf, "ipl_matches", return_value=t.copy()), \
                    mock.patch.object(pd, "read_parquet", side_effect=lambda path: d[d["year"] == int(Path(path).stem[-4:])]):
                return wf.table([2023, 2024])
        (a, cfg), (b, cfg2) = make(m), make(turned)
        self.assertEqual(cfg, cfg2)
        self.assertEqual(cfg["tune_seasons"], [2012, 2022])
        self.assertEqual(len(a), 56)
        self.assertEqual(a["p_elo"].iloc[0], b["p_elo"].iloc[0])             # the season's first match: ratings from before it
        self.assertGreater((a["p_elo"] - b["p_elo"]).abs().max(), 0.05)


    def test_each_block_has_its_own_table(self):
        self.assertEqual(wf.table_paths([2023, 2024])[0].name, "forecasts.csv")
        self.assertEqual([p.name for p in wf.table_paths([2016, 2015])], ["forecasts_2015_2016.csv", "meta_2015_2016.json"])
        with self.assertRaises(ValueError):
            wf.table_paths([2022, 2023])
        for n in ("process_2022.parquet", "process_2023.parquet", "process_2023_shock.parquet"):
            (self.tmp / n).touch()
        self.assertEqual((wf.seasons_done(), wf.seasons_done("_shock")), ([2022, 2023], [2023]))

    def test_the_spread_is_measured_on_the_season_with_the_folds_own_inputs(self):
        M = types.SimpleNamespace(m={"cutoff": "2023-03-31"})
        got = {}

        def spread(M, own, cov, *a, since, direction):
            got.update(own=own, cov=cov, since=since, direction=direction)
            return dict(n_matches=1, residual_cov=0.01, innings_excess_var=[0.02, 0.04], runs_per_ball_per_unit=0.2)
        ratings = dict(Model=lambda path: M, estimate_match_shock=spread, last_played=lambda train: None,
                       extras_dists=lambda train, since: got.update(extras=train) or ({}, {}),
                       folded_players=lambda *a, **k: got.update(ref=k["ref_date"]) or (0, 0, 0, 0))
        (self.tmp / "sim_params_roll_2023.json").write_text(json.dumps(dict(match_shock=dict(dir=[1.0, 0.0]))))
        read = []
        with stubs(models__ipl__ratings=ratings, models__ipl__tune=dict(map_env=lambda train, own: got.update(train=train) or own)), \
                mock.patch.object(pd, "read_parquet", side_effect=lambda path: read.append(Path(path).name) or "fold's"):
            r = wf.held_out_spread(2023, self.f, pd.DataFrame())
        self.assertEqual(got["own"]["date"].tolist(), [self.CUT])           # IPL 2023 alone, not IPL 2024
        self.before(got["extras"])
        self.before(got["train"])
        self.assertEqual((read, got["cov"], got["ref"], got["direction"]), (["covariates_wf_2023.parquet"], "fold's", self.CUT, [1.0, 0.0]))
        self.assertEqual((r["cov"], r["matches"]), (0.01, 1))
        self.assertAlmostEqual(r["excess"], 0.03)

    def test_a_folds_shock_comes_from_the_other_seasons(self):
        rows = [dict(year=2020, matches=50, cov=0.01, excess=0.04, runs_per_unit=0.2), dict(year=2021, matches=150, cov=0.03, excess=0.0, runs_per_unit=0.3),
                dict(year=2022, matches=70, cov=9.0, excess=9.0, runs_per_unit=0.1)]
        a = wf.held_out_shock(2022, rows)
        self.assertAlmostEqual(a["sd"], np.sqrt(0.025) / 0.1)                # by matches, in the fold's own units
        self.assertAlmostEqual(a["innings_sd"], np.sqrt(0.01) / 0.1)
        self.assertEqual(a["seasons"], [2020, 2021])
        self.assertEqual(wf.held_out_shock(2021, [dict(r, cov=-1.0) for r in rows])["sd"], 0.0)

    def test_the_shock_build_plays_the_given_sizes_and_keeps_its_own_file(self):
        m = season([("2", "2022-04-01", "A", "B", "B", "win")])
        H = types.SimpleNamespace(m=m.assign(reduced=False, venue="v"), bat_first={"2": "B"}, t1={"2": 170.0}, cov=None)
        P = lambda path: types.SimpleNamespace(shock_sd=0.1, shock_inn_sd=0.2)
        sizes, saved = [], []

        def forecast(P, *a, **k):
            sizes.append((P.shock_sd, P.shock_inn_sd))
            return {"p_team1": 0.5}
        with mock.patch.object(process, "History", return_value=H), mock.patch.object(process, "forecast", side_effect=forecast), \
                mock.patch("models.ipl.sim.Params.load", side_effect=P), mock.patch.object(pd, "read_parquet"), \
                mock.patch.object(pd.DataFrame, "to_parquet", side_effect=lambda path, **k: saved.append(Path(path).name)):
            wf.forecast_season(2022, verbose=False)
            wf.forecast_season(2022, verbose=False, shock=dict(sd=0.3, innings_sd=0.4))
        self.assertEqual(sizes, [(0.1, 0.2)] * 2 + [(0.3, 0.4)] * 2)
        self.assertEqual(saved, ["process_2022.parquet", "process_2022_shock.parquet"])


class TwelfthMan(unittest.TestCase):
    """A side that used no Impact Player is listed with eleven names, and it is usually the side that won."""

    def history(self, year=2024):
        d = pd.to_datetime([f"{year}-03-25", f"{year}-03-29", f"{year}-04-02"])
        apps = [(k, d[k], year, "A", f"p{i}") for k in range(3) for i in range(14) if i < 12 or i - 12 < k]   # p12 played twice, p13 once
        cov = pd.DataFrame({"overs_per_match": 0.0, "bat_pos_med": 8.0}, index=[f"p{i}" for i in range(20)])
        return types.SimpleNamespace(
            apps=pd.DataFrame(apps, columns=["match_id", "date", "year", "team", "id"]), cov=cov,
            pos=pd.DataFrame([(a[0], a[4], int(a[4][1:]) + 1) for a in apps], columns=["match_id", "batter", "bat_pos"]),
            overs=pd.DataFrame([(a[0], a[4], 1.0, 2.0, 1.0) for a in apps if 6 <= int(a[4][1:]) < 12], columns=["match_id", "bowler", 0, 1, 2]),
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

    def test_a_full_list_and_a_side_with_no_history_are_left_alone(self):
        twelve = [f"p{i}" for i in range(8)] + ["p12", "p13", "p14", "p15"]
        self.assertEqual(self.project(twelve, fill=True)["xii"], twelve)
        H = self.history()
        new = process.project(H, "New side", pd.Timestamp("2024-04-06"), 2024, fixed=[f"p{i}" for i in range(11)], fill=True)
        self.assertEqual((len(new["xii"]), new["n_prior"]), (11, 0))
        self.assertIsNone(process.project(H, "New side", pd.Timestamp("2024-04-06"), 2024))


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

    def blocks(self):
        """Two seasons of forecasts twice as sure as they should be, the second quoted by a price."""
        rng = np.random.default_rng(3)
        n = 1200
        z = rng.normal(0, 0.8, n)
        y = (rng.random(n) < 1 / (1 + np.exp(-z))).astype(float)
        d = pd.DataFrame(dict(match_id=np.arange(n), year=np.repeat([2022, 2023], n // 2), team1="Delhi Capitals", team2="Punjab Kings", team1_won=y,
                              p_pre_news=1 / (1 + np.exp(-2 * z)), p_post_toss=1 / (1 + np.exp(-2 * z)), p_elo=0.5))
        d["date"] = (pd.Timestamp("2015-01-01") + pd.to_timedelta(np.arange(n) * 4, unit="D")).strftime("%Y-%m-%d")
        cs = d[["match_id", "date", "team1", "team2"]].astype({"match_id": str}).assign(winner=np.where(y == 1, "Delhi Capitals", "Punjab Kings"))
        odds = pd.DataFrame(dict(date=d["date"], team1="Delhi", team2="Punjab", odds1=1.9, odds2=1.9))[::2]
        shock = d[["match_id", "year", "p_pre_news", "p_post_toss"]].copy()
        shock[["p_pre_news", "p_post_toss"]] = 0.5
        return d[d["year"] == 2022], d[d["year"] == 2023], shock[::-1], odds, cs

    def test_each_block_is_shrunk_by_the_other_blocks_constant(self):
        new, first, shock, odds, cs = self.blocks()
        with mock.patch.object(ws, "N_BOOT", 200), mock.patch.object(ws, "boot_counts", side_effect=lambda n, *a, f=ws.boot_counts: f(n, 200)):
            out, d = ws.extension(new, first, shock, odds, cs)
            turned = new.assign(team1_won=1 - new["team1_won"])
            out2, d2 = ws.extension(turned, first, shock, odds, cs)
        c = out["shrink"]
        self.assertAlmostEqual(c["fitted on the first run"], 0.5, delta=0.1)
        self.assertEqual(c["fitted on the first run"], out2["shrink"]["fitted on the first run"])   # the new results cannot move it
        self.assertNotEqual(c["fitted on the new seasons"], out2["shrink"]["fitted on the new seasons"])
        a = (d["year"] == 2022).to_numpy()
        np.testing.assert_allclose(d.loc[a, "shrink_post_toss"], ws.shrink(d.loc[a, "p_post_toss"], c["fitted on the first run"]))
        np.testing.assert_allclose(d.loc[~a, "shrink_post_toss"], ws.shrink(d.loc[~a, "p_post_toss"], c["fitted on the new seasons"]))
        self.assertLess(out["X3_shrink_minus_model"]["post_toss"]["new"]["hi"], 0)
        self.assertLess(out["X2_slope"]["p_post_toss"]["new"]["hi"], 1)
        # the price covers every other match, the shock build is joined by match and is a coin here
        self.assertEqual((out["matches"]["new"], out["X1_post_toss_minus_closing"]["new"]["n"]), (dict(matches=600, with_closing=300), 300))
        self.assertAlmostEqual(out["X4_shock_minus_model"]["post_toss"]["pooled"]["diff"], -out["X5"]["post_toss_minus_coin"]["pooled"]["diff"])


if __name__ == "__main__":
    unittest.main()
