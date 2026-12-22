"""Who bowls how much in a Test (models/intl/plans.py, team.usual_share), men without a rating, and roles from earlier matches."""
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from models.intl import config, plans, players_espn, prep, schedule, team
from models.intl.config import FORMATS, ROLES_BAT

TEST = FORMATS["test"]


class UsualShare(unittest.TestCase):
    """What the side gave him, else his own last Tests, else his one-day overs, else a newcomer's share."""

    def test_the_sides_own_record_comes_first(self):
        self.assertEqual(team.usual_share([0.3, 0.2, 0.1], [0.1] * 3, 10.0, False, 9), [0.3, 0.2, 0.1])

    def test_a_man_picked_and_not_used_gets_nothing_whatever_he_bowls_in_odis(self):
        self.assertIsNone(team.usual_share([0.0] * 3, [0.2] * 3, 10.0, False, 9))

    def test_a_man_the_side_has_not_picked_lately_keeps_his_own_share(self):
        self.assertEqual(team.usual_share(None, [0.2, 0.1, 0.3], 1.0, True, 7), [0.2, 0.1, 0.3])

    def test_his_one_day_overs_stand_in_when_he_has_not_bowled_in_a_test(self):
        self.assertEqual(team.usual_share(None, None, 9.0, False, 9), team.fallback_usage(TEST, 9.0, False))
        self.assertEqual(team.usual_share(None, [0.0] * 3, 9.0, True, 9), team.fallback_usage(TEST, 9.0, True))

    def test_only_a_newcomer_low_in_the_order_is_taken_for_a_bowler(self):
        self.assertEqual(team.usual_share(None, None, None, False, 8), [team.NEW_BOWLER] * 3)
        self.assertIsNone(team.usual_share(None, None, None, False, 7))
        self.assertIsNone(team.usual_share(None, [0.0] * 3, None, False, 8))   # a keeper with Tests behind him


class OwnShares(unittest.TestCase):
    def setUp(self):
        xi = [f"p{i}" for i in range(11)]
        self.m = pd.DataFrame({"match_id": ["m1", "m2"], "date": pd.to_datetime(["2020-01-01", "2024-01-01"]),
                               "players": [json.dumps({"X": xi, "Y": [f"q{i}" for i in range(11)]}), json.dumps({"X": xi[1:] + ["new"]})]})
        lg = pd.DataFrame([("m1", "X", "p0", 0, 60), ("m1", "X", "p1", 0, 60), ("m2", "X", "p1", 0, 90), ("m2", "X", "new", 0, 30)],
                          columns=["match_id", "bowl_team", "bowler", "phase", "n"])
        lg = lg.loc[lg.index.repeat(lg["n"])].drop(columns="n")
        self.by_match, self.team_ph = team.phase_balls(lg)

    def test_mean_over_his_own_matches_with_blanks_counted(self):
        s = team.own_shares(self.m, self.by_match, self.team_ph)
        np.testing.assert_allclose(s["p0"], [0.5, 0, 0])
        np.testing.assert_allclose(s["p1"], [(0.5 + 0.75) / 2, 0, 0])
        np.testing.assert_allclose(s["p2"], [0, 0, 0])
        np.testing.assert_allclose(s["new"], [0.25, 0, 0])
        self.assertNotIn("q0", s)      # his side's bowling is not in the data

    def test_men_who_stopped_before_since_are_left_out(self):
        s = team.own_shares(self.m, self.by_match, self.team_ph, since=pd.Timestamp("2023-01-01"))
        self.assertNotIn("p0", s)
        self.assertIn("p1", s)


