"""IPL walk-forward: the Elo benchmark, the fold cut-off, and the scoring against prices."""
import unittest

import numpy as np
import pandas as pd

from models.ipl import walkforward as wf
from models.ipl.market import walkforward_score as ws


def season(rows):
    m = pd.DataFrame(rows, columns=["match_id", "date", "team1", "team2", "winner", "result"])
    m["date"] = pd.to_datetime(m["date"])
    m["year"] = m["date"].dt.year
    return m


class Elo(unittest.TestCase):
    def test_expected_score_is_made_before_the_update(self):
        m = season([("1", "2020-04-01", "A", "B", "A", "win"), ("2", "2020-04-02", "A", "B", "B", "win")])
        e = wf.elo(m, K=20, carry=1.0)
        self.assertAlmostEqual(e[0], 0.5)
        self.assertAlmostEqual(e[1], 1 / (1 + 10 ** (-20 / 400)))   # A +10, B -10 after the first match

    def test_only_wins_update_and_a_new_season_shrinks(self):
        m = season([("1", "2020-04-01", "A", "B", "A", "win"), ("2", "2020-04-02", "A", "B", "", "no result"),
                    ("3", "2020-04-03", "A", "B", "A", "tie"), ("4", "2021-04-01", "A", "B", "A", "win"),
                    ("5", "2021-04-02", "C", "A", "C", "win")])
        e = wf.elo(m, K=20, carry=0.5)
        self.assertAlmostEqual(e[1], e[2])                           # the no-result moved nothing
        self.assertAlmostEqual(e[3], 1 / (1 + 10 ** (-10 / 400)))    # half of the 20-point gap is carried
        self.assertLess(e[4], 0.5)                                   # a new side starts at the base, below A

    def test_a_later_result_cannot_move_an_earlier_forecast(self):
        a = season([("1", "2020-04-01", "A", "B", "A", "win"), ("2", "2020-04-02", "A", "B", "B", "win"),
                    ("3", "2021-04-01", "A", "B", "A", "win")])
        b = a.copy()
        b.loc[2, "winner"] = "B"
        np.testing.assert_allclose(wf.elo(a, 16, 0.7), wf.elo(b, 16, 0.7))

    def test_settings_are_picked_before_the_first_scored_season(self):
        rng = np.random.default_rng(1)
        rows = []
        for y in range(2012, 2026):
            for k in range(30):
                t1, t2 = rng.choice(["A", "B", "C", "D"], 2, replace=False)
                rows.append((f"{y}{k:02d}", f"{y}-04-{1 + k % 28:02d}", t1, t2, min(t1, t2) if rng.random() < 0.7 else max(t1, t2), "win"))
        m = season(rows).sort_values(["date", "match_id"]).reset_index(drop=True)
        cfg = wf.tune_elo(m, 2023)
        late = m["year"] >= 2023
        m2 = m.copy()
        m2.loc[late, "winner"] = np.where(m2.loc[late, "winner"] == m2.loc[late, "team1"], m2.loc[late, "team2"], m2.loc[late, "team1"])
        self.assertEqual(wf.tune_elo(m2, 2023), cfg)
        self.assertEqual(cfg["tune_seasons"], [2012, 2022])
        self.assertEqual(cfg["tune_matches"], 11 * 30)
        self.assertIn(cfg["K"], wf.ELO_GRID["K"])


