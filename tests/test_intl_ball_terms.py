"""Which rows of the ball model a delivery is read in: the state of the match, a man's own score, the over, the day (models/intl/prep.py,
fit.build_design), and what a man without a rating takes with him into the simulator."""
import unittest

import numpy as np
import pandas as pd

from models.intl import prep
from models.intl.config import FORMATS, NEED4_EDGES, REM4_EDGES, ROLES_BAT, RR4_EDGES, SCORE1_EDGES
from models.intl.backtest import simulate

try:
    from models.intl.fit import MARKS, SINCE_EDGES, build_design, indices, rw_walk
except ImportError:   # numba is not in the locked test requirements
    build_design = None


def deliveries(key, rows):
    """A frame with every column the design reads; rows: what differs from a quiet ball between two old hands."""
    base = dict(match_id="m", date=pd.Timestamp("2024-01-05"), inn=1, over=30, legal=True, batter="a", non_striker="b", bowler="z", bat_team="X", bowl_team="Y",
                venue="V", country="X", comp_season="X|2024", year="2024", bat_hand="R", bowl_type="pace_R", bowl_subtype="pace_R", bowl_spin=False, bowl_group="pace",
                bat_home=False, bowl_home=False, night=False, free_hit=False, pp_type=0, wkts_before=2, bf_before=40, brun_before=20, score_before=90, lead_before=90.0,
                target=np.nan, legal_before=180, m_legal_before=180, bowl_legal_before=30, role_bat_row=1, role_ns_row=1, role_bowl_row=2, exp_bat_row=2, exp_bowl_row=2,
                age_bat_b=2, age_bowl_b=2, since_w=-1, over_had=0, rem_ov=300.0, xf_bat=0.0, xf_bowl=0.0, xr_bat=0.0, xw_bat=0.0, xr_bowl=0.0, xw_bowl=0.0)
    f = pd.DataFrame([{**base, **r} for r in rows])
    f["target"] = f["target"].astype(float)
    for k, v in prep.match_state(f, key).items():
        f[k] = v
    f["rr4_b"] = np.int8(-1)
    return f


