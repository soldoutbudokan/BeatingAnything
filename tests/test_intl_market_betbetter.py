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

ODI = "One-day internationals (ODI)"


@unittest.skipIf(bb is None, "model dependencies not installed")
class Keying(unittest.TestCase):
    FILE = pd.DataFrame([
        # date_utc, home, away, home chance, home won, home score, away score, format, toss
        ("2023-10-08T08:30:00Z", "India", "Australia", 0.62, 1, 201, 199, ODI, "Australia"),
        ("2024-02-05T23:30:00Z", "Australia", "West Indies", 0.90, 1, "87/2", "86/10", ODI, "Australia"),       # the 6th in Australia
        ("2024-02-07T03:00:00Z", "Australia", "West Indies", 0.80, 1, None, None, "T20 internationals", "Australia"),       # the next day
        ("2024-06-01T10:00:00Z", "UAE", "USA", 0.40, 0, None, None, ODI, "USA"),
        ("2024-09-01T10:00:00Z", "England", "Ireland", 0.75, 0, None, None, ODI, "Ireland"),                    # the file has the other winner
        ("2024-10-01T10:00:00Z", "Nepal", "Oman", 0.55, 1, None, None, ODI, "Nepal"),
        ("2024-11-01T10:00:00Z", "Scotland", "Namibia", 0.70, 0, 180, 180, ODI, "Namibia"),                     # a tie: the file has to name somebody
        ("2024-12-01T10:00:00Z", "Nepal", "Hong Kong, China", 0.55, 1, 150, 90, ODI, "Nepal")],
        columns=["date_utc", "home_team", "away_team", "home_no_vig_close_prob", "home_won", "home_score", "away_score", "format", "toss_winner"]).assign(n_books=4, week=1, gender="Men")
    FC = pd.DataFrame([("1", "2023-10-08", "Australia", "India", 0.0), ("2", "2024-02-06", "Australia", "West Indies", 1.0),
                       ("3", "2024-06-01", "United States of America", "United Arab Emirates", 1.0), ("4", "2024-09-01", "England", "Ireland", 1.0),
                       ("5", "2024-10-01", "Nepal", "Oman", 1.0), ("6", "2025-01-01", "India", "Australia", 1.0),
                       ("7", "2024-11-01", "Namibia", "Scotland", 0.5)], columns=["match_id", "date", "A", "B", "y"])
    TOTALS = {"1": {"Australia": 199, "India": 201}, "2": {"Australia": 87, "West Indies": 86}, "4": {"England": 250, "Ireland": 250},
              "3": {"United States of America": 154, "United Arab Emirates": 150}, "5": {"Nepal": 200, "Oman": 190}, "6": {"India": 300, "Australia": 200},
              "7": {"Namibia": 180, "Scotland": 180}}
    TOSSES = {"1": "Australia", "2": "Australia", "3": "United States of America", "4": "Ireland", "5": "Nepal", "6": "India", "7": "Namibia"}

    def keyed(self, rows=None):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "x.csv"
            (self.FILE if rows is None else rows).to_csv(f, index=False)
            return bb.key(bb.read(f), self.FC, self.TOTALS, self.TOSSES)

    def test_a_row_goes_to_its_own_match_and_side(self):
        k, r = self.keyed()
        k = k.set_index("match_id")
        self.assertEqual(sorted(k.index), ["1", "2", "3", "5", "7"])
        self.assertAlmostEqual(k.loc["1", "p_close_A"], 0.38)              # side A is the file's away side
        self.assertAlmostEqual(k.loc["2", "p_close_A"], 0.90)              # the ODI's row, a day off in UTC, not the T20I's
        self.assertAlmostEqual(k.loc["3", "p_close_A"], 0.60)
        self.assertAlmostEqual(k.loc["7", "p_close_A"], 0.30)              # a tie has no winner to disagree about
        self.assertEqual(r[["match_id", "why"]].values.tolist(), [["4", "winner"]])

    def why(self, rows):
        return self.keyed(rows)[1].set_index("match_id")["why"].to_dict()

    def test_what_is_turned_away(self):
        one = self.FILE.iloc[[0]]                                          # India 201, Australia 199
        self.assertEqual(self.why(pd.concat([one, one.assign(home_no_vig_close_prob=0.7)])), {"1": "two rows fit"})
        for home, away, want in ((203, 197, {}), (204, 199, {"1": "totals"}), (201, 202, {"1": "totals"}), (199, 201, {}), (None, 199, {}), (None, None, {})):
            self.assertEqual(self.why(one.assign(home_score=home, away_score=away)), want, (home, away))
        self.assertEqual(self.why(one.assign(date_utc="2023-10-07T23:00:00Z")), {})
        self.assertEqual(self.why(one.assign(home_won=0)), {"1": "winner"})
        self.assertEqual(self.why(one.assign(toss_winner="India")), {"1": "toss"})
        k, r = self.keyed(one.assign(date_utc="2023-10-10T08:00:00Z"))     # two days off: another match, not a rejected one
        self.assertEqual((len(k), len(r)), (0, 0))

    def test_only_the_mens_odis_are_read(self):
        one = self.FILE.iloc[[0]].assign(home_score=None, away_score=None)
        for change in ({"format": "T20 internationals"}, {"gender": "Women"}, {"format": "One-day cup (domestic)"}):
            k, r = self.keyed(one.assign(**change))
            self.assertEqual((len(k), len(r)), (0, 0), change)
        self.assertEqual(len(self.keyed(one)[0]), 1)

    def test_two_matches_on_following_days_each_get_their_own_row(self):
        fc = pd.DataFrame([("8", "2023-10-08", "India", "Australia", 1.0), ("9", "2023-10-09", "India", "Australia", 1.0)], columns=["match_id", "date", "A", "B", "y"])
        one = self.FILE.iloc[[0]].assign(home_score=None, away_score=None, toss_winner="India")
        two = pd.concat([one.assign(date_utc="2023-10-09T08:00:00Z", home_no_vig_close_prob=0.5), one])
        with tempfile.TemporaryDirectory() as tmp:
            two.to_csv(Path(tmp) / "x.csv", index=False)
            k, r = bb.key(bb.read(Path(tmp) / "x.csv"), fc, {}, {"8": "India", "9": "India"})
        self.assertEqual((k["match_id"].tolist(), k["p_close_A"].round(2).tolist(), len(r)), (["8", "9"], [0.62, 0.5], 0))

    def test_names_that_match_nothing_are_listed(self):
        d = self.FILE.assign(home=self.FILE["home_team"].map(bb.side), away=self.FILE["away_team"].map(bb.side))
        self.assertEqual(bb.strangers(d, self.FC), {"Hong Kong, China": 1})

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

    def test_a_further_forecast_stands_beside_the_others(self):
        d = self.frame()
        out = bb.tests(d.assign(twin=d["f_toss"]), n_boot=100, more=["twin"])
        t = {r["comparison"]: r["diff"] for r in out["diff"]["closing"]}
        self.assertAlmostEqual(t["twin minus price"], t["model, toss known minus price"])
        self.assertEqual(out["weight"]["pooled"]["twin"], out["weight"]["pooled"]["model, toss known"])
        self.assertEqual(out["bets"]["closing"]["twin"], out["bets"]["closing"]["model, toss known"])

    def test_bets(self):
        p, price, y = [0.60, 0.30, 0.52, 0.55], [0.50, 0.50, 0.50, 0.50], [1, 1, 1, 0.5]
        r = bb.bets(p, price, y, n_boot=50)                                 # A at 2.0 wins one, B at 2.0 loses one, 4% is too little, the tie gives the stake back
        self.assertEqual((r["matches"], r["bets"]), (4, 3))
        self.assertAlmostEqual(r["returned"], (1 - 1 + 0) / 3)
        r = bb.bets(p, price, y, margin=0.25, n_boot=50)                    # at 1.6 only B at 0.70 is worth it
        self.assertEqual((r["bets"], r["returned"]), (1, -1.0))
        self.assertEqual(bb.bets([0.5], [0.5], [1], n_boot=5)["bets"], 0)
        rng = np.random.default_rng(1)
        q = rng.uniform(0.2, 0.8, 60000)
        r = bb.bets(np.clip(q + rng.normal(0, 0.1, 60000), 0.05, 0.95), q, (rng.random(60000) < q).astype(float), margin=0.04, n_boot=50)
        self.assertAlmostEqual(r["returned"], -0.04 / 1.04, delta=0.02)     # the price is right: what the forecast sees in it is noise, and the margin is lost
        self.assertLess(r["lo"], r["returned"])
        self.assertGreater(r["hi"], r["returned"])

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

    def test_every_number_comes_from_its_own_columns(self):
        """Each forecast and each price differs; every mean and weight is worked out again by hand."""
        rng = np.random.default_rng(5)
        n, s = 400, lambda z: 1 / (1 + np.exp(-z))
        c = ["f_toss", "f_pre", "elo_A", "f_toss_shock", "f_toss_proj", "p_close_A", "mkt_post_toss_any", "mkt_h24"]
        d = pd.DataFrame({k: s(rng.normal(0, 1, n)) for k in c}).assign(match_id=np.arange(n).astype(str), date="2024-01-01", A="India", B="Kenya")
        d["y"] = (rng.random(n) < 0.5).astype(float)
        d.loc[:99, "p_close_A"] = np.nan
        d.loc[300:, "mkt_post_toss_any"] = np.nan                           # both prices on 100 to 299: the file's counts
        out = bb.tests(d, n_boot=40)
        ll = lambda p, y: -(y * np.log(p) + (1 - y) * np.log(1 - p))
        lo = lambda p: np.log(p / (1 - p))
        for name, x in (("closing", d.iloc[100:].assign(m=d["p_close_A"])), ("pooled", d.assign(m=d["p_close_A"].fillna(d["mkt_post_toss_any"])))):
            P = {"model, toss known": x.f_toss, "model, before the toss": x.f_pre, "Elo": x.elo_A, "blend": s((lo(x.f_toss) + lo(x.elo_A)) / 2),
                 "held-out shocks": x.f_toss_shock, "projected plans": x.f_toss_proj, "coin": x.f_toss * 0 + 0.5}
            t = {r["comparison"]: r["diff"] for r in out["diff"][name]}
            self.assertEqual(set(t), {f"{k} minus price" for k in P})
            for k, p in P.items():
                self.assertAlmostEqual(t[f"{k} minus price"], (ll(p, x.y) - ll(x.m, x.y)).mean(), places=9)
            self.assertEqual(set(out["weight"][name]), {"model, toss known", "Elo", "projected plans", "coin"})
            for k, w in out["weight"][name].items():                        # the slope of the loss is zero at the weight
                q = s(lo(x.m) + w["weight"] * (lo(P[k]) - lo(x.m)))
                self.assertAlmostEqual(((q - x.y) * (lo(P[k]) - lo(x.m))).mean(), 0, places=6)

    def test_a_file_that_disagrees_with_the_prices_in_hand_does_not_count(self):
        rng = np.random.default_rng(0)
        s, z = lambda v: 1 / (1 + np.exp(-v)), np.linspace(-1.5, 1.5, 40)
        ok = pd.DataFrame(dict(p_close_A=s(z), mkt_post_toss_any=s(z + rng.normal(0, 0.05, 40)), mkt_h24=s(z + rng.normal(0, 0.3, 40))))
        a = bb.agreement(ok)
        self.assertTrue(a["usable"])
        self.assertEqual((a["n"], a["n_day"]), (40, 40))
        day_old = s(z + rng.normal(0, 0.15, 40))
        for change, fails in ((dict(p_close_A=s(z + 0.4), mkt_h24=s(z - 1)), "gap"),                               # correlated, but five points or more away
                              (dict(p_close_A=s(z / 40), mkt_post_toss_any=s(rng.normal(0, 0.05, 40)), mkt_h24=s(z - 1)), "corr"),      # close, but unrelated
                              (dict(p_close_A=day_old, mkt_h24=day_old), "day")):                                 # the price of the day before
            bad = bb.agreement(ok.assign(**change))
            self.assertFalse(bad["usable"], bad)
            self.assertEqual((bad["median_gap"] > 0.05, bad["corr"] < 0.9, bad["gap_ten_minutes"] >= bad["gap_a_day_before"]),
                             (fails == "gap", fails == "corr", fails == "day"), bad)
            self.assertTrue(bb.agreement(ok.assign(**change).iloc[:9])["usable"])           # too few to tell
        self.assertTrue(bb.agreement(ok.assign(mkt_h24=np.nan))["usable"])

    def run_main(self, d, file_price):
        rows = pd.DataFrame(dict(date_utc=d["date"], home_team="Kenya", away_team="India", home_no_vig_close_prob=1 - file_price,
                                 home_won=1 - d["y"], home_score=None, away_score=None, n_books=5, format=ODI, gender="Men", toss_winner="India"))
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            rows.to_csv(tmp / "in.csv", index=False)
            d.drop(columns="p_close_A").to_csv(tmp / "fc.csv", index=False)
            m = pd.DataFrame({"match_id": d["match_id"], "toss_winner": "India", "innings": json.dumps([{"team": "India", "runs": 300}, {"team": "Kenya", "runs": 200}])})
            stopped = None
            with mock.patch.multiple(bb, FORECASTS=tmp / "fc.csv", KEYED=tmp / "k.csv", OUT=tmp / "o.json"), \
                    mock.patch.object(pd, "read_parquet", return_value=m), \
                    mock.patch.object(bb, "tests", side_effect=lambda x, more, f=bb.tests: f(x, 50, more)) as scored, \
                    contextlib.redirect_stdout(io.StringIO()) as said:
                try:
                    bb.main([str(tmp / "in.csv")])
                except SystemExit as e:
                    stopped = str(e)
            files = [pd.read_csv(tmp / "k.csv"), json.loads((tmp / "o.json").read_text())] if (tmp / "o.json").exists() else None
            return said.getvalue(), files, stopped, scored.called

    def test_the_command_writes_what_it_says(self):
        d = self.frame(120).assign(date=pd.date_range("2024-01-01", periods=120, freq="4D").strftime("%Y-%m-%d"), mkt_h24=np.nan)
        price = d["p_close_A"].fillna(d["mkt_post_toss_any"])
        said, (k, o), stopped, _ = self.run_main(d, price)
        self.assertIsNone(stopped)
        self.assertEqual((len(k), o["matches"]["closing"], o["rejected"], o["agreement"]["n"]), (120, 120, [], 40))
        np.testing.assert_allclose(k["p_close_A"], price)
        self.assertIn("120 of 120 held-out ODIs have a row", said)

    def test_a_failed_check_stops_the_command(self):
        d = self.frame(120).assign(date=pd.date_range("2024-01-01", periods=120, freq="4D").strftime("%Y-%m-%d"), mkt_h24=np.nan)
        said, files, stopped, scored = self.run_main(d, d["p_close_A"].fillna(0.5))
        self.assertIn("not used", stopped)
        self.assertIsNone(files)
        self.assertFalse(scored)


if __name__ == "__main__":
    unittest.main()
