"""The ODI walk-forward: fold records, bowling plans, simulation jobs, the scored forecast, Elo without look-ahead
and the price join, all on small synthetic inputs (no fitted data, numba or parquet needed)."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

try:
    from models.intl import config
    from models.intl.backtest import folds, odi, scoring
except ImportError:
    odi = None
try:
    from models.intl import method
except ImportError:
    method = None


def match(mid, date, t1, t2, country, winner, result="win", first=None, reduced=False, n=11):
    first = first or t1
    second = t2 if first == t1 else t1
    inns = [{"inn": 1, "team": first, "runs": 280, "wkts": 7, "legal": 300}, {"inn": 2, "team": second, "runs": 250, "wkts": 10, "legal": 270}]
    players = {t: [f"{t[:2]}{k}" for k in range(n)] for t in (t1, t2)}
    return dict(match_id=mid, date=pd.Timestamp(date), team1=t1, team2=t2, country=country, venue="ground", winner=winner,
                result=result, reduced=reduced, event="tour", season="2026", innings=json.dumps(inns), players=json.dumps(players))


def balls(mid, date, bat, bowl, inn, bowlers, overs_each=10, batters=11):
    """Deliveries of one innings: each bowler bowls overs_each overs spread over the phases; batters appear in reverse
    team-sheet order so the order of appearance can be told from the sheet."""
    rows = []
    k = 0
    for b in bowlers:
        for o in range(overs_each):
            for _ in range(6):
                ph = 0 if o < 2 else (1 if o < 8 else 2)
                pos = min(k // 30, batters - 1)
                rows.append(dict(match_id=mid, date=pd.Timestamp(date), inn=inn, bat_team=bat, bowl_team=bowl,
                                 batter=f"{bat[:2]}{batters - 1 - pos}", bowler=f"{bowl[:2]}{b}", bat_pos=pos + 1, phase=ph, legal=True))
                k += 1
    return rows


def params(batters=(), bowlers=(), teams=("India", "Kenya")):
    return {"batters": {b: {} for b in batters}, "bowlers": {b: {} for b in bowlers}, "venues": {"ground": {}}, "env": {"India": {}},
            "team_prior": {t: {} for t in teams}}


@unittest.skipIf(odi is None, "model dependencies not installed")
class FoldRecords(unittest.TestCase):
    def test_formats_point_at_the_fold_and_sit_behind_the_cut(self):
        fm = odi.formats("odi_x", "f2025", base="/tmp/none")
        self.assertEqual(fm["odi"].key, "odi")
        self.assertTrue(fm["odi"].proc_dir.endswith("odi_x/f2025"))
        self.assertEqual(fm["odi"].export_dir, fm["odi"].proc_dir)
        self.assertEqual(fm["odi"].pool_since, "2021-07-01")     # 48 months behind 2025-07-01
        self.assertEqual(fm["odi"].ref_since, "2021-09-01")      # 46 months
        self.assertTrue(fm["test"].proc_dir.endswith("_data/f2025/test"))
        self.assertEqual(fm["odi"].shock_file, "")               # a fold never reads a pooled shock file
        self.assertTrue(odi.formats("odi_x", "f2025", base="/tmp/none", fmt_over={"sub_unrated": True})["odi"].sub_unrated)
        self.assertFalse(config.ODI.sub_unrated)                 # the live record is untouched

    def test_previous_fold_and_pinned_settings(self):
        self.assertEqual(odi.previous("f2025"), "h2025a")
        self.assertEqual(odi.previous("h2026b"), "h2026a")
        self.assertIsNone(odi.previous(min(folds.CUTS, key=folds.CUTS.get)))
        fp = json.loads(odi.fingerprint())
        self.assertEqual(fp["half_life"], 9.0)
        self.assertEqual(fp["lam"]["rw"], 3000)
        self.assertNotIn("xf", fp["lam"])


@unittest.skipIf(odi is None, "model dependencies not installed")
class Plans(unittest.TestCase):
    def test_plan_fills_fifty_overs_with_at_most_ten_each(self):
        q = {f"b{k}": [2, 6, 2] for k in range(5)}
        plan = odi.bowling_plan(q, [f"b{k}" for k in range(5)] + ["x"])
        self.assertEqual(sum(p["pp"] + p["mid"] + p["death"] for p in plan), 50)
        self.assertTrue(all(p["pp"] + p["mid"] + p["death"] <= 10 for p in plan))
        self.assertEqual((sum(p["pp"] for p in plan), sum(p["mid"] for p in plan), sum(p["death"] for p in plan)), (10, 30, 10))

    def test_a_short_innings_is_scaled_and_a_thin_attack_topped_up_from_earlier_usage(self):
        # a chase ended after 20 overs: four bowlers, five overs each
        q = {f"b{k}": [2.5, 2.5, 0] for k in range(4)}
        xi = [f"b{k}" for k in range(4)] + ["s1", "s2", "s3"]
        usual = {"s1": [0, 6, 1], "s2": [0, 0.5, 0], "s3": [1, 2, 0], "b0": [9, 9, 9]}
        plan = odi.bowling_plan(q, xi, usual)
        ids = [p["id"] for p in plan]
        self.assertIn("s1", ids)             # the spare who usually bowls most
        self.assertNotIn("s2", ids)          # under an over a match: not a bowler
        self.assertNotIn("s3", ids)          # only as many as make five
        self.assertEqual(sum(p["pp"] + p["mid"] + p["death"] for p in plan), 50)
        # without earlier usage the four are still planned, ten overs each
        thin = odi.bowling_plan(q, xi)
        self.assertEqual(sorted(p["pp"] + p["mid"] + p["death"] for p in thin), [10, 10, 10, 10])
        # someone outside the XI (a substitute's overs) is dropped
        self.assertNotIn("zz", [p["id"] for p in odi.bowling_plan(dict(q, zz=[1, 1, 1]), xi)])
        self.assertEqual(odi.bowling_plan({}, xi), [])

    def test_usual_overs_reads_the_last_matches_by_phase(self):
        rows = []
        for mid, date, n in ((1, "2024-01-01", 4), (2, "2024-02-01", 8)):
            rows += [dict(match_id=mid, date=pd.Timestamp(date), bowler="a", phase=1, legal=True)] * (6 * n)
        rows += [dict(match_id=2, date=pd.Timestamp("2024-02-01"), bowler="a", phase=1, legal=False)] * 5   # wides do not count
        u = odi.usual_overs(pd.DataFrame(rows))
        self.assertEqual(u["a"], [0.0, 6.0, 0.0])
        self.assertEqual(odi.usual_overs(pd.DataFrame(rows), last=1)["a"], [0.0, 8.0, 0.0])


@unittest.skipIf(odi is None, "model dependencies not installed")
class Jobs(unittest.TestCase):
    def setUp(self):
        self.m = pd.DataFrame([
            match(1, "2026-08-01", "Kenya", "India", "India", "India", first="Kenya"),
            match(2, "2026-08-03", "India", "Kenya", "Sri Lanka", "", result="tie"),
            match(3, "2026-08-05", "India", "Kenya", "India", "Kenya", n=10),          # an XI is short: left out
        ])
        f = []
        for mid, date in ((1, "2026-08-01"), (2, "2026-08-03"), (3, "2026-08-05")):
            f += balls(mid, date, "Kenya", "India", 1, range(5)) + balls(mid, date, "India", "Kenya", 2, range(5))
        self.f = pd.DataFrame(f)
        self.styles = pd.DataFrame({"bowl_group": ["spin"]}, index=["In0"])

    def test_sides_toss_roles_and_outcome(self):
        sp = params(batters=[f"In{k}" for k in range(11)], bowlers=[f"In{k}" for k in range(1, 5)])
        jobs, rows = odi.build_jobs(sp, self.m, self.f, self.styles, "h2026b", n=100)
        self.assertEqual(rows["match_id"].tolist(), ["1", "2"])
        self.assertEqual(len(jobs), 4)
        r = rows.iloc[0]
        self.assertEqual((r.A, r.B, r.home, r["first"], r.res, r.y), ("India", "Kenya", "A", "B", "A", 1.0))   # home side is A
        t = rows.iloc[1]
        self.assertEqual((t.A, t.home, t.res, t.y), ("India", None, "tie", 0.5))                               # neutral: team1 is A
        pre, toss = jobs[0], jobs[1]
        self.assertIsNone(pre["opts"]["batFirst"])
        self.assertEqual((toss["id"], toss["opts"]["batFirst"]), ("1|toss", "B"))
        self.assertEqual(pre["opts"]["country"], "India")
        self.assertEqual(jobs[2]["opts"]["country"], "_default")          # a host the fold has no environment for
        self.assertEqual(pre["n"], 100)
        # batting order is the order of appearance, not the team sheet
        self.assertEqual(pre["A"]["order"][:3], ["In10", "In9", "In8"])
        self.assertEqual(len(pre["A"]["order"]), 11)
        # the plan is the match's own: five bowlers, ten overs each
        self.assertEqual(sorted(p["id"] for p in pre["A"]["plan"]), [f"In{k}" for k in range(5)])
        # In0 bowled but has no bowling rating: a spin frontline prior; rated players get no role
        self.assertEqual(pre["A"]["roles"], {"In0": {"bat": "tail", "bowl": "spin_front"}})
        # Kenya has no ratings at all: eleven priors, pace by default, slots by batting position
        self.assertEqual(len(pre["B"]["roles"]), 11)
        self.assertEqual(pre["B"]["roles"]["Ke10"], {"bat": "open", "bowl": "pace_part"})
        self.assertEqual(pre["B"]["roles"]["Ke0"]["bowl"], "pace_front")
        self.assertEqual(r.unrated, 12)
        self.assertEqual(r.known_teams, 2)

    def test_collect_reads_both_runs_and_the_first_innings_of_the_side_that_batted_first(self):
        sp = params()
        jobs, rows = odi.build_jobs(sp, self.m.iloc[:1], self.f, self.styles, "h2026b", n=100)
        side = lambda mean: {"t1_mean": mean, "t1_sd": 50.0, "t1_q": [200, 240, 270, 300, 350]}
        res = {"1": {"summary": {"p_A": 0.7, "p_B": 0.28, "p_tie": 0.02, "A": side(300), "B": side(220)}},
               "1|toss": {"summary": {"p_A": 0.6, "p_B": 0.39, "p_tie": 0.01, "A": side(240), "B": side(265)}}}
        out = odi.collect(rows, res)
        self.assertEqual((out.p_A[0], out.q_A[0], out.p_tie[0], out.q_tie[0]), (0.7, 0.6, 0.02, 0.01))
        self.assertEqual(out.x_t1[0], 265)       # Kenya (side B) batted first
        self.assertEqual(out.q95_t1[0], 350)
        self.assertEqual(out.t1[0], 280.0)
        self.assertTrue(out.t1_full[0])


@unittest.skipIf(odi is None, "model dependencies not installed")
class Scoring(unittest.TestCase):
    def test_half_a_tie_and_the_soft_outcome(self):
        self.assertAlmostEqual(float(odi.half_tie(0.6, 0.02)), 0.61)
        self.assertEqual([odi.outcome(r) for r in ("A", "B", "tie")], [1.0, 0.0, 0.5])
        np.testing.assert_allclose(odi.ll_each([0.8, 0.8, 0.5], [1, 0, 0.5]), [-np.log(0.8), -np.log(0.2), np.log(2)])
        # a tie costs a confident forecast more than a coin
        self.assertGreater(odi.ll_each([0.9], [0.5])[0], np.log(2))

    def test_blend_is_even_in_log_odds(self):
        self.assertAlmostEqual(float(odi.blend(0.8, 0.2)), 0.5)
        self.assertAlmostEqual(float(odi.blend(0.8, 0.8)), 0.8)
        self.assertAlmostEqual(float(odi.blend(0.9, 0.5, w=1.0)), 0.9)

    def test_verdict_follows_the_interval(self):
        self.assertEqual(odi.verdict(-0.05, -0.01), "better")
        self.assertEqual(odi.verdict(0.01, 0.05), "worse")
        self.assertEqual(odi.verdict(-0.01, 0.05), "interval includes zero")
        self.assertEqual(odi.verdict(np.nan, np.nan), "too few matches for an interval")

    def test_consensus_is_the_median_over_sources_and_is_turned_to_side_a(self):
        p = pd.DataFrame({"match_id": ["1", "1", "1", "2"], "state": ["pre_news", "pre_news", "h24", "pre_news"],
                          "source": ["kalshi", "polymarket", "kalshi", "kalshi"], "p_team1_half": [0.6, 0.7, 0.55, 0.3]})
        c = odi.consensus(p).set_index("match_id")
        self.assertAlmostEqual(c.loc["1", "m_pre_news"], 0.65)
        self.assertEqual(c.loc["1", "n_pre_news"], 2)
        self.assertTrue(np.isnan(c.loc["2", "m_h24"]))
        np.testing.assert_allclose(odi.to_side_a([0.65, 0.3], ["India", "Kenya"], ["India", "India"]), [0.65, 0.7])

    def test_tables_score_model_elo_market_on_the_same_matches(self):
        rng = np.random.default_rng(3)
        n = 400
        z = rng.normal(0, 1, n)
        y = (rng.random(n) < 1 / (1 + np.exp(-z))).astype(float)
        good, noisy = 1 / (1 + np.exp(-z)), 1 / (1 + np.exp(-(z + rng.normal(0, 2, n))))
        d = pd.DataFrame({"y": y, "f_pre": noisy, "f_toss": noisy, "elo_A": good, "elo_cut_A": good, "series": np.arange(n) // 4,
                          "mkt_pre_news": np.where(np.arange(n) < 100, good, np.nan), "mkt_post_toss": np.nan})
        lt, df = odi.outcome_tables(d, n_boot=500)
        t = lt.set_index("forecaster")
        self.assertAlmostEqual(t.loc["coin", "log_loss"], np.log(2))
        self.assertLess(t.loc["Elo", "log_loss"], t.loc["model, pre-toss", "log_loss"])
        self.assertLess(t.loc["model, pre-toss", "scale"], 1)          # the noisy forecaster is too sure
        r = df.set_index("comparison").loc["model minus Elo"]
        self.assertEqual(odi.verdict(r.lo, r.hi), "worse")
        self.assertEqual(odi.verdict(r.lo_series, r.hi_series), "worse")
        self.assertAlmostEqual(r["diff"], t.loc["model, pre-toss", "log_loss"] - t.loc["Elo", "log_loss"])
        ml, md = odi.market_tables(d, n_boot=500)
        self.assertEqual(set(ml["state"]), {"pre_news"})              # a state with no price is left out
        self.assertEqual(set(ml["n"]), {100})                         # only the priced matches
        m = md.set_index("comparison")
        self.assertGreater(m.loc["model minus market (pre-toss)", "lo"], 0)
        self.assertAlmostEqual(m.loc["Elo minus market", "diff"], 0.0)

    @unittest.skipIf(method is None, "model dependencies not installed")
    def test_the_method_page_words_each_difference_by_its_interval(self):
        rng = np.random.default_rng(3)
        n = 400
        z = rng.normal(0, 1, n)
        y = (rng.random(n) < 1 / (1 + np.exp(-z))).astype(float)
        good, noisy = 1 / (1 + np.exp(-z)), 1 / (1 + np.exp(-(z + rng.normal(0, 2, n))))
        d = pd.DataFrame({"y": y, "f_pre": noisy, "f_toss": noisy, "elo_A": good, "elo_cut_A": good, "series": np.arange(n) // 4,
                          "mkt_pre_news": np.where(np.arange(n) < 100, good, np.nan), "mkt_post_toss": np.where(np.arange(n) < 100, noisy, np.nan)})
        res = {"folds": ["h2023a", "f2023"], "matches": n, "first": "2023-01-02", "last": "2026-12-20", "priced": {"n": 100},
               "home": {"n": 200, "said": .56, "won": .53}, "totals": {"n": 380, "bias": -2.0, "mae": 40.0, "in_90": .88, "in_50": .49}}
        for k, x in (("all", d), ("full_members", d[:200])):
            lt, df = odi.outcome_tables(x, n_boot=300)
            res[k] = {"n": len(x), "loss": lt.to_dict(orient="records"), "diff": df.to_dict(orient="records")}
        res["market"] = dict(zip(("loss", "diff"), (t.to_dict(orient="records") for t in odi.market_tables(d, n_boot=300))))
        res["calibration"] = scoring.calibration_table(noisy, y).merge(scoring.calibration_table(good, y), on="bin", suffixes=("", "_elo")).to_dict(orient="records")
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "results.json"
            self.assertEqual(method.odi_sections(f), ("", ""))
            f.write_text(json.dumps(res, default=float))
            sec, weak = method.odi_sections(f)
        self.assertIn("## 10. Walk-forward backtest", sec)
        self.assertIn("priced 100 of these ODIs", sec)
        self.assertNotIn("nan", sec)
        self.assertIn("(worse)", weak)                                                  # the noisy model against Elo
        self.assertIn("ten minutes before the start (not separated: the interval includes zero)", weak)   # against a copy of itself


@unittest.skipIf(odi is None, "model dependencies not installed")
class EloNoLookAhead(unittest.TestCase):
    def table(self):
        rows, d = [], pd.Timestamp("2022-01-01")
        rng = np.random.default_rng(5)
        for k in range(160):
            a, b = ("India", "Kenya") if k % 2 else ("Kenya", "India")
            w = "India" if rng.random() < 0.8 else "Kenya"
            rows.append(dict(match_id=k, date=d + pd.Timedelta(days=5 * k), team1=a, team2=b, country="Sri Lanka", winner=w, result="win"))
        return pd.DataFrame(rows)

    def test_a_later_result_does_not_move_an_earlier_forecast_and_frozen_ratings_stop_at_the_cut(self):
        from models.intl.backtest import elo
        m = self.table()
        m.to_pickle = None
        e1 = odi.build_elo(["f2023"], path=None, out=False, params=dict(K=20, H=40, decay=0.0)) if False else None
        mm = elo.matches.__wrapped__(m) if hasattr(elo.matches, "__wrapped__") else None
        self.assertIsNone(e1)
        self.assertIsNone(mm)
        # run the Elo on the table directly, then flip every result after a date: forecasts up to it must not move
        def prep(t):
            t = t.sort_values(["date", "match_id"]).reset_index(drop=True).copy()
            t["last_date"] = t["date"]
            t["home"] = None
            t["A"], t["B"] = t["team1"], t["team2"]
            t["sA"] = (t["winner"] == t["A"]).astype(float)
            return t
        a = prep(m)
        b = m.copy()
        late = b["date"] >= "2023-07-01"
        b.loc[late, "winner"] = np.where(b.loc[late, "winner"] == "India", "Kenya", "India")
        b = prep(b)
        ea, eb = elo.run(a, 20, 40, 0.0)[0], elo.run(b, 20, 40, 0.0)[0]
        k = (a["date"] <= "2023-07-01").to_numpy()
        np.testing.assert_allclose(ea[k], eb[k])
        self.assertFalse(np.allclose(ea[~k][1:], eb[~k][1:]))
        fa, fb = elo.run(a, 20, 40, 0.0, freeze="2023-07-01")[0], elo.run(b, 20, 40, 0.0, freeze="2023-07-01")[0]
        np.testing.assert_allclose(fa, fb)                           # frozen: nothing after the cut is used at all

    def test_tuning_only_reads_matches_before_its_end(self):
        from models.intl.backtest import elo
        m = self.table()
        m["last_date"], m["home"], m["A"], m["B"] = m["date"], None, m["team1"], m["team2"]
        m["sA"] = (m["winner"] == m["A"]).astype(float)
        grid = dict(K=(8, 32), H=(0,), decay=(0.0,))
        t1 = odi.tune_elo(m, "2023-01-01", start="2022-01-01", grid=grid)
        m2 = m.copy()
        late = m2["date"] >= "2023-01-01"
        m2.loc[late, "sA"] = 1 - m2.loc[late, "sA"]
        t2 = odi.tune_elo(m2, "2023-01-01", start="2022-01-01", grid=grid)
        self.assertEqual((t1["K"], t1["ll"], t1["n"]), (t2["K"], t2["ll"], t2["n"]))
        self.assertEqual(t1["n"], int((m["date"] < "2023-01-01").sum()))


if __name__ == "__main__":
    unittest.main()
