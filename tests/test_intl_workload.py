"""What a man is expected to bowl (models/intl/workload.py) and where he bats (models/intl/orders.py): earlier matches only."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from models.intl import orders, prep, workload
from models.intl.config import ROLES_BOWL

DAY = pd.Timestamp("2020-06-01")


def records(rows):
    """rows: (man, days before DAY, kind of cricket, overs bowled or None when he only batted)."""
    return workload.Records(pd.DataFrame([dict(p=p, n=30 if o is None else 6 * o, side="bat" if o is None else "bowl", family=c, match_id=f"{c}{d}",
                                               last=DAY - pd.Timedelta(days=d)) for p, d, c, o in rows],
                                         columns=["p", "n", "side", "family", "match_id", "last"]))


class HisRecord(unittest.TestCase):
    def test_each_kind_of_cricket_counts_in_its_own_overs(self):
        r = records([("a", 10, "T20", 3.4), ("a", 20, "T20", 3.4), ("a", 30, "FC", 15.0)])
        self.assertAlmostEqual(r.work("a", DAY, "test")[0], 2 * 1.0 + 0.5)
        self.assertEqual(r.work("a", DAY, "test")[1], 3)
        self.assertAlmostEqual(r.work("a", DAY, "odi")[0], 2 * 1.0 + 0.5 ** workload.POWER["odi"])
        self.assertEqual(r.work("nobody", DAY, "odi"), (0.0, 0))

    def test_only_the_three_years_before_the_day_count(self):
        r = records([("a", 0, "FC", 30.0), ("a", 1, "FC", 15.0), ("a", 3 * 366, "FC", 30.0)])
        s, n = r.work("a", DAY, "test")                                          # the match that ends that day is not over
        self.assertEqual((round(s, 6), n), (0.5, 1))

    def test_a_match_he_only_batted_in_counts_against_him(self):
        r = records([("a", 5, "ODI", 8.5), ("a", 9, "ODI", None)])
        self.assertAlmostEqual(r.work("a", DAY, "test")[0], 2 * 0.5)

    def test_bowling_more_than_a_front_line_bowler_is_no_more_than_one(self):
        self.assertAlmostEqual(workload.level(records([("a", 5, "FC", 55.0)]).work("a", DAY, "test"), 11, "test"), (1 + .95) / 2)

    def test_without_a_record_where_he_bats_decides(self):
        for key in workload.FRONT:
            v = [workload.level((0.0, 0), k, key) for k in range(1, 12)]
            self.assertEqual(v, sorted(v))
            self.assertLess(v[0], 0.1)
            self.assertGreater(v[8], 0.8)
        self.assertLess(abs(workload.level((19.0, 20), 1, "odi") - 0.907), 0.001)       # with one, it hardly matters

    def test_his_type_decides_the_phases(self):
        pace, spin = (workload.expected((9.0, 9), 10, s, "odi") for s in (False, True))
        self.assertAlmostEqual(pace.sum(), spin.sum())
        self.assertGreater(pace[0], 5 * spin[0])
        self.assertGreater(spin[1], pace[1])


class ForHisSide(unittest.TestCase):
    def test_recent_matches_count_more_and_only_those_he_was_picked_for(self):
        old, new = np.array([0.0, 4.0, 0.0]), np.array([1.0, 8.0, 1.0])
        u = workload.recent([(["a", "b"], {"a": old}), (["a"], {"a": new}), (["b"], {})])
        w = 0.5 ** (np.arange(3) / workload.HALF_LIFE)
        self.assertAlmostEqual(u["a"][0], w[1] + w[2])
        np.testing.assert_allclose(u["a"][1], w[1] * new + w[2] * old)
        self.assertEqual((u["b"][0], u["b"][1].sum()), (w[0] + w[2], 0.0))              # picked twice, never given the ball
        self.assertEqual(len(workload.recent([(["a"], {})] * 40 + [(["b"], {})] * workload.LAST)), 1)

    def test_what_he_does_elsewhere_weighs_as_half_a_match(self):
        e = np.array([3.0, 5.0, 1.0])
        np.testing.assert_allclose(workload.usual(0.0, np.zeros(3), e), e)              # not picked lately: all there is
        np.testing.assert_allclose(workload.usual(4.5, 4.5 * np.array([2.0, 4.0, 0.0]), e), (9 * np.array([2.0, 4.0, 0.0]) + e) / 10)

    def test_a_plan_has_eight_men_who_bowl(self):
        q = {f"p{k}": [0.0, k / 4, 0.0] for k in range(12)}
        self.assertEqual(workload.attack(q, "odi"), [f"p{k}" for k in range(11, 3, -1)])
        self.assertEqual(workload.attack({"a": [0.1, 0.1, 0.0], "b": [0.1, 0.1, 0.2]}, "odi"), ["b"])
        self.assertEqual(workload.attack({"a": [0.01, 0.0, 0.0], "b": [0.02, 0.02, 0.0]}, "test"), ["b"])

    def test_a_new_mans_role_is_the_fits(self):
        b = pd.DataFrame([dict(match_id="m", inn=1, batter=f"w{k}", bat_pos=k, bowler="x", legal=True, bowl_spin=False) for k in range(1, 12)]
                         + [dict(match_id="m", inn=2, batter="z", bat_pos=1, bowler=f"w{k}", legal=True, bowl_spin=k % 2 == 0) for k in range(1, 12)])
        row = prep.bowl_roles(b, (3, 7))["role_bowl_row"][11:]
        self.assertEqual([ROLES_BOWL[i] for i in row], [workload.new_role(k, k % 2 == 0) for k in range(1, 12)])


# %% a small world: two sides of eleven, a match a month
def world(n=6, last=None):
    """n ODIs between X and Y; X's x10 and x9 bowl 10 and 5 overs of the middle phase, but in the last one x0 bowls all (last: other overs)."""
    side = {t: [f"{t.lower()}{k}" for k in range(11)] for t in "XY"}
    m, f = [], []
    for i in range(n):
        d = pd.Timestamp("2020-01-01") + pd.DateOffset(months=i)
        m.append(dict(match_id=f"m{i}", date=d, players=json.dumps(side), country="England"))
        x = {"x0": 20} if i == n - 1 else {"x10": 10, "x9": 5}
        for t, u, got in (("Y", "X", x if last is None or i < n - 1 else last), ("X", "Y", {"y10": 10, "y9": 5})):
            balls = [w for w, o in got.items() for _ in range(6 * o)]
            f += [dict(match_id=f"m{i}", date=d, inn=1 if t == "Y" else 2, bat_team=t, batter=side[t][k % 11], bat_pos=k % 11 + 1, bowl_team=u, bowler=w,
                       phase=1, legal=True, whole=i != 1) for k, w in enumerate(balls)]
    return pd.DataFrame(m), pd.DataFrame(f), pd.DataFrame({"bowl_group": ["spin"]}, index=["x9"])