class Ground(unittest.TestCase):
    F = {"asia": {"home": [1.3, 1.3, 1.1], "away": [1.4, 1.2, 1.2]}, "sena": {"home": [0.8, 0.9, 1.0], "away": [0.7, 0.9, 1.0]}}

    def test_only_spinners_move_and_home_and_away_differ(self):
        q = {"s": [0.2, 0.2, 0.2], "f": [0.8, 0.8, 0.8]}
        away = team.with_ground(q, lambda p: p == "s", self.F, "sena", False)
        np.testing.assert_allclose(away["s"], [0.14, 0.18, 0.2])
        self.assertEqual(away["f"], q["f"])
        np.testing.assert_allclose(team.with_ground(q, lambda p: p == "s", self.F, "sena", True)["s"], [0.16, 0.18, 0.2])
        self.assertIs(team.with_ground(q, lambda p: True, self.F, "other", True), q)
        self.assertIs(team.with_ground(q, lambda p: True, None, "asia", True), q)

    def test_a_published_plan_still_adds_to_100(self):
        plan = [{"id": "s", "nb": 20.0, "mid": 20.0, "old": 20.0}, {"id": "f", "nb": 80.0, "mid": 80.0, "old": 80.0}]
        out = {e["id"]: e for e in schedule.plan_on_ground(plan, lambda p: p == "s", self.F, "asia", True)}
        for c in ("nb", "mid", "old"):
            self.assertAlmostEqual(out["s"][c] + out["f"][c], 100.0, places=1)
        self.assertAlmostEqual(out["s"]["nb"], 100 * 0.26 / 1.06, places=1)
        self.assertEqual(plan[0]["nb"], 20.0)      # the side's own plan is left alone
        self.assertIs(schedule.plan_on_ground(plan, None, None, "asia", True), plan)


def made_up_table(factor, n=300, seed=1):
    """Sides of six bowlers, three of them spinners, whose overs follow the usual shares with the spinners' times `factor`."""
    r, rows = np.random.default_rng(seed), []
    for i in range(n):
        u = r.dirichlet(np.ones(6) * 4)
        w = u * np.where(np.arange(6) < 3, factor, 1.0)
        b = np.stack([r.multinomial(300, w / w.sum()) for _ in range(3)], 1)
        for k in range(6):
            rows.append((f"m{i}", pd.Timestamp("2012-01-01") + pd.Timedelta(days=7 * i), "X", f"p{k}", k < 3, "asia", True, k + 6, None, *[u[k]] * 3, *[np.nan] * 3, *b[k]))
    cols = ["match_id", "date", "side", "player", "spin", "region", "home", "slot", "odi_overs"]
    return pd.DataFrame(rows, columns=cols + [c + str(k) for c in "uob" for k in range(3)])


class SpinFactors(unittest.TestCase):
    def test_the_fit_finds_how_much_more_the_spinners_bowled(self):
        f = plans.spin_factors(made_up_table(1.5), "2030-01-01")
        np.testing.assert_allclose(f["asia"]["home"], [1.5] * 3, rtol=0.05)
        np.testing.assert_allclose(f["sena"]["away"], [1.0] * 3)      # no match there: no change

    def test_matches_from_the_date_on_are_not_used(self):
        d = made_up_table(1.0)
        late = made_up_table(3.0, seed=2).assign(date=pd.Timestamp("2025-01-01"))
        late["match_id"] = "late" + late["match_id"]
        a = plans.spin_factors(d, "2020-01-01")
        self.assertEqual(a, plans.spin_factors(pd.concat([d, late], ignore_index=True), "2020-01-01"))

    def test_weights_apply_the_factor_of_the_cell(self):
        d = made_up_table(1.0, n=2)
        f = {r: {"home": [2.0, 3.0, 4.0], "away": [9.0] * 3} for r in plans.REGIONS}
        a, b = plans.weights(d), plans.weights(d, f)
        np.testing.assert_allclose(b[:3], a[:3] * [2.0, 3.0, 4.0])
        np.testing.assert_allclose(b[3:6], a[3:6])

    def test_score_counts_overs_given_to_the_wrong_man(self):
        d = made_up_table(1.0, n=1)
        y = d[["b0", "b1", "b2"]].to_numpy(float)
        d[["b0", "b1", "b2"]] = 0.0
        d.loc[0, ["b0", "b1", "b2"]] = 100.0
        none = np.zeros((6, 3))
        right, wrong = none.copy(), none.copy()
        right[0], wrong[5] = 1.0, 1.0
        self.assertAlmostEqual(plans.score(d, right)["wrong"], 0.0)
        self.assertAlmostEqual(plans.score(d, wrong)["wrong"], 1.0)
        self.assertAlmostEqual(plans.score(d, wrong)["spin_error"], 1.0)
        self.assertEqual(y.shape, (6, 3))