@unittest.skipIf(build_design is None, "numba not installed")
class Rows(unittest.TestCase):
    LAM = dict(l0=1.0, cell=1.0, comp=1.0, sit=1.0, cov=1.0, venue=1.0, venue2=1.0, bat=1.0, bat_split=1.0, bat_type=1.0, bowl=1.0, bowl_split=1.0, team=1.0, wk=1.0,
               since=1.0, pair=1.0, farm=1.0, had=1.0, mark=1.0, fresh=1.0)

    def read(self, key, rows, block, **lam):
        """The label of each delivery's row in a block, or None."""
        f = deliveries(key, rows)
        D, X = build_design(f, indices(f), FORMATS[key], {**self.LAM, **lam})
        o, labels, _ = D.blocks[block]
        A = X[:, o:o + len(labels)].toarray()
        self.assertTrue((A.sum(1) <= 1).all())
        return [labels[int(a.argmax())] if a.any() else None for a in A]

    def test_a_mans_own_score(self):
        runs = (0, MARKS[0] - 1, MARKS[0], 49, 50, 99, 100, 230)
        got = dict(zip(runs, self.read("odi", [dict(brun_before=s) for s in runs], "mark")))
        self.assertEqual(got, {s: f"from_{max(m for m in MARKS if m <= s)}" if s >= MARKS[0] else None for s in runs})
        self.assertTrue(got[49] != got[50] and got[99] != got[100])

    def test_a_bowlers_first_over(self):
        for key in ("odi", "test"):
            self.assertEqual(self.read(key, [dict(bowl_legal_before=n) for n in (0, 1, 5, 6, 60)], "fresh"), ["first_ball", "first_over", "first_over", None, None])

    def test_the_ball_of_the_over(self):
        self.assertEqual(self.read("odi", [dict(over_had=n) for n in range(6)], "had"), [f"b{n}" for n in range(6)])

    def test_after_a_wicket_the_new_man_and_the_one_who_stayed(self):
        """Three balls after a wicket: a man who has faced one is new, one who has faced four was there before. None before the first wicket or
        sixty balls on."""
        last = lambda n: SINCE_EDGES[np.searchsorted(SINCE_EDGES, n, side="right") - 1]
        got = self.read("test", [dict(since_w=3, bf_before=1), dict(since_w=3, bf_before=4), dict(since_w=0, bf_before=0), dict(since_w=-1, bf_before=4), dict(since_w=60, bf_before=9)],
                        "since")
        self.assertEqual(got, [f"new_{last(3)}", f"old_{last(3)}", "new_0", None, None])

    def test_the_end_of_a_day_and_the_next_morning(self):
        at = lambda overs: dict(m_legal_before=6 * overs)
        got = self.read("test", [at(0), at(74), at(75), at(85), at(89), at(90), at(94), at(95), at(179), at(181)], "stumps", stumps=1.0)
        self.assertEqual(got, [None, None, "last_fifteen", "last_five", "last_over", "first_five", "first_five", None, "last_over", "first_five"])

    def test_wickets_down_have_a_row_of_their_own(self):
        self.assertEqual(self.read("odi", [dict(wkts_before=w) for w in (0, 4, 9)], "wk"), ["w0", "w4", "w9"])

    def test_who_bats_with_whom(self):
        r = ROLES_BAT.index
        got = self.read("test", [dict(role_bat_row=r("top"), role_ns_row=r("middle")), dict(role_bat_row=r("eleven"), role_ns_row=r("top"), over_had=5)], "farm")
        self.assertEqual(got, [None, "ten_with_better_b5"])

    def test_the_third_innings_lead_by_the_time_left(self):
        at = lambda inn, lead, left: dict(inn=inn, lead_before=float(lead), rem_ov=float(left))
        got = self.read("test", [at(3, -40, 250), at(3, 0, 200), at(3, 99, 60), at(3, 330, 59), at(3, 460, 130), at(2, 330, 59), at(4, -200, 59)], "setup", setup=1.0)
        self.assertEqual(got, ["lead0_left3", "lead1_left3", "lead1_left1", "lead4_left0", "lead5_left2", None, None])

    def test_spin_by_five_overs(self):
        got = self.read("odi", [dict(over=o, bowl_spin=s) for o, s in ((0, True), (4, True), (12, True), (49, True), (12, False))], "spin_ov", spin_ov=1.0)
        self.assertEqual(got, ["from_0", "from_0", "from_10", "from_45", None])

    def test_the_shape_of_an_innings_by_the_year(self):
        """Every block of five overs has a row for each year, and steps only from its own row of the year before."""
        rows = [dict(over=o, year=y, comp_season=f"X|{y}") for y, o in (("2023", 0), ("2023", 49), ("2024", 7), ("2024", 45))]
        self.assertEqual(self.read("odi", rows, "gs_ov", gs_ov=1.0), ["2023_from_0", "2023_from_45", "2024_from_5", "2024_from_45"])
        f = deliveries("odi", rows)
        D, _ = build_design(f, indices(f), FORMATS["odi"], {**self.LAM, "gs_ov": 1.0})
        o, labels, _ = D.blocks["gs_ov"]
        prev, cur, _, blk = rw_walk(D.blocks)
        steps = [(labels[a - o], labels[b - o]) for a, b, k in zip(prev, cur, blk) if k == "gs_ov"]
        self.assertEqual(sorted(steps), sorted((f"2023_from_{v}", f"2024_from_{v}") for v in range(0, 50, 5)))

    def test_terms_are_there_only_when_asked_for(self):
        f = deliveries("odi", [{}])
        D, _ = build_design(f, indices(f), FORMATS["odi"], {k: v for k, v in self.LAM.items() if k not in ("had", "mark", "fresh")})
        self.assertFalse({"had", "mark", "fresh"} & set(D.blocks))


