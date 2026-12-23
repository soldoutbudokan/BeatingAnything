"""How much spin a Test side bowls where (models/intl/plans.py), the plan of an announced XI, men without a rating, and roles from earlier matches."""
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from models.intl import config, plans, players_espn, prep, schedule, team, workload
from models.intl.config import FORMATS, ROLES_BAT

TEST = FORMATS["test"]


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
            rows.append((f"m{i}", pd.Timestamp("2012-01-01") + pd.Timedelta(days=7 * i), "X", f"p{k}", k < 3, "asia", True, k + 6, 4.0, *[u[k]] * 6, *b[k]))
    return pd.DataFrame(rows, columns=["match_id", "date", "side", "player", "spin", "region", "home", "slot", "w"] + [c + str(k) for c in "ueb" for k in range(3)])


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


class Before(unittest.TestCase):
    def test_a_side_with_no_earlier_test_has_no_plan(self):
        d = made_up_table(1.0, n=2)
        b = plans.Before("odi", d=d)
        self.assertEqual(list(b.shares("m1", "X", ["p3", "q", "p0"])), ["p3", "p0"])
        np.testing.assert_allclose(b.shares("m1", "X", ["p3"])["p3"], plans.weights(d)[9])
        self.assertEqual(b.shares("m1", "Y", ["p3"]), {})
        self.assertEqual(b.shares("m7", "X", ["p3"]), {})

    def test_a_tests_spinners_are_moved_by_the_matches_before_the_cut(self):
        d = made_up_table(1.5)
        f = plans.spin_factors(d, "2015-01-01")
        np.testing.assert_allclose(plans.Before("test", "2015-01-01", d=d).shares("m299", "X", ["p1"])["p1"], plans.weights(d, f)[299 * 6 + 1])
        self.assertGreater(f["asia"]["home"][0], 1.3)


class AnnouncedPlan(unittest.TestCase):
    """The plan of an announced Test XI, newcomers and all."""

    def setUp(self):
        self.order = [f"p{i}" for i in range(7)] + ["n8", "p8", "p9", "p10"]
        self.team = {"name": "X", "squad": [{"id": p, "usage": [0.3, 0.3, 0.3]} for p in ("p8", "p9")] + [{"id": f"p{k}", "usage": [0.0] * 3} for k in range(7)]}
        self.players = {"p10": {"usage": [0.25] * 3}}

    def shares(self, **k):
        q = schedule.usual_bowling(TEST, self.team, self.order, self.players, spin=lambda p: False, **k)
        return {e["id"]: e["mid"] for e in team.plan_of(TEST, q)}

    def test_newcomers_share_the_overs_with_the_men_the_side_knows(self):
        s, new = self.shares(sheet={"n8": 11}), workload.expected((0.0, 0), 11, False, "test")[1]
        self.assertEqual(set(s), {"p8", "p9", "p10", "n8"})
        self.assertAlmostEqual(s["n8"], 100 * new / (0.85 + new), places=1)
        self.assertAlmostEqual(sum(s.values()), 100.0, places=0)

    def test_a_new_keeper_at_eight_does_not_bowl(self):
        self.assertIn("n8", self.shares())                       # nothing known but that he bats at eight
        self.assertNotIn("n8", self.shares(sheet={"n8": 1}))

    def test_a_new_all_rounder_high_in_the_order_does(self):
        self.order[4], self.order[7] = "n8", "p4"
        self.assertIn("n8", self.shares(sheet={"n8": 7}))

    def test_his_record_in_other_cricket_beats_the_word_on_the_sheet(self):
        self.assertGreater(self.shares(work={"n8": [18.0, 20]}, sheet={"n8": 1})["n8"], 15)
        self.assertNotIn("n8", self.shares(work={"n8": [0.0, 20]}, sheet={"n8": 11}))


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
        t = {"name": "X", "last_match": "2026-12-01", "default": {"order": [], "plan": []},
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