class EveryEleven(unittest.TestCase):
    def table(self, m, f, st):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(pd, "read_parquet", side_effect=lambda p, columns=None: {"matches": m, "frame": f, "styles": st}[Path(p).stem].copy()):
            return workload.table("odi", "2020-01-01", Path(tmp), records([]))

    def test_the_match_itself_says_nothing(self):
        d = self.table(*world())
        e = self.table(*world(last={"x5": 3, "x6": 17}))
        known = ["match_id", "side", "player", "slot", "w", "u0", "u1", "u2", "level", "e0", "e1", "e2"]
        pd.testing.assert_frame_equal(d[known], e[known])
        q = d[(d["match_id"] == "m5") & (d["side"] == "X")].set_index("player")
        np.testing.assert_allclose([q.loc["x10", "u1"], q.loc["x9", "u1"], q.loc["x0", "u1"], q.loc["x0", "b1"]], [10.0, 5.0, 0.0, 120.0])
        self.assertTrue(np.isnan(d[d["match_id"] == "m0"]["u1"]).all())
        self.assertAlmostEqual(q.loc["x0", "w"], sum(0.5 ** (np.arange(4) / workload.HALF_LIFE)))     # four of the five before: one was cut short
        self.assertFalse(d[d["match_id"] == "m1"]["whole"].any())
        self.assertTrue(q.loc["x9", "spin"])

    def test_weights_follow_from_the_rows(self):
        d = self.table(*world())
        w = pd.DataFrame(workload.weights(d), index=pd.MultiIndex.from_frame(d[["match_id", "side", "player"]]))
        at = d.set_index(["match_id", "side", "player"])["slot"]
        np.testing.assert_allclose(w.loc[("m0", "X", "x10")], workload.expected((0.0, 0), at["m0", "X", "x10"], False, "odi"))
        self.assertEqual(at["m1", "X"].tolist(), list(range(1, 12)))                  # from the second match on they stand where they batted
        self.assertAlmostEqual(w.loc[("m3", "X", "x10")][1], 10.0, delta=2.0)
        self.assertLess(w.loc[("m5", "X", "x0")].sum(), 0.3)

    def test_score_counts_overs_given_to_the_wrong_man(self):
        d = pd.DataFrame({"match_id": "m", "side": "X", "player": list("abc"), "spin": [True, False, False], "b0": [60.0, 0, 0], "b1": [60.0, 0, 0], "b2": [60.0, 0, 0]})
        right, wrong = np.array([[1.0] * 3, [0] * 3, [0] * 3]), np.array([[0.0] * 3, [1] * 3, [0] * 3])
        a, b = workload.score(d, right, "test").iloc[0], workload.score(d, wrong, "test").iloc[0]
        self.assertEqual((a["wrong"], a["wrong_phase"], a["spin_error"]), (0.0, 0.0, 0.0))
        for k, v in dict(wrong=1.0, wrong_phase=1.0, spin_error=1.0, spin_bias=-1.0).items():
            self.assertAlmostEqual(b[k], v)


