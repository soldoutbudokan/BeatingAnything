"""Records outside the format (models/intl/records.py): what a match says of each man, and what was known of him at a date."""
import unittest

import numpy as np
import pandas as pd

from models.intl import records

try:
    from models.intl.config import FORMATS
    from models.intl.fit import known_at
except ImportError:   # numba is not installed everywhere
    known_at = None


# %% a made-up match and archive
def ball(batter, bowler, runs=0, other="z", extras=None, wicket=None):
    x = {"batter": batter, "bowler": bowler, "non_striker": other, "runs": {"batter": runs, "extras": sum((extras or {}).values()),
                                                                            "total": runs + sum((extras or {}).values())}}
    if extras:
        x["extras"] = extras
    if wicket:
        x["wickets"] = [{"player_out": wicket[0], "kind": wicket[1]}]
    return x


def match():
    """One T20 innings: an over in the powerplay and one at the death."""
    one = [ball("a", "v", 4), ball("a", "v", 0, extras={"wides": 1}), ball("a", "v", 0, extras={"legbyes": 2}), ball("a", "v", 1),
           ball("z", "v", 0, "a", wicket=("z", "bowled")), ball("b", "v", 0, "a", wicket=("a", "run out"))]
    two = [ball("b", "w", 6, "c"), ball("b", "w", 0, "c", wicket=("b", "retired hurt")), ball("c", "w", 0, "d")]
    return {"innings": [{"team": "X", "overs": [{"over": 0, "deliveries": one}, {"over": 19, "deliveries": two}]},
                        {"team": "Y", "super_over": True, "overs": [{"over": 0, "deliveries": [ball("v", "a", 6)]}]}]}


def archive():
    """Man p scores at twice the match rate in 2016 and at half of it in 2018, over 1,000 balls each; q is an ordinary player before
    2015, so that the rates exist."""
    rows = [("q", 1000, 800.0, 20.0, 800.0, 20.0, "2014-06-01"), ("p", 1000, 1600.0, 10.0, 800.0, 20.0, "2016-06-01"),
            ("p", 1000, 400.0, 40.0, 800.0, 20.0, "2018-06-01")]
    d = pd.DataFrame(rows, columns=["p", "n", "r", "o", "xr", "xo", "last"]).assign(match_id=["1", "2", "3"])
    d["last"] = pd.to_datetime(d["last"])
    return pd.concat([d.assign(family=f, side=s) for f in ("FC", "LA", "T20", "ODI", "TEST") for s in ("bat", "bowl")], ignore_index=True)


# %% tests
class OneMatch(unittest.TestCase):
    def setUp(self):
        self.r = records.match_records(match(), "T20").set_index(["side", "p"])

    def test_balls_runs_and_dismissals(self):
        bat, bowl = self.r.loc["bat"], self.r.loc["bowl"]
        self.assertEqual(bat.loc["a", ["n", "r"]].tolist(), [3, 5])             # the wide is not a ball faced, leg byes are not his runs
        self.assertEqual(bat["o"].to_dict(), {"a": 0, "b": 0, "c": 0, "z": 1})  # run out off another man's ball and retired hurt: not counted
        self.assertEqual(bowl.loc["v", ["n", "r", "o"]].tolist(), [5, 6, 1])    # the wide counts against him; the run out is not his
        self.assertNotIn("a", bowl.index)                                       # the super over is left out

    def test_where_he_went_in(self):
        """In his side's first innings, whether he faced a ball or not; nothing for one who did not go in."""
        inns = lambda team, *balls: {"team": team, "overs": [{"over": 0, "deliveries": [ball(a, w, 0, b) for a, b, w in balls]}]}
        d = {"innings": [inns("X", ("a", "b", "v"), ("a", "c", "v")), inns("Y", ("v", "w", "a")), inns("X", ("c", "d", "w"), ("d", "c", "w"))]}
        r = records.match_records(d, "FC").set_index(["side", "p"])["place"]
        self.assertEqual(r.dropna().to_dict(), {("bat", "a"): 1, ("bat", "c"): 3, ("bat", "v"): 1, ("bowl", "a"): 1, ("bowl", "v"): 1, ("bowl", "w"): 2})
        self.assertTrue(np.isnan(r["bat", "d"]))                                      # only in the second innings

    def test_an_average_man_makes_what_the_match_gave(self):
        t = self.r.groupby(level="side")[["r", "xr", "o", "xo"]].sum()
        np.testing.assert_allclose(t["xr"], t["r"])
        np.testing.assert_allclose(t["xo"], t["o"])
        self.assertAlmostEqual(float(self.r.loc[("bat", "a"), "xr"]), 3 * 5 / 5)   # three balls at the powerplay's rate, not the innings'