class Folds(unittest.TestCase):
    def test_cutoff_is_the_first_match_of_the_season(self):
        m = season([("1", "2023-05-28", "A", "B", "A", "win"), ("2", "2024-03-22", "A", "B", "A", "win"),
                    ("3", "2024-03-23", "A", "B", "A", "win")])
        self.assertEqual(wf.cutoff(m, 2024), pd.Timestamp("2024-03-22"))
        with self.assertRaises(ValueError):
            wf.cutoff(m, 2025)

    def test_unseen_players_are_dropped_and_positions_kept(self):
        self.assertEqual(wf.seen_only({"a": 0, "b": 1, "c": 2}, {"a", "c", "z"}), {"a": 0, "c": 2})


    def test_the_shock_direction_is_the_one_that_goes_with_scoring(self):
        rng = np.random.default_rng(4)
        u = np.array([0.5, -0.5, 0.5, 0.0, 0.5])                     # what a higher-scoring season looks like
        years = list(range(2008, 2023))
        runs = {y: 1.3 + 0.01 * (y - 2008) for y in years}
        runs[2022] = runs[2017]                                      # two seasons that scored alike
        other = np.array([0.5, 0.5, 0.0, 0.7, 0.0])
        cs = np.stack([20 * (runs[y] - 1.3) * u + 0.02 * rng.normal(size=5) for y in years] + [9 * other])
        cs[years.index(2022)] += 0.3 * other                         # and differ in something else
        labels = [f"IPL|{y}" for y in years] + ["IPL|2023"]
        v = wf.scoring_direction(cs, labels, runs)
        self.assertAlmostEqual(float(v @ v), 1.0)
        self.assertGreater(float(v @ u), 0.97)
        pair = cs[labels.index("IPL|2022")] - cs[labels.index("IPL|2017")]
        self.assertLess(float(pair @ u) / np.sqrt(pair @ pair), 0.3)  # the two-season rule finds the wrong one
        moved = cs.copy()
        moved[-1] = -5 * other                                       # the forecast season itself is not read
        np.testing.assert_allclose(wf.scoring_direction(moved, labels, runs), v)


