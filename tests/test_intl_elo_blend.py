"""Optional Elo blend for the published Test projections: same ratings and same blend as the backtest."""
import math
import os
import unittest
from unittest import mock

import numpy as np
import pandas as pd

from models.intl import elo_blend as eb

try:
    from models.intl.backtest import blend as bt_blend
    from models.intl.backtest import elo as bt_elo
except ImportError:   # the backtest needs the model dependencies
    bt_elo = None


def results():
    rows = [("1", "2020-01-02", "India", "England", "India", 1.0), ("2", "2020-01-20", "England", "India", "England", 0.5),
            ("3", "2020-12-26", "Australia", "India", "Australia", 0.0), ("4", "2021-01-07", "Australia", "India", None, 1.0),
            ("5", "2021-02-05", "Bangladesh", "England", "Bangladesh", 0.0)]
    m = pd.DataFrame(rows, columns=["match_id", "date", "A", "B", "home", "sA"])
    m["date"] = pd.to_datetime(m["date"])
    m["last_date"] = m["date"] + pd.Timedelta(days=4)
    m.loc[0, "last_date"] = m.loc[1, "date"] + pd.Timedelta(days=30)   # a result that became known late
    return m


@unittest.skipIf(bt_elo is None, "model dependencies not installed")
class Ratings(unittest.TestCase):
    def test_same_ratings_as_the_backtest_once_every_result_is_known(self):
        m = results()
        for decay in (0.0, 0.1):
            pad = pd.DataFrame([dict(match_id="9", date=pd.Timestamp("2030-01-01"), A="X", B="Y", home=None, sA=0.5,
                                     last_date=pd.Timestamp("2030-01-05"))])
            _, R = bt_elo.run(pd.concat([m, pad], ignore_index=True), 28.0, 120.0, decay, strict=True)
            got = eb.ratings(m, 28.0, 120.0, decay)
            for t in ("India", "England", "Australia", "Bangladesh"):
                self.assertAlmostEqual(got[t], R[t], places=9)

    def test_catching_up_ends_where_a_new_export_would(self):
        """The ratings after two matches and the three later results from the fixtures feed, against the ratings of all five."""
        t = eb.SETTINGS["test"]
        m = results().sort_values("last_date").reset_index(drop=True)
        first = {"Australia": 1500.0, "Bangladesh": 1250.0}                                  # not met yet
        doc = {"K": t["K"], "H": t["H"], "as_of": "2020-01-20", "ratings": {**first, **eb.ratings(m.iloc[:2], **t)}}
        games = [dict(id=r.match_id, date=str(r.date.date()), A=r.A, B=r.B, home="A" if r.home == r.A else None, sA=r.sA) for r in m.iloc[2:].itertuples()]
        none = dict(id="8", date="2021-03-01", A="India", B="England", home=None, sA=None)     # no result
        got, want = eb.catch_up(doc, games + [none]), eb.ratings(m, **t)
        self.assertEqual(set(got["ratings"]), set(want))
        for s, r in want.items():
            self.assertAlmostEqual(got["ratings"][s], r, delta=0.03, msg=s)                    # the feed's ratings are rounded each time
        self.assertEqual((got["as_of"], got["since"]), ("2021-02-05", games))
        self.assertEqual(doc["ratings"]["Australia"], 1500.0)                                  # the file's own content stays

    def test_catching_up_with_a_side_that_has_no_rating(self):
        game = [dict(id="1", date="2026-12-20", A="Nepal", B="Kuwait", home="A", sA=1.0)]
        odi = {"K": 20.0, "H": 80.0, "as_of": "2026-12-19", "ratings": {"Nepal": 830.0}, "other": 750.0}
        x = 1 / (1 + 10 ** (-(830 + 80 - 750) / 400))
        self.assertEqual(eb.catch_up(odi, game)["ratings"], {"Nepal": round(830 + 20 * (1 - x), 2), "Kuwait": round(750 - 20 * (1 - x), 2)})
        away = [dict(id="2", date="2026-12-21", A="Nepal", B="Afghanistan", home=None, sA=0.0)]      # no ball-by-ball data, but no newcomer
        self.assertAlmostEqual(sum(eb.catch_up(odi, away)["ratings"].values()), 830.0 + eb.START["Afghanistan"], places=1)
        test = {k: v for k, v in odi.items() if k != "other"}                                 # Tests: every side has one
        self.assertEqual(eb.catch_up(test, game)["ratings"], {"Nepal": 830.0})

    def test_blend_matches_the_backtest_blend(self):
        proj = {"p_A": 0.45, "p_B": 0.35, "p_draw": 0.2}
        elo = {"H": 120.0, "ratings": {"India": 1600.0, "England": 1550.0}, "as_of": "2026-11-27"}
        eb.apply(proj, "India", "England", "A", elo, 0.5)
        e = 1 / (1 + 10 ** (-(1600 + 120 - 1550) / 400))
        t = float(bt_blend.two(np.array([0.45 / 0.8]), np.array([e]), 0.5)[0])
        self.assertAlmostEqual(proj["p_A"], 0.8 * t)
        self.assertAlmostEqual(proj["p_B"], 0.8 * (1 - t))