# %% batting orders
class UsualOrder(unittest.TestCase):
    def test_batting_orders_come_from_earlier_matches(self):
        """A man's place comes from his earlier first innings for that side; the match itself says nothing."""
        rows = [("m1", "2020-01-01", 1, "X", p, k) for k, p in enumerate("abcd", 1)] + [("m1", "2020-01-01", 3, "X", p, k) for k, p in enumerate("dcba", 1)]
        rows += [("m2", "2020-02-01", 2, "X", p, k) for k, p in enumerate("bacd", 1)] + [("m2", "2020-02-01", 1, "Y", "a", 9)]
        rows += [("m3", "2020-03-01", 1, "X", p, k) for k, p in enumerate("dnbac", 1)]
        f = pd.DataFrame(rows, columns=["match_id", "date", "inn", "bat_team", "batter", "bat_pos"]).assign(date=lambda x: pd.to_datetime(x["date"]))
        s = orders.Slots(f, (np.inf,))                                               # every innings counts the same
        day = lambda m: pd.Timestamp(f"2020-0{m}-01")
        self.assertEqual([s.place("X", "a", day(m)) for m in (1, 2, 3)], [None, 1.0, 1.5])
        self.assertAlmostEqual(s.place("X", "a", day(4)), (1 + 2 + 4) / 3)
        self.assertEqual((s.place("X", "n", day(3)), s.place("Y", "a", day(3))), (None, 9.0))
        for xi in ("abcdn", "ndbca"):
            self.assertEqual("".join(s.order("X", day(3), list(xi))), "bacdn")       # n is new and nothing is known of him: the middle of an order
        self.assertEqual("".join(s.order("X", day(1), list("cab"))), "abc")          # nobody has batted yet: by their names, not as they are listed

    def test_a_man_new_to_the_side_goes_in_where_all_his_cricket_puts_him(self):
        """An opener elsewhere goes in second, a bowler who has never batted last, an unknown man in the middle. A match that ends on the day is not over."""
        rows = [("m1", "2020-01-01", 1, "X", p, k) for k, p in enumerate("abcdefghij", 1)]
        f = pd.DataFrame(rows, columns=["match_id", "date", "inn", "bat_team", "batter", "bat_pos"]).assign(date=lambda x: pd.to_datetime(x["date"]))
        had = [("open", d, "T20", None, 1.0) for d in (3, 9, 30)] + [("open", 0, "ODI", None, 11.0)] + [("ball", d, "FC", 30.0, np.nan) for d in (5, 15)] + [("both", d, "T20", 3.4, 7.0) for d in (4, 8)]
        r = workload.Records(pd.DataFrame([dict(p=p, n=30 if o is None else 6 * o, side="bat" if o is None else "bowl", family=c, match_id=f"{c}{d}",
                                                last=DAY - pd.Timedelta(days=d), place=k) for p, d, c, o, k in had]))
        s, (start, more, unknown, few), w = orders.Slots(f, records=r), orders.NEW, 0.5 ** (1 / 5)
        self.assertAlmostEqual(s.new("open", DAY), (few * start + 1 + w + w * w) / (few + 1 + w + w * w))
        self.assertAlmostEqual(s.new("both", DAY), (few * (start + more) + 7 * (1 + w)) / (few + 1 + w))
        self.assertAlmostEqual(s.new("ball", DAY), start + more)
        self.assertEqual((s.new("who", DAY), orders.Slots(f).new("open", DAY)), (unknown, unknown))
        for man, at in (("open", 1), ("ball", 10), ("who", 6), ("both", 7)):
            self.assertEqual(s.order("X", DAY, [man, *"jihgfedcba"]).index(man), at, man)

    def test_a_night_watchman_is_back_in_the_tail_the_next_time(self):
        """One innings far above a bowler's place says nothing of the next, nor do two if he is one of the last three; a batter's does."""
        self.assertEqual(orders.counted([10, 10, 4, 10, 4, 4, 5, 10]).tolist(), [True, True, False, True, False, False, True, True])
        self.assertEqual(orders.counted([8, 8, 3, 4, 8]).tolist(), [True, True, False, True, True])
        self.assertEqual(orders.counted([6, 6, 1, 6]).tolist(), [True] * 4)
        self.assertEqual(orders.counted([9, 7, 6.5]).tolist(), [True] * 3)            # two or three up from there: he is coming up the order
        rows = [(f"m{i}", f"2020-0{i}-01", 1, "X", p, k) for i, side in enumerate(("abcdz", "abcdz", "zabcd", "abcdz"), 1) for k, p in enumerate(side, 6)]
        f = pd.DataFrame(rows, columns=["match_id", "date", "inn", "bat_team", "batter", "bat_pos"]).assign(date=lambda x: pd.to_datetime(x["date"]))
        s, day = orders.Slots(f), lambda m: pd.Timestamp(f"2020-0{m}-01")
        self.assertEqual([s.place("X", "z", day(m)) for m in (2, 3, 4, 5)], [10.0] * 4)
        self.assertEqual(s.loose("X", "z", day(4)), orders.looseness([10, 10]))
        self.assertEqual(s.order("X", day(4), list("abcdz"))[-1], "z")

    def test_the_latest_innings_count_most(self):
        """A man who has moved from six to two is third in the order after one match and second after the next."""
        rows = [(f"m{i}", f"2020-0{i}-01", 1, "X", p, k) for i in range(1, 9) for k, p in enumerate("abcdef" if i < 7 else "afbcde", 1)]
        f = pd.DataFrame(rows, columns=["match_id", "date", "inn", "bat_team", "batter", "bat_pos"]).assign(date=lambda x: pd.to_datetime(x["date"]))
        s = orders.Slots(f)
        self.assertEqual(["".join(s.order("X", pd.Timestamp(f"2020-0{m}-01"), list("fedcba"))) for m in (7, 8, 9)], ["abcdef", "abfcde", "afbcde"])
        self.assertAlmostEqual(orders.recent_means([6, 6, 2], 1.0)[-1], (2 + 6 / 2 + 6 / 4) / 1.75)
        self.assertAlmostEqual(orders.recent_means([6, 2], 1.0, 0.25, np.inf)[-1], 0.75 * (2 + 3) / 1.5 + 0.25 * 4)

    def test_how_settled_a_place_is(self):
        """A man always at three is settled; one who has just moved is less so, and one who went up and down least of all. Later matches say nothing."""
        half, few, usual = orders.LOOSE
        self.assertEqual(orders.looseness([]), usual)
        self.assertAlmostEqual(orders.looseness([3, 5]), np.sqrt((1.0 * 2 ** 2 * (q := 0.5 ** (1 / half)) / (1 + q) + few * usual ** 2) / (1 + q + few)))      # w1 w2 / (w1 + w2) (5 - 3)^2
        steady, moved, loose = (orders.looseness(x) for x in ([3] * 12, [3] * 11 + [6], [3, 6] * 6))
        self.assertTrue(steady < moved < loose < usual)
        rows = [(f"m{i}", f"2020-0{i}-01", 1, "X", p, k) for i in range(1, 7) for k, p in enumerate("ab" if i < 5 else "ba", 1)]
        f = pd.DataFrame(rows, columns=["match_id", "date", "inn", "bat_team", "batter", "bat_pos"]).assign(date=lambda x: pd.to_datetime(x["date"]))
        s = orders.Slots(f)
        self.assertEqual([s.loose("X", "a", pd.Timestamp(f"2020-0{m}-01")) for m in (1, 5, 6)], [orders.looseness(x) for x in ([], [1] * 4, [1] * 4 + [2])])
        self.assertEqual(s.loose("X", "nobody", pd.Timestamp("2020-06-01")), usual)

    def test_men_who_share_a_usual_place_are_not_put_in_the_order_of_the_match(self):
        """b and c have both batted at two last, but c once went in at three: b is first, however the match lists them."""
        rows = [("m1", "2020-01-01", p, k) for k, p in enumerate("abc", 1)] + [(f"n{i}", f"2020-02-0{i}", p, k) for i in range(1, 5) for k, p in enumerate("acd", 1)]
        rows += [("o", "2020-03-01", p, k) for k, p in enumerate("abd", 1)]
        f = pd.DataFrame(rows, columns=["match_id", "date", "batter", "bat_pos"]).assign(date=lambda x: pd.to_datetime(x["date"]), inn=1, bat_team="X")
        s = orders.Slots(f, (1e-3,))
        self.assertEqual([s.place("X", p, pd.Timestamp("2020-04-01")) for p in "bc"], [2.0, 2.0])
        self.assertEqual({"".join(s.order("X", pd.Timestamp("2020-04-01"), list(q))) for q in ("abc", "acb", "cba")}, {"abc"})
        f = pd.DataFrame([(m, d, p, k) for m, d, xi in (("m1", "2020-01-01", "abc"), ("m2", "2020-02-01", "abd")) for k, p in enumerate(xi, 1)], columns=["match_id", "date", "batter", "bat_pos"])
        s = orders.Slots(f.assign(date=pd.to_datetime(f["date"]), inn=1, bat_team="X"))      # c and d have the same record: by their names
        self.assertEqual({"".join(s.order("X", pd.Timestamp("2020-04-01"), list(q))) for q in ("abcd", "abdc", "dcba")}, {"abcd"})

    def test_who_batted_in_the_order_they_came_in(self):
        f = pd.DataFrame([("m", 2, "X", "c", 1), ("m", 1, "X", "b", 2), ("m", 1, "X", "a", 1), ("m", 2, "X", "a", 2)],
                         columns=["match_id", "inn", "bat_team", "batter", "bat_pos"]).sort_values(["inn", "bat_pos"])
        self.assertEqual(orders.order_seen(f), {("m", "X"): ["a", "b", "c"]})


if __name__ == "__main__":
    unittest.main()
