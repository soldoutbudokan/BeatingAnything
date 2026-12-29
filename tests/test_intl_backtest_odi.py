"""The ODI walk-forward: fold records, bowling plans, simulation jobs, the scored forecast, Elo without look-ahead
and the price join, all on small synthetic inputs (no fitted data, numba or parquet needed)."""
import contextlib
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

try:
    from models.intl import config, orders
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
        self.assertFalse(fm["odi"].sub_unrated)                  # a variant has the settings it names, whatever the live record holds
        self.assertTrue(config.ODI.sub_unrated)                  # and leaves the live record alone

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
        self.styles = pd.DataFrame({"bowl_group": ["spin"], "bowl_subtype": ["LB"], "bat_hand": ["L"]}, index=["In0"])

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
        # In0 bowled but has no bowling rating: a spin frontline prior, with what is known of him; rated players get no role
        self.assertEqual(pre["A"]["roles"], {"In0": {"bat": "eleven", "bowl": "spin_front", "hand": "L", "sub": "LB"}})
        # Kenya has no ratings at all: eleven priors, pace by default, slots by batting position
        self.assertEqual(len(pre["B"]["roles"]), 11)
        self.assertEqual(pre["B"]["roles"]["Ke10"], {"bat": "open", "bowl": "pace_part"})
        self.assertEqual(pre["B"]["roles"]["Ke0"]["bowl"], "pace_front")
        self.assertEqual(r.unrated, 12)
        self.assertEqual(r.known_teams, 2)

    def test_a_man_without_a_rating_takes_his_own_records_with_him(self):
        sp = params(batters=[f"In{k}" for k in range(11)], bowlers=[f"In{k}" for k in range(1, 5)])
        own = {"In0": {"bat": [0.1], "bowl": [0.2]}, "In1": {"bat": [9.0], "bowl": [9.0]}}
        jobs, _ = odi.build_jobs(sp, self.m, self.f, self.styles, "h2026b", n=100, own=own)
        self.assertEqual(jobs[0]["A"]["roles"]["In0"]["own"], own["In0"])
        self.assertNotIn("In1", jobs[0]["A"]["roles"])                     # rated: his own rating stands
        self.assertNotIn("own", jobs[0]["B"]["roles"]["Ke0"])              # nothing known of him

    def test_the_first_eleven_on_the_sheet_start(self):
        """Ingest lists replacements last: one who bats or bowls gives nobody's place away."""
        m = pd.DataFrame([match(1, "2026-08-01", "India", "Kenya", "India", "India", n=12)])
        f = pd.DataFrame(balls(1, "2026-08-01", "India", "Kenya", 1, [11, 1, 2, 3, 4], batters=5)       # Ke11 is last on the sheet and bowled
                         + balls(1, "2026-08-01", "Kenya", "India", 2, range(5), batters=5))
        jobs, _ = odi.build_jobs(params(), m, f, self.styles, "h2026b", n=100)
        kenya = jobs[0]["B"]
        self.assertEqual(kenya["order"], ["Ke4", "Ke3", "Ke2", "Ke1", "Ke0", "Ke5", "Ke6", "Ke7", "Ke8", "Ke9", "Ke10"])
        self.assertNotIn("Ke11", [p["id"] for p in kenya["plan"]])


        self.assertEqual(len(jobs[0]["A"]["order"]), 11)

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
                          "source": ["kalshi", "polymarket", "kalshi", "kalshi"], "p_team1_half": [0.6, 0.7, 0.55, 0.3], "age_min": 90.0})
        c = odi.consensus(p).set_index("match_id")
        self.assertAlmostEqual(c.loc["1", "m_pre_news"], 0.65)
        self.assertEqual(c.loc["1", "n_pre_news"], 2)
        self.assertTrue(np.isnan(c.loc["2", "m_h24"]))
        np.testing.assert_allclose(odi.to_side_a([0.65, 0.3], ["India", "Kenya"], ["India", "India"]), [0.65, 0.7])

    def test_a_toss_known_price_must_have_been_made_after_the_toss(self):
        p = pd.DataFrame({"match_id": ["1", "1", "2", "3"], "state": "post_toss", "source": ["kalshi", "polymarket", "polymarket", "kalshi"],
                          "p_team1_half": [0.6, 0.8, 0.3, 0.5], "age_min": [1.0, 45.0, 21.0, 20.0]})
        c = odi.consensus(p).set_index("match_id")
        self.assertAlmostEqual(c.loc["1", "m_post_toss"], 0.6)            # the 45-minute-old quote predates the toss
        self.assertEqual(c.loc["1", "n_post_toss"], 1)
        self.assertAlmostEqual(c.loc["1", "m_post_toss_any"], 0.7)
        self.assertTrue(np.isnan(c.loc["2", "m_post_toss"]))              # only an old quote: no toss-known price
        self.assertAlmostEqual(c.loc["2", "m_post_toss_any"], 0.3)
        self.assertTrue(np.isnan(c.loc["3", "m_post_toss"]))              # stamped at the minute of the toss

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
        self.assertLess(r.lo_975, r.lo)                                # the 97.5% interval holds the 95% one
        self.assertGreater(r.hi_975, r.hi)
        self.assertLess(r.lo_975_series, r.lo_series)
        self.assertLess(r.lo_983, r.lo_975)
        ml, md = odi.market_tables(d, n_boot=500)
        self.assertEqual(set(ml["state"]), {"pre_news"})              # a state with no price is left out
        self.assertEqual(set(ml["n"]), {100})                         # only the priced matches
        m = md.set_index("comparison")
        self.assertGreater(m.loc["model minus market (pre-toss)", "lo"], 0)
        self.assertAlmostEqual(m.loc["Elo minus market", "diff"], 0.0)

    def test_totals_are_held_against_the_simulated_ranges(self):
        n = 200
        t1 = np.arange(n) % 100 + 200.0                                # 200 to 299, evenly
        d = pd.DataFrame({"t1": t1, "t1_full": True, "x_t1": 254.5, "sd_t1": 29.0, "q05_t1": 210.0, "q25_t1": 225.0, "q50_t1": 249.5, "q75_t1": 274.0,
                          "q95_t1": 279.0, "event": "tour", "season": np.arange(n) // 10, "A": "India", "B": "Kenya"})
        d.loc[0, ["t1", "t1_full"]] = [30.0, False]                    # a shortened innings is left out
        r = odi.totals(d, n_boot=300)
        self.assertEqual(r["n"], 199)
        self.assertAlmostEqual(r["bias"], float((254.5 - t1[1:]).mean()))
        self.assertAlmostEqual(r["in_90"], 140 / 199)
        self.assertAlmostEqual(r["in_50"], 100 / 199)
        self.assertLess(r["in_90_lo"], r["in_90"])
        self.assertLess(r["in_90"], r["in_90_hi"])
        self.assertLess(r["quantile_loss"], odi.totals(d.assign(q50_t1=210.0), n_boot=10)["quantile_loss"])
        self.assertEqual(odi.totals(d[d["t1_full"].eq(False)]), {})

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
               "home": {"n": 200, "said": .56, "won": .53}, "totals": {"n": 380, "bias": -2.0, "mae": 40.0, "in_90": .85, "in_50": .49, "in_90_hi": .89}}
        for k, x in (("all", d), ("full_members", d[:200])):
            lt, df = odi.outcome_tables(x, n_boot=300)
            res[k] = {"n": len(x), "loss": lt.to_dict(orient="records"), "diff": df.to_dict(orient="records")}
        res["market"] = dict(zip(("loss", "diff"), (t.to_dict(orient="records") for t in odi.market_tables(d, n_boot=300))))
        res["calibration"] = scoring.calibration_table(noisy, y).merge(scoring.calibration_table(good, y), on="bin", suffixes=("", "_elo")).to_dict(orient="records")
        res["also_proj"] = {"vs_base": odi.diff_row("proj minus odi_base", np.full(n, 0.601), np.full(n, 0.6), n_boot=50)}
        res["also_shock"] = {"vs_base": odi.diff_row("shock minus odi_base", np.full(n, 0.59), np.full(n, 0.6), n_boot=50), "totals": {"in_90": .901, "in_50": .502}}
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "results.json"
            self.assertEqual(method.odi_sections(f), ("", ""))
            f.write_text(json.dumps(res, default=float))
            sec, weak = method.odi_sections(f)
        self.assertIn("## 10. Walk-forward backtest", sec)
        self.assertIn("priced 100 of these ODIs", sec)
        self.assertIn("as a live forecast has it, the log loss moves by +0.001", sec)
        self.assertIn("Those ranges are too narrow.", sec)
        self.assertIn("put 90.1% and 50.2% of\n  totals inside those ranges and moved the win-chance log loss by -0.010", sec)
        self.assertNotIn("nan", sec)
        self.assertIn("(worse)", weak)                                                  # the noisy model against Elo
        self.assertIn("ten minutes before the start (not separated: the interval includes zero)", weak)   # against a copy of itself


def elo_table(n=300, seed=5, kenya=0.0):
    """Decided ODIs every four days from January 2021, as elo.matches gives them. kenya: its strength in log-odds."""
    rng = np.random.default_rng(seed)
    d = pd.DataFrame({"match_id": [str(k) for k in range(n)], "date": pd.Timestamp("2021-01-01") + pd.to_timedelta(4 * np.arange(n), "D")})
    d["last_date"], d["result"] = d["date"], "win"
    d["A"] = rng.choice(["India", "Kenya"], n)
    d["B"] = np.where(d["A"] == "India", rng.choice(["Kenya", "Australia"], n), rng.choice(["India", "Australia"], n))
    d["home"] = np.where(rng.random(n) < 0.7, d["A"], None)
    strong = {"India": 1.2, "Australia": 1.0, "Kenya": kenya}
    z = d["A"].map(strong) - d["B"].map(strong) + 0.3 * (d["home"] == d["A"])
    d["sA"] = (rng.random(n) < 1 / (1 + np.exp(-z))).astype(float)
    return d


def flip(d, lo, hi="2100-01-01"):
    """The same table with every result in [lo, hi) turned round."""
    k = (d["date"] >= lo) & (d["date"] < hi)
    return d.assign(sA=np.where(k, 1 - d["sA"], d["sA"]))


@unittest.skipIf(odi is None, "model dependencies not installed")
class EloNoLookAhead(unittest.TestCase):
    FOLDS = ["f2023", "h2024a"]
    TUNED = ["K", "H", "decay", "assoc", "tune_ll", "tune_n", "K0", "H0", "decay0", "tune_ll0"]

    def setUp(self):
        small = dict(K=(8, 32), H=(0, 60), decay=(0.0,))
        for g, new in ((odi.ELO_GRID, dict(small, assoc=(1500.0, 1000.0))), (odi.ELO_GRID0, small)):
            q = mock.patch.dict(g, new)
            q.start()
            self.addCleanup(q.stop)

    def build(self, table):
        with mock.patch.object(odi.elo_mod, "matches", return_value=table.copy()):
            return odi.build_elo(self.FOLDS, path="unused", out=False)

    def test_both_halves_of_the_walk_forward_rest_on_one_elo(self):
        """Ratings frozen at a cut-off come from the file of the half the match is in; two files that rate a match apart are refused."""
        e = pd.DataFrame(dict(match_id=["a", "b", "c"], elo_A=[.5, .6, .7], elo_cut_A=[np.nan, .61, np.nan]))
        early = e.assign(elo_cut_A=[.49, .9, np.nan])
        with tempfile.TemporaryDirectory() as t, mock.patch.object(odi.folds, "BASE", Path(t)):
            ask = lambda **files: [d.to_parquet(Path(t) / f"{k}.parquet") for k, d in files.items()] and odi.load_elo()
            try:
                got = ask(elo_odi=e)
            except ImportError:
                self.skipTest("pyarrow not installed")
            np.testing.assert_array_equal(got["elo_cut_A"], e["elo_cut_A"])
            np.testing.assert_array_equal(ask(elo_odi_2019_2022=early)["elo_cut_A"], [.49, .61, np.nan])
            for other in (early.assign(elo_A=[.5, .6, .71]), early.assign(match_id=["a", "b", "d"])):
                with self.assertRaisesRegex(RuntimeError, "different Elo"):
                    ask(elo_odi_2019_2022=other)

    def test_settings_come_from_before_the_first_scored_match(self):
        a, b = self.build(elo_table()), self.build(flip(elo_table(), "2023-07-01"))
        pd.testing.assert_frame_equal(a[self.TUNED], b[self.TUNED])
        self.assertEqual(set(a["tuned_to"]), {"2023-07-01"})
        self.assertEqual(a["tune_n"].iloc[0], int((a["date"] < "2023-07-01").sum()))
        c = self.build(flip(elo_table(), "2022-01-01"))
        self.assertNotEqual(a["tune_ll"].iloc[0], c["tune_ll"].iloc[0])      # the check can fail

    def test_a_result_moves_only_later_forecasts(self):
        a, b = self.build(elo_table()), self.build(flip(elo_table(), "2023-09-01", "2023-10-01"))
        k = (a["date"] < "2023-09-05").to_numpy()
        for c in ("elo_A", "elo0_A"):
            np.testing.assert_allclose(a[c][k], b[c][k])
            self.assertGreater((a[c][~k] - b[c][~k]).abs().max(), 0.01)

    def test_frozen_ratings_stop_at_each_folds_own_cut(self):
        a, b = self.build(elo_table()), self.build(flip(elo_table(), "2023-09-01", "2023-10-01"))
        first = ((a["date"] >= "2023-07-01") & (a["date"] < "2024-01-01")).to_numpy()
        second = ((a["date"] >= "2024-01-01") & (a["date"] < "2024-07-01")).to_numpy()
        np.testing.assert_allclose(a["elo_cut_A"][first], b["elo_cut_A"][first])       # flipped inside the fold: not used
        self.assertGreater((a["elo_cut_A"][second] - b["elo_cut_A"][second]).abs().max(), 0.01)   # used by the next fold
        self.assertTrue(a["elo_cut_A"][~(first | second)].isna().all())
        c = self.build(elo_table(kenya=-2.0))                                 # associates start low in both versions:
        for k in (first, second):                                             # a fold's first match has the same ratings
            self.assertAlmostEqual(c["elo_cut_A"][k].iloc[0], c["elo_A"][k].iloc[0])

    def test_associates_start_where_the_tuning_window_says(self):
        m = elo_table()
        r = odi.first_ratings(m, 1000.0)
        self.assertEqual((r["Kenya"], r["Zimbabwe"]), (1000.0, 1250.0))
        self.assertNotIn("India", r)                                          # a full member keeps 1500
        m = elo_table(kenya=-2.0)
        a = self.build(m).set_index("match_id")
        self.assertEqual(a["assoc"].iloc[0], 1000.0)                          # Kenya nearly always loses here
        k = m[m["A"].eq("Kenya") | m["B"].eq("Kenya")].iloc[0]
        first = a.loc[k["match_id"], ["elo_A", "elo0_A"]].to_numpy(float)
        low, even = first if k["A"] == "Kenya" else 1 - first
        self.assertLess(low, 0.2)                                             # its first forecast already knows
        self.assertGreater(even, 0.35)                                        # as first declared it starts level


@contextlib.contextmanager
def stubs(**modules):
    """Stand-ins for modules that need numba: stubs(models__intl__fit=dict(load=...))."""
    made = {}
    for name, attrs in modules.items():
        made[name.replace("__", ".")] = m = types.ModuleType(name.replace("__", "."))
        m.__dict__.update(attrs)
    with mock.patch.dict(sys.modules, made):
        yield


@unittest.skipIf(odi is None, "model dependencies not installed")
class NothingAfterTheCut(unittest.TestCase):
    """The steps that read the data for a fold, with everything heavy replaced."""

    def test_a_fold_that_reaches_its_cut_off_is_refused(self):
        class Started(Exception):
            pass

        def fit(date):
            f = pd.DataFrame({"date": pd.to_datetime(["2024-01-01", date]), "y": [0, 1]})
            step = mock.Mock(side_effect=Started)
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(odi, "link_data", return_value=Path(tmp)), \
                    stubs(models__intl__backtest__fitting=dict(run_fit=step),
                          models__intl__fit=dict(load=lambda key: f, known_at=lambda f, *a: f, fit_idx=step, make_fitter=step, build_design=step,
                                                 forecast_part=step, saved=step, weights=step)):
                odi.fit_fold("f2025")
        with self.assertRaisesRegex(AssertionError, "past the cut-off"):
            fit("2025-07-01")
        with self.assertRaises(Started):                                      # the day before is allowed: the fit starts
            fit("2025-06-30")

    def simulate(self, before, plans="real", usual=None, shocks="insample"):
        """simulate_fold on one held-out match in which India used four bowlers; returns the jobs it would run."""
        m = pd.DataFrame([match(1, "2026-08-01", "India", "Kenya", "India", "India")])
        f = pd.DataFrame(balls(1, "2026-08-01", "India", "Kenya", 1, range(5)) + balls(1, "2026-08-01", "Kenya", "India", 2, range(4)))
        side = {"t1_mean": 250.0, "t1_sd": 50.0, "t1_q": [170, 215, 250, 285, 330]}
        past = orders.Slots(pd.DataFrame({"match_id": 8, "date": pd.Timestamp("2026-05-01"), "inn": 1, "bat_team": "India",
                                                "batter": [f"In{k}" for k in range(11)], "bat_pos": range(1, 12)}))      # the other way round
        seen = {}

        def run(params_path, jobs, cli, procs):
            self.params_used = json.loads(Path(params_path).read_text())
            seen["jobs"] = {j["id"]: j for j in jobs}
            return {j["id"]: {"summary": {"p_A": 0.6, "p_B": 0.38, "p_tie": 0.02, "A": side, "B": side}} for j in jobs}

        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "sim_params.json").write_text(json.dumps(dict(params(), shock={"dir_r": [1.0]})))
            with mock.patch.object(folds, "fold_dir", return_value=Path(tmp)), mock.patch.object(odi, "held_out", return_value=(m, f, pd.DataFrame({"bowl_group": [], "bowl_subtype": [], "bat_hand": []}))), \
                    mock.patch.object(pd, "read_parquet", return_value=before), mock.patch.object(pd.DataFrame, "to_parquet"), \
                    mock.patch.object(odi, "Before", return_value=mock.Mock(shares=lambda i, t, order: {p: v for p, v in (usual or {}).items() if p in order})), \
                    mock.patch.object(odi.simulate, "run_jobs", side_effect=run), mock.patch.object(odi, "slots", return_value=past):
                rows = odi.simulate_fold("h2026b", plans=plans, shocks=shocks)
        return seen["jobs"], rows

    def usual(self, spare, date="2026-06-01"):
        return pd.DataFrame([dict(match_id=9, date=pd.Timestamp(date), bowler=spare, phase=1, legal=True)] * 60)

    def test_a_thin_attack_is_topped_up_from_deliveries_before_the_cut(self):
        for spare in ("In7", "In9"):
            jobs, _ = self.simulate(self.usual(spare))
            self.assertEqual({x["id"] for x in jobs["1"]["A"]["plan"]}, {"In0", "In1", "In2", "In3", spare})
        with self.assertRaises(AssertionError):
            self.simulate(self.usual("In7", "2026-07-01"))                    # a delivery on the cut-off date

    def innings(self, fold, big=1.0):
        """Held-out innings of 40 made-up ODIs with a match shock of 0.15 and an innings shock of 0.20 on the scoring axis."""
        rng = np.random.default_rng(folds.STANDARD.index(fold))
        g = pd.DataFrame({"match_id": np.repeat([f"{fold}{k}" for k in range(40)], 2), "inn": np.tile([1, 2], 40), "t": np.tile(["India", "England"], 40), "n": 300.0})
        z = np.repeat(rng.normal(0, 0.15, 40), 2) + rng.normal(0, 0.20, 80)
        g["g_rr"], g["g_ww"], g["g_rw"], g["g_wr"] = 150.0, 8.0, 0.0, 0.0
        g["vr"], g["vw"], g["vrw"] = 400.0, 8.0, 0.0
        g["rr"], g["rw"] = big * (150 * z + rng.normal(0, 20, 80)), rng.normal(0, 8 ** 0.5, 80)
        return g

    def test_a_folds_shocks_come_from_the_other_folds(self):
        from models.intl.uncertainty import sizing
        own = {}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(folds, "fold_dir", return_value=Path(tmp)), \
                mock.patch.object(sizing, "fold_innings", side_effect=lambda v, f, base=None: self.innings(f, own.get(f, 1.0))):
            Path(tmp, "resid.parquet").touch()
            L, s = odi.held_out_shocks("f2025")
            own["f2025"] = 10.0                                               # its own innings go wild: nothing changes
            self.assertEqual(odi.held_out_shocks("f2025")[0], L)
            self.assertNotEqual(odi.held_out_shocks("h2026a")[0]["L_inn"], L["L_inn"])
        self.assertEqual((len(s["folds"]), s["matches"], "f2025" in s["folds"]), (7, 280, False))
        self.assertAlmostEqual(L["L_match"][0][0], 0.15, delta=0.04)
        self.assertAlmostEqual(L["L_inn"][0][0], 0.20, delta=0.04)
        self.assertEqual(L["L_side"], [[0.0, 0.0], [0.0, 0.0]])               # one innings a side: no third shock

    def test_the_shock_run_simulates_with_the_new_sizes_and_leaves_the_folds_file_alone(self):
        sizes = {"L_match": [[0.2, 0], [0, 0.1]], "L_side": [[0, 0], [0, 0]], "L_inn": [[0.1, 0], [0, 0.3]]}
        info = {"S": {"match": np.eye(2), "inn": np.eye(2)}, "folds": ["f2025"], "matches": 9}
        with mock.patch.object(odi, "held_out_shocks", return_value=(sizes, info)):
            self.simulate(self.usual("In7"), shocks="heldout")
        self.assertEqual(self.params_used["shock"], dict(sizes, dir_r=[1.0]))
        self.simulate(self.usual("In7"))
        self.assertEqual(self.params_used["shock"], {"dir_r": [1.0]})

    def test_plans_and_orders_come_from_earlier_matches(self):
        usual = {**{f"In{k}": [2, 6, 2] for k in range(4, 9)}, **{f"Ke{k}": [2, 6, 2] for k in range(3)}}
        jobs, rows = self.simulate(self.usual("In7"), "before", usual)
        self.assertEqual({x["id"] for x in jobs["1"]["A"]["plan"]}, {f"In{k}" for k in range(4, 9)})   # not the four who bowled
        self.assertEqual(rows["planned"].tolist(), [1])                       # three known bowlers are too few for Kenya: the match's own plan
        self.assertEqual({x["id"] for x in jobs["1"]["B"]["plan"]}, {f"Ke{k}" for k in range(5)})
        own, real = self.simulate(self.usual("In7"))                          # and the batting order from its earlier matches, if it has any
        self.assertEqual(jobs["1"]["A"]["order"], [f"In{k}" for k in range(11)])
        self.assertNotEqual(own["1"]["A"]["order"], jobs["1"]["A"]["order"])
        self.assertEqual(own["1"]["B"]["order"], [f"Ke{k}" for k in (10, 9, 8, 7, 6, 5, 4, 3, 0, 1, 2)])
        self.assertEqual(jobs["1"]["B"]["order"], sorted(own["1"]["B"]["order"]))      # nothing is known of Kenya's men: not the order of the match, which is that of the list
        self.assertEqual((rows["plans"].tolist(), real["plans"].tolist(), rows["rule"].tolist()), (["before"], ["real"], [odi.RULE]))
        with self.assertRaises(ValueError):
            self.simulate(self.usual("In7"), "projected")

    def test_the_command_line_plans_from_earlier_matches_unless_told_otherwise(self):
        with mock.patch.object(odi, "simulate_fold") as run:
            odi.main(["sim", "h2026b"])
            odi.main(["sim", "h2026a", "h2026b", "--plans", "real", "--variant", "odi_sized", "--name", "x", "--n", "50"])
        self.assertEqual([c.kwargs["plans"] for c in run.call_args_list], ["before", "real", "real"])
        self.assertEqual([c.args[:4] for c in run.call_args_list][1:], [("h2026a", "odi_sized", "x", 50), ("h2026b", "odi_sized", "x", 50)])