class State(unittest.TestCase):
    """prep.match_state and prep.time_left, by hand."""

    def test_a_chase_in_an_odi(self):
        """Needing 120 off 120 balls is six an over; with 15 off the last ball the rate is what it is over one ball."""
        f = deliveries("odi", [dict(inn=2, over=30, target=241.0, score_before=121, legal_before=180, wkts_before=5), dict(inn=2, over=49, target=250.0, score_before=235, legal_before=299, wkts_before=8),
                               dict(inn=1)])
        self.assertEqual(f["rrr"].tolist()[:2], [6.0, 90.0])
        self.assertEqual((f["rrr_b"].iloc[2], f["wih_b"].tolist()), (-1, [1, 0, 2]))

    def test_positions_in_a_test(self):
        f = deliveries("test", [dict(inn=1, lead_before=400.0), dict(inn=2, lead_before=-60.0), dict(inn=3, lead_before=120.0), dict(inn=4, target=300.0, score_before=100)])
        at = lambda x, edges: int(np.searchsorted(edges, x, side="right") - 1)
        self.assertEqual(f["pos12_b"].iloc[0], at(400, SCORE1_EDGES))
        self.assertEqual((f["pos12_b"].iloc[1] >= 5, f["pos12_b"].tolist()[2:]), (True, [-1, -1]))
        self.assertEqual((f["lead3_b"].tolist()[:2], f["lead3_b"].iloc[3], f["need4_b"].tolist()), ([-1, -1], -1, [-1, -1, -1, at(200, NEED4_EDGES)]))

    def test_overs_left(self):
        """A drawn match had room for the overs it used; one that was won for ten more, or for what the country's Tests usually have if that
        is more; none for more than a full five days and ten overs. The fourth innings reads the rate against what is left."""
        m = pd.DataFrame(dict(match_id=["d", "w", "s"], m_legal=[6 * 400, 6 * 380, 6 * 200], result=["draw", "won", "won"], country=["A", "A", "Nowhere"]))
        b = pd.DataFrame(dict(match_id=["d", "d", "w", "s"], inn=[1, 4, 4, 2], m_legal_before=[0, 6 * 350, 6 * 340, 6 * 150], target=[np.nan, 300.0, 210.0, np.nan],
                              score_before=[0, 150, 10, 5]))
        q = prep.time_left(b, m, {"A": [300, 380, 460], "_pooled": [340, 350, 360]})
        self.assertEqual([round(float(x)) for x in q["avail"]], [400, 400, 390, 350])
        self.assertEqual([round(float(x)) for x in q["rem_ov"]], [400, 50, 50, 200])
        cell = lambda rr, left: (np.searchsorted(RR4_EDGES, rr, side="right") - 1) * 4 + np.searchsorted(REM4_EDGES, left, side="right") - 1
        self.assertEqual(q["rr4_b"].tolist(), [-1, cell(150 / 50, 50), cell(200 / 50, 50), -1])
        long = prep.time_left(b.iloc[[0]], m.assign(m_legal=6 * 900), {"_pooled": [340]})
        self.assertEqual(float(long["avail"].iloc[0]), 460.0)


class Unrated(unittest.TestCase):
    def test_a_man_without_a_rating_brings_what_is_known_of_him(self):
        styles = pd.DataFrame(dict(bat_hand=["L", None, "R"], bowl_subtype=["OB", "spin_U", None]), index=["p", "q", "r"])
        f = simulate.facts(styles, {"p": {"bat": [0.1]}})
        self.assertEqual(f("p"), {"hand": "L", "sub": "OB", "own": {"bat": [0.1]}})
        self.assertEqual((f("q"), f("r"), f("nobody")), ({}, {"hand": "R"}, {}))


if __name__ == "__main__":
    unittest.main()