class AnnouncedPlan(unittest.TestCase):
    """The plan of an announced Test XI, newcomers and all."""

    def setUp(self):
        self.order = [f"p{i}" for i in range(7)] + ["n8", "p8", "p9", "p10"]
        self.team = {"name": "X", "squad": [{"id": p, "usage": [0.3, 0.3, 0.3]} for p in ("p8", "p9")] + [{"id": "p6", "usage": [0.0] * 3}],
                     "others": {"p10": [0.25] * 3, "p5": [0.0] * 3}}

    def shares(self, **k):
        return {e["id"]: e["mid"] for e in schedule.plan_from_usage(TEST, self.team, self.order, lambda p: False, **k)}

    def test_newcomers_share_the_overs_with_the_men_the_side_knows(self):
        s = self.shares(bowls={"n8": True})
        self.assertEqual(set(s), {"p8", "p9", "p10", "n8"})
        self.assertAlmostEqual(s["n8"], 100 * 0.2 / 1.05, places=1)
        self.assertAlmostEqual(sum(s.values()), 100.0, places=0)

    def test_a_new_keeper_at_eight_does_not_bowl(self):
        self.assertNotIn("n8", self.shares(bowls={"n8": False}))

    def test_a_new_all_rounder_high_in_the_order_does(self):
        self.order[4], self.order[7] = "n8", "p4"
        self.assertIn("n8", self.shares(bowls={"n8": True}))

    def test_one_day_overs_stand_in_for_a_man_without_a_test(self):
        self.assertAlmostEqual(self.shares(bowls={"n8": True}, odi_overs={"p3": 5.0})["p3"],
                               100 * team.fallback_usage(TEST, 5.0, False)[1] / (1.05 + team.fallback_usage(TEST, 5.0, False)[1]), places=1)


class PlayerPages(unittest.TestCase):
    PAGE = {"athlete": {"displayName": "A Newcomer", "displayDOB": "5/3/2004", "batStyle": [{"description": "Left-hand bat"}],
                        "bowlStyle": [{"description": "Slow left-arm orthodox"}]}}

    def test_a_page_is_read_and_coded_as_the_simulator_wants_it(self):
        p = players_espn.parse(self.PAGE)
        self.assertEqual((p["dob"], p["bat_style"]), ("2004-03-05", "Left-hand bat"))
        self.assertEqual(players_espn.coded(p), {"hand": "L", "group": "spin", "sub": "SLA"})
        self.assertEqual(players_espn.coded(players_espn.parse({})), {"hand": None, "group": None, "sub": None})

    def test_the_schedule_asks_once_and_goes_on_without_an_answer(self):
        with mock.patch.object(schedule, "FACTS", {}), mock.patch.object(players_espn, "fetch", return_value=self.PAGE) as f:
            self.assertEqual(schedule.facts("123"), {"hand": "L", "group": "spin", "sub": "SLA"})
            schedule.facts("123")
            self.assertEqual(f.call_count, 1)
        with mock.patch.object(schedule, "FACTS", {}), mock.patch.object(players_espn, "fetch", side_effect=urllib.error.URLError("down")):
            self.assertEqual(schedule.facts("124"), {})

    def test_an_announced_newcomer_bowls_as_his_page_says(self):
        xi = [{"cricinfo": str(i), "name": f"p{i}", "pos": "BT" if i < 7 else "Bowler"} for i in range(11)]
        ids = {str(i): f"p{i}" for i in range(10)}
        t = {"name": "X", "last_match": "2026-12-01", "default": {"order": [], "plan": []}, "others": {},
             "squad": [{"id": f"p{i}", "usage": [0.3] * 3} for i in (7, 8, 9)]}
        rated = {"bat": {f"p{i}" for i in range(10)}, "bowl": {f"p{i}" for i in range(10)}}
        lu = schedule.lineup(TEST, t, "2026-12-26", xi, ids, None, {}, rated, lambda c: {"hand": "L", "group": "spin", "sub": "SLA"})
        self.assertEqual(lu["roles"], {"espn:10": {"bat": "eleven", "bowl": "spin_front", "hand": "L", "sub": "SLA"}})
        self.assertIn("espn:10", {e["id"] for e in lu["plan"]})
        lu = schedule.lineup(TEST, t, "2026-12-26", xi, ids, None, {}, rated)      # nobody to ask: a seamer, as before
        self.assertEqual(lu["roles"]["espn:10"]["bowl"], "pace_front")


