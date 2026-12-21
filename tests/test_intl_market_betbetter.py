"""Bet Better's closing odds: keyed to the right ODI and side, and scored as declared. Every row here is made up."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

try:
    from models.intl.market import betbetter as bb
except ImportError:                                       # numba and pyarrow are not installed everywhere
    bb = None


@unittest.skipIf(bb is None, "model dependencies not installed")
class Keying(unittest.TestCase):
    FILE = pd.DataFrame([
        # date_utc, home, away, home chance, home won, home score, away score
        ("2023-10-08T08:30:00Z", "India", "Australia", 0.62, 1, 201, 199),
        ("2024-02-05T23:30:00Z", "Australia", "West Indies", 0.90, 1, "87/2", "86/10"),       # the 6th in Australia
        ("2024-02-07T03:00:00Z", "Australia", "West Indies", 0.80, 1, 213, 202),              # a T20I the next day
        ("2024-06-01T10:00:00Z", "UAE", "USA", 0.40, 0, 150, 154),
        ("2024-09-01T10:00:00Z", "England", "Ireland", 0.75, 0, 250, 251),                    # the file has the other winner
        ("2024-10-01T10:00:00Z", "Nepal", "Oman", 0.55, 1, None, None)],
        columns=["date_utc", "home_team", "away_team", "home_no_vig_close_prob", "home_won", "home_score", "away_score"]).assign(n_books=4, week=1)
    FC = pd.DataFrame([("1", "2023-10-08", "Australia", "India", 0.0), ("2", "2024-02-06", "Australia", "West Indies", 1.0),
                       ("3", "2024-06-01", "United States of America", "United Arab Emirates", 1.0), ("4", "2024-09-01", "England", "Ireland", 1.0),
                       ("5", "2024-10-01", "Nepal", "Oman", 1.0), ("6", "2025-01-01", "India", "Australia", 1.0)], columns=["match_id", "date", "A", "B", "y"])
    TOTALS = {"1": {"Australia": 199, "India": 201}, "2": {"Australia": 87, "West Indies": 86}, "4": {"England": 250, "Ireland": 250},
              "3": {"United States of America": 154, "United Arab Emirates": 150}, "5": {"Nepal": 200, "Oman": 190}, "6": {"India": 300, "Australia": 200}}

    def keyed(self, rows=None):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "x.csv"
            (self.FILE if rows is None else rows).to_csv(f, index=False)
            return bb.key(bb.read(f), self.FC, self.TOTALS)

    def test_a_row_goes_to_its_own_match_and_side(self):
        k, r = self.keyed()
        k = k.set_index("match_id")
        self.assertEqual(sorted(k.index), ["1", "2", "3", "5"])
        self.assertAlmostEqual(k.loc["1", "p_close_A"], 0.38)              # side A is the file's away side
        self.assertAlmostEqual(k.loc["2", "p_close_A"], 0.90)              # the ODI's row, a day off in UTC, not the T20I's
        self.assertAlmostEqual(k.loc["3", "p_close_A"], 0.60)
        self.assertEqual(k["keyed_by"].to_dict(), {"1": "totals", "2": "totals", "3": "totals", "5": "winner"})
        self.assertEqual(r[["match_id", "why"]].values.tolist(), [["4", "winner"]])

    def test_two_fitting_rows_and_wrong_totals_are_turned_away(self):
        twice = pd.concat([self.FILE, self.FILE.iloc[[5]].assign(home_no_vig_close_prob=0.7)])
        self.assertEqual(self.keyed(twice)[1].set_index("match_id")["why"].to_dict(), {"4": "winner", "5": "two rows fit"})
        far = self.FILE.iloc[[0]].assign(home_score=260)
        k, r = self.keyed(far)
        self.assertEqual((len(k), r["why"].tolist()), (0, ["totals"]))

    def test_reading(self):
        self.assertEqual([bb.runs(x) for x in ("311/5", 311, "311.0")], [311.0] * 3)
        self.assertTrue(np.isnan(bb.runs(None)))
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "x.csv"
            self.FILE.assign(home_no_vig_close_prob=62.0).to_csv(f, index=False)
            self.assertAlmostEqual(bb.read(f)["p_home"].iloc[0], 0.62)
            self.FILE.drop(columns="home_won").to_csv(f, index=False)
            with self.assertRaisesRegex(ValueError, "home_won"):
                bb.read(f)
        m = pd.DataFrame({"match_id": [7], "innings": [json.dumps([{"team": "India", "runs": 200}, {"team": "Kenya", "runs": 150}])]})
        self.assertEqual(bb.cricsheet_totals(m), {"7": {"India": 200, "Kenya": 150}})


@unittest.skipIf(bb is None, "model dependencies not installed")
class Tests(unittest.TestCase):
    def frame(self, n=900, seed=2):
        """The price knows z1, the model z1 and z2 with half the weight on each it should have; Elo is noise."""
        rng = np.random.default_rng(seed)
        z1, z2 = rng.normal(0, 0.8, n), rng.normal(0, 0.8, n)
        s = lambda z: 1 / (1 + np.exp(-z))
        y = (rng.random(n) < s(z1 + z2)).astype(float)
        d = pd.DataFrame(dict(match_id=np.arange(n).astype(str), date="2024-01-01", A="India", B="Kenya", y=y, f_toss=s(z1 + z2), f_pre=s(z1 + z2),
                              elo_A=s(rng.normal(0, 0.3, n)), f_toss_shock=0.5, f_toss_proj=s(z1), p_close_A=s(z1), mkt_post_toss_any=np.nan))
        d.loc[: n // 3 - 1, "p_close_A"] = np.nan
        d.loc[: n // 3 - 1, "mkt_post_toss_any"] = s(z1)[: n // 3]
        return d

    def test_each_forecast_is_set_against_the_price(self):
        out = bb.tests(self.frame(), n_boot=300)
        self.assertEqual(out["matches"], {"closing": 600, "pooled": 900})
        t = {r["comparison"]: r for r in out["diff"]["closing"]}
        self.assertLess(t["model, toss known minus price"]["hi"], 0)
        self.assertAlmostEqual(t["projected plans minus price"]["diff"], 0.0)
        self.assertGreater(t["coin minus price"]["lo"], 0)
        self.assertAlmostEqual(t["held-out shocks minus price"]["diff"], t["coin minus price"]["diff"])
        self.assertAlmostEqual(out["loss"]["pooled"]["coin"], np.log(2))
        w = out["weight"]["closing"]
        self.assertGreater(w["model, toss known"]["lo"], 0.5)              # the model holds everything the price does and more
        self.assertLess(w["Elo"]["lo"], 0.1)

    def test_weight(self):
        rng = np.random.default_rng(0)
        z, e = rng.normal(0, 1, 4000), rng.normal(0, 0.7, 4000)
        s = lambda v: 1 / (1 + np.exp(-v))
        y = (rng.random(4000) < s(z)).astype(float)
        w = bb.market_weight(s(z + e), s(z), y, n_boot=200)                # the price is right and the model is the price plus noise
        self.assertLess(w["lo"], 0)
        self.assertGreater(w["hi"], 0)
        self.assertAlmostEqual(bb.market_weight(s(z), s(z + e), y, n_boot=50)["weight"], 1.0, delta=0.12)
        y[:100] = 0.5
        self.assertEqual(bb.market_weight(s(z), s(z + e), y, n_boot=10)["n"], 3900)

    def test_a_file_that_disagrees_with_the_prices_in_hand_does_not_count(self):
        d = self.frame(60)
        d["mkt_post_toss_any"] = d["p_close_A"]
        self.assertTrue(bb.agreement(d)["usable"])
        self.assertEqual(bb.agreement(d)["n"], 40)
        d["mkt_post_toss_any"] = d["p_close_A"].to_numpy()[::-1]
        d["p_close_A"] = d["p_close_A"].fillna(0.5)
        self.assertFalse(bb.agreement(d)["usable"])
        self.assertTrue(bb.agreement(d.iloc[:2])["usable"])                # nothing to compare with

    def test_the_command_writes_what_it_says(self):
        d = self.frame(120).assign(date=pd.date_range("2024-01-01", periods=120, freq="4D").strftime("%Y-%m-%d"))
        rows = pd.DataFrame(dict(date_utc=d["date"], home_team="Kenya", away_team="India", home_no_vig_close_prob=1 - d["p_close_A"].fillna(0.5),
                                 home_won=1 - d["y"], home_score=200, away_score=300, n_books=5))
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            rows.to_csv(tmp / "in.csv", index=False)
            d.drop(columns="p_close_A").to_csv(tmp / "fc.csv", index=False)
            m = pd.DataFrame({"match_id": d["match_id"], "innings": json.dumps([{"team": "India", "runs": 300}, {"team": "Kenya", "runs": 200}])})
            with mock.patch.multiple(bb, FORECASTS=tmp / "fc.csv", KEYED=tmp / "k.csv", OUT=tmp / "o.json"), \
                    mock.patch.object(pd, "read_parquet", return_value=m), mock.patch.object(bb, "tests", side_effect=lambda x, f=bb.tests: f(x, 50)), \
                    contextlib.redirect_stdout(io.StringIO()) as said:
                bb.main([str(tmp / "in.csv")])
            k, o = pd.read_csv(tmp / "k.csv"), json.loads((tmp / "o.json").read_text())
        self.assertEqual((len(k), o["matches"]["closing"], o["rejected"]), (120, 120, []))
        np.testing.assert_allclose(k["p_close_A"], d["p_close_A"].fillna(0.5))
        self.assertIn("120 of 120 held-out ODIs have a row", said.getvalue())


if __name__ == "__main__":
    unittest.main()