@unittest.skipIf(odi is None, "model dependencies not installed")
class Frame(unittest.TestCase):
    """The scored table: every forecast and price must be for side A of its own match."""

    def setUp(self):
        self.sims = pd.DataFrame({"match_id": ["1", "2", "3"], "date": pd.to_datetime(["2026-01-05", "2026-01-07", "2026-01-09"]),
                                  "A": ["India", "Kenya", "India"], "B": ["Kenya", "India", "Kenya"], "team1": "Kenya", "team2": "India",
                                  "event": "tour", "season": "2026", "p_A": [0.90, 0.10, 0.80], "p_tie": 0.02, "q_A": [0.92, 0.12, 0.78], "q_tie": 0.0})
        self.elo = pd.DataFrame({"match_id": [3, 2, 1], "A": ["India", "Kenya", "India"], "elo_A": [0.7, 0.2, 0.8], "elo_cut_A": 0.5, "elo0_A": 0.6})
        self.prices = pd.DataFrame({"match_id": ["1", "2"], "state": "pre_news", "source": "kalshi", "p_team1_half": [0.15, 0.12], "age_min": 3.0})

    def frame(self, **k):
        with mock.patch.object(odi, "load_sims", side_effect=lambda fl, v, nm, base: self.sims.assign(p_A=self.sims["p_A"] - 0.05 * (nm == "proj"))):
            return odi.frame(["h2026a"], elo=k.pop("elo", self.elo), prices=self.prices, **k).set_index("match_id")

    def test_prices_and_elo_are_side_as(self):
        d = self.frame()
        np.testing.assert_allclose(d["f_pre"], [0.91, 0.11, 0.81])
        np.testing.assert_allclose(d["mkt_pre_news"], [0.85, 0.12, np.nan])   # Kenya is named first: India is 1 - 0.15
        np.testing.assert_allclose(d["elo_A"], [0.8, 0.2, 0.7])
        self.assertNotIn("elo_side_A", d)

    def test_an_elo_for_the_other_side_or_a_missing_one_is_an_error(self):
        with self.assertRaisesRegex(RuntimeError, "other way round"):
            self.frame(elo=self.elo.assign(A=["Kenya", "Kenya", "India"]))
        with self.assertRaises(RuntimeError):
            self.frame(elo=self.elo.iloc[:2])

    def test_other_runs_come_under_their_own_label(self):
        d = self.frame(also=(("proj", "odi_base", "proj"),))
        np.testing.assert_allclose(d["f_pre_proj"], d["f_pre"] - 0.05)
        np.testing.assert_allclose(d["f_toss_proj"], d["f_toss"])


if __name__ == "__main__":
    unittest.main()