class AtADate(unittest.TestCase):
    def setUp(self):
        self.r = archive()
        self.at = lambda side, day: {k: float(v[0]) for k, v in records.before(self.r, "test", side, ["p"], [day]).items()}

    def test_only_matches_that_had_ended_count(self):
        self.assertEqual(self.at("bat", "2016-06-01")["b_FC_n"], 0)
        self.assertEqual((self.at("bat", "2016-06-01")["b_FC_a"], self.at("bat", "2016-06-01")["b_FC_o"]), (0.0, 0.0))
        self.assertEqual(self.at("bat", "2016-06-02")["b_FC_n"], 2)
        changed = self.r.assign(r=np.where(self.r["last"] >= "2018-06-01", 9999.0, self.r["r"]))
        self.assertEqual(self.at("bat", "2018-06-01"), {k: float(v[0]) for k, v in records.before(changed, "test", "bat", ["p"], ["2018-06-01"]).items()})

    def test_a_record_starts_from_ordinary_play(self):
        k = records.PULL["FC"]
        self.assertAlmostEqual(self.at("bowl", "2016-06-02")["w_FC_a"], np.log((1600 + 0.8 * k) / (800 + 0.8 * k)), 4)
        self.assertAlmostEqual(self.at("bowl", "2016-06-02")["w_FC_o"], np.log((10 + 0.02 * k) / (20 + 0.02 * k)), 4)

    def test_only_a_batters_runs_fade(self):
        now = "2018-06-02"
        self.assertAlmostEqual(self.at("bat", now)["b_FC_a"], 0.0, 3)            # half the good 2016 is gone: it just balances 2018
        k = 0.8 * records.PULL["FC"]
        self.assertAlmostEqual(self.at("bowl", now)["w_FC_a"], np.log((2000 + k) / (1600 + k)), 4)   # both years count alike
        self.assertAlmostEqual(self.at("bat", now)["b_FC_o"], self.at("bowl", now)["w_FC_o"], 5)
        self.assertLess(abs(self.at("bat", "2038-06-02")["b_FC_a"]), 1e-3)       # twenty years on nothing is left of it

    def test_the_other_format_is_a_source_and_the_own_one_is_not(self):
        self.assertIn("b_ODI_a", self.at("bat", "2016-06-02"))
        self.assertNotIn("b_TEST_a", self.at("bat", "2016-06-02"))
        self.assertIn("w_TEST_a", records.before(self.r, "odi", "bowl", ["p"], ["2016-06-02"]))

    def test_one_record_a_man_on_all_his_deliveries(self):
        d = pd.DataFrame({"batter": ["p", "q", "p"], "bowler": ["q", "p", "x"], "date": pd.to_datetime(["2010-01-01", "2012-01-01", "2017-01-01"])})
        f = records.frozen(d, self.r, "test", "2017-01-01")
        self.assertEqual(f["b_FC_a"][0], f["b_FC_a"][2])                         # his 2010 delivery too
        self.assertGreater(f["b_FC_a"][0], 0.2)
        self.assertEqual(f["w_FC_n"][2], 0)                                      # nobody knows x
        self.assertEqual(records.as_of(self.r), pd.Timestamp("2018-06-02"))
        self.assertAlmostEqual(records.frozen(d, self.r, "test")["b_FC_a"][0], 0.0, 3)   # by default as things stand now


@unittest.skipIf(known_at is None, "numba / scipy not installed")
class InTheFit(unittest.TestCase):
    def test_a_fit_without_the_term_reads_no_records(self):
        f = pd.DataFrame({"batter": ["p"]})
        self.assertIs(known_at(f, FORMATS["test"], {"bat": 1.0}, "2017-01-01"), f)


if __name__ == "__main__":
    unittest.main()
