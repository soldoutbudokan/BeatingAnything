"""IPL closing-odds file: keying to Cricsheet, the margin filter and the comparison with captured prices."""
import unittest

import numpy as np
import pandas as pd

from models.ipl.market import closing_file as cf


def cricsheet():
    return pd.DataFrame([
        dict(match_id="1", date="2015-04-10", team1="Kings XI Punjab", team2="Mumbai Indians", winner="Mumbai Indians"),
        dict(match_id="2", date="2015-04-12", team1="Mumbai Indians", team2="Kings XI Punjab", winner="Kings XI Punjab"),
        dict(match_id="3", date="2015-04-12", team1="Delhi Daredevils", team2="Chennai Super Kings", winner=None),
        dict(match_id="4", date="2026-04-01", team1="Punjab Kings", team2="Delhi Capitals", winner="Delhi Capitals"),
    ])


class Key(unittest.TestCase):
    def test_nearest_match_of_the_same_sides_each_used_once(self):
        odds = pd.DataFrame([
            dict(date="2015-04-11", team1="Mumbai Indians", team2="Punjab", odds1=1.8, odds2=2.1),
            dict(date="2015-04-11", team1="Punjab", team2="Mumbai Indians", odds1=2.0, odds2=1.9),
            dict(date="2015-04-20", team1="Mumbai Indians", team2="Punjab", odds1=1.8, odds2=2.1),   # too far
            dict(date=None, team1="Mumbai Indians", team2="Punjab", odds1=1.8, odds2=2.1)])          # undated
        k, dated = cf.key(odds, cricsheet())
        self.assertEqual(len(dated), 3)
        self.assertEqual(k["match_id"].tolist(), ["1", "2"])   # two matches a day away: the first row takes the earlier
        self.assertEqual(dated["keyed"].tolist(), [True, True, False])
        self.assertEqual(k.loc[0, "winner"], "Mumbai Indians")
        self.assertEqual(k.loc[1, "winner"], "Punjab Kings")      # Cricsheet's old name is canonical too
        i1, i2 = 1 / 1.8, 1 / 2.1
        self.assertAlmostEqual(k.loc[0, "p1"], i1 / (i1 + i2))
        self.assertAlmostEqual(k.loc[0, "margin"], i1 + i2 - 1)

    def test_bad_margin_and_no_winner_are_left_out(self):
        odds = pd.DataFrame([
            dict(date="2015-04-12", team1="Delhi Daredevils", team2="Chennai Super Kings", odds1=1.9, odds2=1.9),  # no winner
            dict(date="2026-04-01", team1="Punjab Kings", team2="Delhi Capitals", odds1=1.2, odds2=1.3),            # margin 60%
            dict(date="2015-04-10", team1="Kings XI Punjab", team2="Mumbai Indians", odds1=2.2, odds2=1.7)])
        k, _ = cf.key(odds, cricsheet())
        self.assertEqual(len(k), 3)
        self.assertEqual(cf.usable(k)["match_id"].tolist(), ["1"])


class Score(unittest.TestCase):
    def test_log_loss_and_favourite(self):
        k = pd.DataFrame(dict(t1=["A", "A", "A", "A"], t2="B", winner=["A", "A", "B", "A"], p1=[0.6, 0.7, 0.6, 0.4],
                              cs_date=pd.to_datetime(["2012-04-01", "2012-04-02", "2016-04-01", "2016-04-02"])))
        s = cf.score(k, eras=((2010, 2014), (2015, 2019)), n_boot=200).set_index("seasons")
        y = np.array([1, 1, 0, 1.0])
        ll = -(y * np.log(k["p1"]) + (1 - y) * np.log(1 - k["p1"]))
        self.assertAlmostEqual(s.loc["all", "log_loss"], ll.mean())
        self.assertAlmostEqual(s.loc["all", "minus_coin"], ll.mean() - np.log(2))
        self.assertEqual(s.loc["2010-2014", "matches"], 2)
        self.assertAlmostEqual(s.loc["all", "favourite_priced"], np.mean([0.6, 0.7, 0.6, 0.6]))
        self.assertAlmostEqual(s.loc["all", "favourite_won"], 0.5)   # B was favourite in the last and lost


class AgainstCaptured(unittest.TestCase):
    def test_same_sides_on_the_india_date(self):
        k = pd.DataFrame(dict(d=pd.to_datetime(["2026-04-01"]), t1=["Punjab Kings"], t2=["Delhi Capitals"], p1=[0.55]))
        p = pd.DataFrame([
            dict(source="pinnacle", state="post_toss", team="Punjab Kings", opponent="Delhi Capitals",
                 start="2026-03-31 20:00:00+00:00", price=0.52),    # 01:30 on 1 April in India
            dict(source="pinnacle", state="post_toss", team="Delhi Capitals", opponent="Punjab Kings",
                 start="2026-03-31 20:00:00+00:00", price=0.48),
            dict(source="betfair", state="post_toss", team="Punjab Kings", opponent="Delhi Capitals",
                 start="2026-03-30 14:00:00+00:00", price=0.40)])   # another day
        c = cf.against_captured(k, p)
        self.assertEqual(c[["source", "state", "matches"]].values.tolist(), [["pinnacle", "post_toss", 1]])
        self.assertAlmostEqual(c["median_abs"].iloc[0], 0.03)


if __name__ == "__main__":
    unittest.main()