class Current(unittest.TestCase):
    def test_the_dates_decide_not_the_file_times(self):
        """A checkout makes the tracked elo.json newer than the data; it is stale all the same."""
        m = pd.DataFrame({"date": pd.to_datetime(["2026-11-27", "2026-12-09"])})
        with mock.patch.object(eb.pd, "read_parquet", return_value=m):
            for key, other in (("test", "odi"), ("odi", "test")):
                own = {k: eb.SETTINGS[key][k] for k in ("K", "H", "decay")}
                now = dict(own, as_of="2026-12-09", counted=["1"])
                for doc, want in ((now, True), (dict(now, as_of="2026-11-27"), False), (dict(now, K=eb.SETTINGS[other]["K"]), False),
                                  (dict(own, as_of="2026-12-09"), False), (None, False)):       # an older export does not say what it counts
                    with mock.patch.object(eb, "load", return_value=doc):
                        self.assertIs(eb.is_current(key), want)


@unittest.skipIf(bt_elo is None, "model dependencies not installed")
class OdiRatings(unittest.TestCase):
    def test_same_ratings_as_the_odi_backtest(self):
        from models.intl.backtest import odi
        m = results()
        m.loc[4, "A"] = m.loc[4, "home"] = "Nepal"
        s = eb.SETTINGS["odi"]
        pad = pd.DataFrame([dict(match_id="9", date=pd.Timestamp("2030-01-01"), A="X", B="Y", home=None, sA=0.5, last_date=pd.Timestamp("2030-01-05"))])
        x = pd.concat([m, pad], ignore_index=True)
        _, R = bt_elo.run(x, s["K"], s["H"], s["decay"], start=odi.first_ratings(x, s["other"]))
        got = eb.ratings(m, **s)
        self.assertLess(got["Nepal"], 800)
        for side in ("India", "England", "Australia", "Nepal"):
            self.assertAlmostEqual(got[side], R[side], places=9)
        import json                                                 # and the settings are the ones both runs were tuned to
        from models.intl.config import ROOT
        for f in ("results.json", "results_2019_2022.json"):
            e = json.loads((ROOT / "data/backtest/odi" / f).read_text())["elo"]
            self.assertEqual({"K": e["K"], "H": e["H"], "decay": e["decay"], "other": e["assoc"]}, s)


class Blend(unittest.TestCase):
    elo = {"H": 120.0, "ratings": {"India": 1600.0, "England": 1500.0}, "as_of": "2026-11-27"}

    def test_off_by_default(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual((eb.weight(), eb.weight("odi")), (0.0, 0.0))
        for key, other in (("test", "odi"), ("odi", "test")):       # each format has its own switch
            with mock.patch.dict(os.environ, {eb.ENV[key]: "0.5"}, clear=True):
                self.assertEqual((eb.weight(key), eb.weight(other)), (0.5, 0.0))
            with mock.patch.dict(os.environ, {eb.ENV[key]: "2"}), self.assertRaises(ValueError):
                eb.weight(key)

    def test_odis_only_with_an_associate(self):
        self.assertTrue(eb.applies("test", "India", "England"))
        self.assertFalse(eb.applies("odi", "India", "England"))
        self.assertTrue(eb.applies("odi", "India", "Nepal") and eb.applies("odi", "Oman", "India") and eb.applies("odi", "Oman", "Nepal"))

    def test_a_side_new_to_odis_starts_where_the_backtest_put_it(self):
        self.assertIsNone(eb.elo_p(self.elo, "Italy", "England", None))
        e = eb.elo_p(dict(self.elo, other=750.0), "Italy", "England", "A")
        self.assertAlmostEqual(e, 1 / (1 + 10 ** (-(750 + 120 - 1500) / 400)))

    def test_weight_zero_or_unrated_side_changes_nothing(self):
        for a, w in (("India", 0.0), ("Ireland", 0.5)):
            proj = {"p_A": 0.5, "p_B": 0.3, "p_draw": 0.2}
            eb.apply(proj, a, "England", "A", self.elo, w)
            self.assertEqual(proj, {"p_A": 0.5, "p_B": 0.3, "p_draw": 0.2})

    def test_draw_kept_and_sides_reshared(self):
        proj = {"p_A": 0.5, "p_B": 0.3, "p_draw": 0.15, "p_tie": 0.05}
        eb.apply(proj, "India", "England", None, self.elo, 0.5)
        e = 1 / (1 + 10 ** (-100 / 400))
        lo = lambda p: math.log(p / (1 - p))
        t = 1 / (1 + math.exp(-(0.5 * lo(0.625) + 0.5 * lo(e))))
        self.assertAlmostEqual(proj["p_A"], 0.8 * t)
        self.assertAlmostEqual(proj["p_A"] + proj["p_B"], 0.8)
        self.assertEqual((proj["p_draw"], proj["p_tie"]), (0.15, 0.05))
        self.assertEqual(proj["elo_blend"]["simulator"], {"p_A": 0.5, "p_B": 0.3})
        self.assertAlmostEqual(proj["elo_blend"]["elo_p_A"], round(e, 4))

    def test_home_bonus_goes_to_the_home_side(self):
        a = eb.elo_p(self.elo, "India", "England", "A")
        b = eb.elo_p(self.elo, "India", "England", "B")
        n = eb.elo_p(self.elo, "India", "England", None)
        self.assertGreater(a, n)
        self.assertLess(b, n)
        self.assertAlmostEqual(eb.elo_p(self.elo, "England", "India", "B"), 1 - a)


if __name__ == "__main__":
    unittest.main()