class Scoring(unittest.TestCase):
    def test_paired_difference_and_interval(self):
        rng = np.random.default_rng(0)
        a = rng.normal(0.70, 0.2, 400)
        r = ws.paired(a, a - 0.05, n_boot=500)
        self.assertAlmostEqual(r["diff"], 0.05)
        self.assertAlmostEqual(r["lo"], 0.05)
        self.assertTrue(r["excludes_zero"])
        r = ws.paired(a, rng.normal(0.70, 0.2, 400), n_boot=500)
        self.assertLess(r["lo"], r["diff"])
        self.assertLess(r["diff"], r["hi"])
        self.assertEqual(ws.paired([], [])["n"], 0)

    def test_calibration_slope(self):
        rng = np.random.default_rng(2)
        z = rng.normal(0, 0.8, 6000)
        y = (rng.random(6000) < 1 / (1 + np.exp(-z))).astype(float)
        c = ws.calibration(1 / (1 + np.exp(-z)), y, n_boot=300)
        self.assertTrue(c["includes_one"])
        over = ws.calibration(1 / (1 + np.exp(-2 * z)), y, n_boot=300)     # twice as sure as it should be
        self.assertAlmostEqual(over["slope"], c["slope"] / 2, places=6)
        self.assertFalse(over["includes_one"])
        flip = ws.calibration(1 - 1 / (1 + np.exp(-z)), 1 - y, n_boot=300)   # naming the other side first
        self.assertAlmostEqual(flip["slope"], c["slope"], places=9)

    def test_reliability_reads_the_favourite(self):
        r = ws.reliability([0.8, 0.2, 0.52, 0.5], [1, 1, 0, 1])
        d = {x["band"]: x for x in r}
        self.assertEqual(d["0.70-1.00"]["n"], 2)
        self.assertAlmostEqual(d["0.70-1.00"]["won"], 0.5)       # 0.8 won, the 0.2 side's opponent lost
        self.assertEqual(d["0.50-0.55"]["n"], 2)
        self.assertEqual(d["all"]["n"], 4)

    def frames(self):
        fc = pd.DataFrame([
            dict(match_id=1, date="2024-04-01", year=2024, team1="Punjab Kings", team2="Mumbai Indians", team1_won=1.0,
                 p_pre_news=0.55, p_post_toss=0.60, p_elo=0.50, xii_overlap1=0.9, xii_overlap2=0.8),
            dict(match_id=2, date="2024-04-03", year=2024, team1="Delhi Capitals", team2="Mumbai Indians", team1_won=0.0,
                 p_pre_news=0.45, p_post_toss=0.40, p_elo=0.52, xii_overlap1=0.9, xii_overlap2=0.8),
            dict(match_id=3, date="2026-04-05", year=2026, team1="Delhi Capitals", team2="Punjab Kings", team1_won=1.0,
                 p_pre_news=0.50, p_post_toss=0.50, p_elo=0.48, xii_overlap1=0.9, xii_overlap2=0.8)])
        cs = pd.DataFrame([
            dict(match_id="1", date="2024-04-01", team1="Punjab Kings", team2="Mumbai Indians", winner="Punjab Kings"),
            dict(match_id="2", date="2024-04-03", team1="Delhi Capitals", team2="Mumbai Indians", winner="Mumbai Indians"),
            dict(match_id="3", date="2026-04-05", team1="Delhi Capitals", team2="Punjab Kings", winner="Delhi Capitals")])
        odds = pd.DataFrame([
            dict(date="2024-04-01", team1="Mumbai Indians", team2="Punjab", odds1=2.5, odds2=1.6),    # other side first
            dict(date="2024-04-03", team1="Delhi", team2="Mumbai Indians", odds1=1.2, odds2=1.3),     # margin 60%
            dict(date="2026-04-05", team1="Delhi Capitals", team2="Punjab Kings", odds1=1.8, odds2=2.1)])
        prices = pd.DataFrame([
            dict(source="betfair", team="Delhi Capitals", opponent="Punjab Kings", start="2026-04-05 14:00:00+00:00",
                 state="post_toss", price=0.56),
            dict(source="betfair", team="Punjab Kings", opponent="Delhi Capitals", start="2026-04-05 14:00:00+00:00",
                 state="post_toss", price=0.44),
            dict(source="kalshi", team="Punjab Kings", opponent="Delhi Capitals", start="2026-04-04 20:00:00+00:00",
                 state="pre_news", price=0.47)])   # 01:30 on the 5th in India: the same match
        return fc, cs, odds, prices

    def test_closing_price_is_turned_to_the_forecasts_team1(self):
        fc, cs, odds, _ = self.frames()
        d = ws.with_closing(fc, odds, cs)
        i1, i2 = 1 / 2.5, 1 / 1.6
        self.assertAlmostEqual(d.loc[0, "p_close"], i2 / (i1 + i2))
        self.assertTrue(np.isnan(d.loc[1, "p_close"]))
        self.assertAlmostEqual(d.loc[2, "p_close"], (1 / 1.8) / (1 / 1.8 + 1 / 2.1))
        self.assertEqual(len(d), 3)

    def test_captured_prices_join_on_sides_and_indian_date(self):
        fc, _, _, prices = self.frames()
        d = ws.with_captured(fc, prices)
        self.assertEqual(len(d), 3)
        self.assertAlmostEqual(d.loc[2, "betfair_post_toss"], 0.56)
        self.assertTrue(np.isnan(d.loc[2, "kalshi_pre_news"]))   # only the other side has a kalshi row
        self.assertTrue(d.loc[:1, "betfair_post_toss"].isna().all())

    def test_run_scores_each_test_on_its_own_matches(self):
        fc, cs, odds, prices = self.frames()
        out, d = ws.run(fc, odds, cs, prices)
        self.assertEqual(out["matches"], 3)
        self.assertEqual(out["with_closing"], 2)
        t1 = out["T1_post_toss_minus_closing"]
        self.assertEqual(t1["all"]["n"], 2)
        want = np.mean([-np.log(0.60) + np.log(d.loc[0, "p_close"]), -np.log(0.50) + np.log(d.loc[2, "p_close"])])
        self.assertAlmostEqual(t1["all"]["diff"], want)
        self.assertEqual(out["T3_pre_news_minus_elo"]["all"]["n"], 3)
        self.assertEqual(out["T3_pre_news_minus_elo"]["2024"]["n"], 2)
        k = out["T5_captured"]["2026|betfair|post_toss"]
        self.assertAlmostEqual(k["model_minus_source"]["diff"], -np.log(0.50) + np.log(0.56))
        self.assertAlmostEqual(k["mean_abs_gap"], 0.06)


if __name__ == "__main__":
    unittest.main()
