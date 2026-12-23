"""Repairs that came out of the fresh reviews of 22 December 2026 (reports/cricket-fresh-eyes-2026-12-22.md): nothing a match shows is
used to price it, and the marks the frames now carry."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl import config, elo_blend, prep
from models.intl.backtest import folds, margin_rating, simulate
from models.ipl.ingest import canon_venue

try:
    import pyarrow  # noqa: F401
except ImportError:                                       # not installed on every runner
    pyarrow = None


# %% made-up results
def results(n=12):
    """n Tests between India, England and New Zealand, a month apart, each over five days."""
    teams = [("India", "England", "India"), ("England", "New Zealand", "England"), ("New Zealand", "India", "New Zealand")]
    d = pd.DataFrame([teams[i % 3] for i in range(n)], columns=["A", "B", "country"])
    day = pd.Timestamp("2019-01-01") + pd.to_timedelta(30 * np.arange(n), "D")
    return d.assign(match_id=[str(i) for i in range(n)], date=day, last_date=day + pd.Timedelta(days=4), home=d["A"],
                    sA=np.resize([1.0, 0.0, 0.5, 1.0], n), runsA=np.resize([400.0, 500, 350], n), runsB=np.resize([300.0, 550, 350], n),
                    wktsA=15.0, wktsB=np.resize([20.0, 12, 20], n))


class HistoriesNeverLookAhead(unittest.TestCase):
    def check(self, before, after):
        """before(m): what is known ahead of each match; after(m): what is known at the end."""
        m = results()
        full = before(m)
        for k in (1, 5, 11):
            changed = m.copy()
            changed.loc[k:, ["sA", "runsA"]] = [0.0, 100.0]         # match k and all after it end differently
            np.testing.assert_allclose(before(changed)[:k + 1], full[:k + 1])
        self.assertFalse(np.allclose(before(changed.assign(sA=0.0, runsA=100.0))[1:], full[1:]))
        self.assertNotEqual(after(m), after(m.iloc[:-1]))

    def test_elo(self):
        s = elo_blend.SETTINGS["test"]
        self.check(lambda m: np.column_stack(elo_blend.history(m, **s)), lambda m: elo_blend.ratings(m, **s))

    def test_margin_rating(self):
        self.check(margin_rating.history, margin_rating.ratings)

    def test_an_unfinished_match_counts_for_nothing(self):
        m = results(2)
        m.loc[1, "date"] = m.loc[0, "last_date"]                    # the second starts on the first one's last day
        s = elo_blend.SETTINGS["test"]
        self.assertEqual(elo_blend.history(m, **s)[0][1], 1500.0)
        first = margin_rating.edge(m.loc[1, "A"], m.loc[1, "B"], m.loc[1, "country"])
        self.assertAlmostEqual(margin_rating.history(m)[1], first)


class MarginRating(unittest.TestCase):
    def test_edges(self):
        e, h, c = margin_rating.edge, margin_rating.HOST, margin_rating.CONDITIONS
        self.assertAlmostEqual(e("India", "England", "India"), h + c)
        self.assertAlmostEqual(e("England", "India", "England"), h + c)
        self.assertAlmostEqual(e("England", "Australia", "England"), h)
        self.assertAlmostEqual(e("England", "Pakistan", "United Arab Emirates"), -c)
        self.assertAlmostEqual(e("India", "England", "India"), -e("England", "India", "India"))

    def test_margin_is_shrunk_towards_level(self):
        m = results(1)
        raw = np.log((400 / 15) / (300 / 20))
        self.assertTrue(0 < margin_rating.margin(m)[0] < raw)


# %% the backtest's plans and folds
class Before(unittest.TestCase):
    def test_a_side_with_no_earlier_test_has_no_plan(self):
        t = pd.DataFrame({"match_id": ["m1"], "side": ["X"], "player": ["p"], "date": [pd.Timestamp("2020-01-01")]})
        old = simulate.bowling_plans.weights
        simulate.bowling_plans.weights = lambda d, f=None: np.array([[0.3, 0.2, 0.1]])
        try:
            b = simulate.Before(table=t)
        finally:
            simulate.bowling_plans.weights = old
        self.assertEqual(b.shares("m1", "X", ["q", "p"]), {"p": [0.3, 0.2, 0.1]})
        self.assertEqual(b.shares("m1", "Y", ["p"]), {})
        self.assertEqual(b.shares("m2", "X", ["p"]), {})

    def test_batting_orders_come_from_earlier_matches(self):
        """A man's place is the mean of his earlier first innings for that side; the match itself says nothing but where a newcomer bats."""
        rows = [("m1", "2020-01-01", 1, "X", p, k) for k, p in enumerate("abcd", 1)] + [("m1", "2020-01-01", 3, "X", p, k) for k, p in enumerate("dcba", 1)]
        rows += [("m2", "2020-02-01", 2, "X", p, k) for k, p in enumerate("bacd", 1)] + [("m2", "2020-02-01", 1, "Y", "a", 9)]
        rows += [("m3", "2020-03-01", 1, "X", p, k) for k, p in enumerate("dnbac", 1)]
        f = pd.DataFrame(rows, columns=["match_id", "date", "inn", "bat_team", "batter", "bat_pos"]).assign(date=lambda x: pd.to_datetime(x["date"]))
        s = simulate.Slots(f)
        day = lambda m: pd.Timestamp(f"2020-0{m}-01")
        self.assertEqual([s.place("X", "a", day(m)) for m in (1, 2, 3)], [None, 1.0, 1.5])
        self.assertEqual((s.place("X", "a", day(4)), s.place("X", "n", day(3)), s.place("Y", "a", day(3))), ((1 + 2 + 4) / 3, None, 9.0))
        self.assertEqual("".join(s.order("X", day(3), list("dnbac"))), "banc" + "d")
        self.assertEqual("".join(s.order("X", day(1), list("cab"))), "cab")          # nobody has batted yet

    def test_unknown_plans_are_refused(self):
        with self.assertRaises(ValueError):
            simulate.simulate_fold("baseline", "h2023a", plans="tomorrow")