class Roles(unittest.TestCase):
    """A man's role comes from what was known before the ball."""

    def balls(self, rows):
        d = pd.DataFrame(rows, columns=["match_id", "inn", "batter", "bat_pos", "bowler", "n"])
        d = d.loc[d.index.repeat(d["n"])].drop(columns="n").reset_index(drop=True)
        return d.assign(legal=True, bowl_spin=False)

    def test_slots_and_edges_agree(self):
        self.assertEqual([ROLES_BAT[i] for i in prep.bat_role(np.arange(1, 12))], config.BAT_SLOT_ROLE)

    def test_a_batters_role_is_the_mean_of_his_last_ten_innings(self):
        rows = [(f"m{k:02d}", 1, "b", 9 if k < 5 else 3, "w", 1) for k in range(20)]
        r = prep.bat_roles(self.balls(rows))
        self.assertEqual(ROLES_BAT[r["role_bat_row"][0]], "nine")
        self.assertEqual(ROLES_BAT[r["role_bat_row"][19]], "top")
        self.assertAlmostEqual(r["bat_pos_mean"][10], (4 * 9 + 6 * 3) / 10)

    def test_a_bowlers_role_leaves_out_the_match_itself(self):
        rows = [(f"m{k}", 1, "b", 9, "w", 6 * n) for k, n in enumerate((30, 2, 2))]
        r = prep.bowl_roles(self.balls(rows), (8, 22))
        first = [r["role_bowl_row"][i] for i in (0, 180, 192)]
        self.assertEqual(first, [2, 2, 1])      # no record and never batted: front-line; then 30 overs; then the mean of 30 and 2
        self.assertTrue(np.isnan(r["bowl_opm"][0]))

    def test_a_newcomers_role_comes_from_where_he_bats(self):
        rows = [("m1", 1, w, pos, "x", 1) for w, pos in (("a", 4), ("b", 7), ("c", 8))] + [("m1", 2, "z", 1, w, 60) for w in "abc"]
        d = self.balls(rows)
        r = prep.bowl_roles(d, (8, 22))["role_bowl_row"]
        self.assertEqual([r[(d["bowler"] == w).to_numpy()][0] for w in "abc"], [0, 1, 2])

    def test_pace_and_spin(self):
        self.assertEqual([prep.group_of(t) for t in ("RFM", "LF", "LB", "OB", "SLA", "SLW", "", "none", None)],
                         ["pace", "pace", "spin", "spin", "spin", "spin", None, None, None])


class Night(unittest.TestCase):
    def test_the_feeds_mark_decides(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "starts.csv"
            pd.DataFrame({"match_id": ["1", "2", "9"], "start_utc": ["2025-12-04T04:00Z"] * 3, "night": [1, 0, 1]}).to_csv(p, index=False)
            m = pd.DataFrame({"match_id": ["1", "2", "3"]})
            self.assertEqual(prep.night_matches(m, p), {"1"})
            self.assertEqual(prep.night_matches(m, Path(t) / "none.csv"), set())

    def test_the_table_knows_the_day_night_tests(self):
        t = pd.read_csv(config.STARTS, dtype={"match_id": str})
        n = t[(t["fmt"] == "test") & (t["night"] == 1)]
        self.assertEqual(n["start_utc"].min()[:10], "2015-11-27")          # Adelaide, the first of them
        self.assertGreaterEqual(len(n), 25)


if __name__ == "__main__":
    unittest.main()