class TuningFolds(unittest.TestCase):
    def test_they_end_before_the_first_scored_match(self):
        last = max(folds.window(f)[1] for f in folds.TUNE)
        self.assertEqual(last, min(pd.Timestamp(c) for c in folds.CUTS.values()))
        self.assertFalse(set(folds.TUNE) & set(folds.CUTS))
        self.assertEqual(folds.window("y2016"), (pd.Timestamp("2016-01-01"), pd.Timestamp("2017-01-01")))
        self.assertEqual(folds.window("h2019a")[1], pd.Timestamp("2019-07-01"))

    @unittest.skipIf(pyarrow is None, "pyarrow not installed")
    def test_a_fold_reads_the_overs_of_its_own_matches(self):
        """Replacing the overs table with one from the fold's matches moves the columns that rest on it, and nothing else."""
        n = 60
        m = pd.DataFrame({"match_id": [str(i) for i in range(n)], "m_legal": 6 * (300.0 + np.arange(n)), "result": ["win", "draw"] * (n // 2),
                          "country": "England", "date": pd.Timestamp("2015-01-01")})
        f = pd.DataFrame({"match_id": ["3", "4"], "m_legal_before": [0, 1200], "target": [200.0, 300.0], "score_before": [0, 100], "inn": [1, 4],
                          "avail": np.float32(1), "rem_ov": np.float32(1), "rr4_b": np.int8(0), "batter": ["a", "b"]})
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            m.to_parquet(t / "matches.parquet")
            f.to_parquet(t / "frame.parquet")
            (t / "prep.json").write_text(json.dumps({"clf_acc": 0.9, "avail_q": {"_pooled": [1.0]}}))
            folds.own_overs(t)
            side, g = json.loads((t / "prep.json").read_text()), pd.read_parquet(t / "frame.parquet")
        self.assertEqual(side["avail_q"], json.loads(json.dumps(prep.overs_available(m))))
        self.assertEqual(side["clf_acc"], 0.9)
        self.assertEqual(g["batter"].tolist(), ["a", "b"])
        self.assertAlmostEqual(float(g["avail"][0]), 303.0)          # a draw had room for what it used
        self.assertGreater(float(g["avail"][1]), 304.0)              # a match won had room for more
        self.assertAlmostEqual(float(g["rem_ov"][1]), float(g["avail"][1]) - 200.0, places=3)


# %% marks in the frames
class Marks(unittest.TestCase):
    def test_free_hits(self):
        """The ball after a no-ball is free, and stays so through wides and further no-balls, never into another innings."""
        b = pd.DataFrame({"cls": ["noball", "wide", "r1", "r0", "noball", "noball", "r4", "r0", "noball", "r0"], "match_id": "m",
                          "inn": [1] * 9 + [2], "date": pd.Timestamp("2020-01-01")})
        self.assertEqual(prep.free_hits(b).tolist(), [False, True, True, False, False, True, True, False, False, False])
        self.assertFalse(prep.free_hits(b.assign(date=pd.Timestamp("2006-01-01"))).any())

    def test_the_men_in_and_the_last_wicket(self):
        """Two innings: a wicket, a wide straight after it, a partner who never faces a ball."""
        i = config.ROLES_BAT.index
        b = pd.DataFrame([(1, 0, "a", "b", "r0", 0), (1, 0, "a", "b", "wicket", 0), (1, 0, "c", "b", "wide", 1), (1, 0, "c", "b", "r1", 1),
                          (1, 1, "c", "b", "r0", 1), (1, 1, "c", "b", "runout", 1), (1, 1, "c", "x", "r0", 2), (2, 0, "p", "q", "noball", 0), (2, 0, "p", "q", "r0", 0)],
                         columns=["inn", "over", "batter", "non_striker", "cls", "wkts_before"]).assign(match_id="m", role_bat_row=np.int8(i("open")))
        b.loc[b["batter"].eq("c"), "role_bat_row"] = i("top")
        b["legal"] = ~b["cls"].isin(["wide", "noball"])
        c = prep.crease(b)
        self.assertEqual(c["since_w"].tolist(), [-1, -1, 0, 1, 2, 3, 0, -1, -1])
        self.assertEqual(c["over_had"].tolist(), [0, 1, 2, 2, 0, 1, 2, 0, 0])
        self.assertEqual(c["role_ns_row"].tolist()[6], i("top"))                 # next in after two wickets: number four
        self.assertEqual(c["role_ns_row"].tolist()[:2], [i("open")] * 2)         # b never faced either: number two
        swapped = pd.concat([b, b.iloc[[3]].assign(batter="b", non_striker="c")], ignore_index=True)
        self.assertEqual(prep.crease(swapped)["role_ns_row"].tolist()[-1], i("top"))      # a man who has faced has his own role


class Grounds(unittest.TestCase):
    def test_one_ground_has_one_name(self):
        same = [(("National Stadium", "Karachi"), ("National Bank Cricket Arena", "Karachi")),
                (("Westpac Stadium", "Wellington"), ("Sky Stadium", "Wellington"), ("Hnry Stadium", "Wellington")),
                (("Senwes Park", "Potchefstroom"), ("JB Marks Oval, Potchefstroom", "Potchefstroom"), ("North West Cricket Stadium", "Potchefstroom")),
                (("Zahur Ahmed Chowdhury Stadium, Chattogram", "Chattogram"), ("Bir Sreshtho Flight Lieutenant Matiur Rahman Stadium, Chattogram", ""),
                 ("Bir Shrestha Shahid Ruhul Amin Stadium", "")),
                (("Saurashtra Cricket Association Stadium", "Rajkot"), ("Niranjan Shah Stadium, Rajkot", "Rajkot"))]
        for names in same:
            self.assertEqual(len({canon_venue(*n) for n in names}), 1, names)

    def test_four_nehru_stadiums(self):
        self.assertEqual(len({canon_venue("Nehru Stadium", c) for c in ("Guwahati", "Kochi", "Margao", "Pune")}), 4)
        self.assertNotEqual(canon_venue("Basin Reserve", "Wellington"), canon_venue("Westpac Stadium", "Wellington"))


if __name__ == "__main__":
    unittest.main()
