"""Market scoring of Test backtest forecasts: orientation, toss rule, consensus, costs, bets, power (synthetic data;
one check on the cached backtest skips when it is absent)."""
import unittest

import numpy as np
import pandas as pd

try:
    from models.intl.market import score as S
except ImportError:
    S = None

START = pd.Timestamp("2026-08-19 10:00", tz="UTC")


def price_row(mid, source, state, structure, team1, team2, p1=np.nan, p2=np.nan, pd_=np.nan, two=np.nan, half=np.nan,
              r1=np.nan, r2=np.nan, rd=np.nan, spread=np.nan, age=0.0):
    return dict(match_id=mid, source=source, state=state, structure=structure, team1=team1, team2=team2, start=START, age_min=age,
                p_team1=p1, p_team2=p2, p_draw=pd_, p_team1_two_way=two, p_team1_half=half, raw_team1=r1, raw_team2=r2, raw_draw=rd,
                spread=spread)


def three(mid, source, state, team1, team2, a, b, d, age=0.0, spread=np.nan):
    return price_row(mid, source, state, "three_binary", team1, team2, a, b, d, a / (a + b), a + d / 2, a, b, d, spread, age)


def two_sides(mid, source, state, team1, team2, two, implied=0.95, age=0.0):
    return price_row(mid, source, state, "two_sides_no_draw", team1, team2, two=two, r1=two * implied, r2=(1 - two) * implied, age=age)


def forecasts(rows):
    """rows: (match_id, A, B, res, (pA, pB, pD) pre-toss, (pA, pB, pD) toss-known, elo_A)."""
    out = []
    for i, (mid, a, b, res, p, q, e) in enumerate(rows):
        r = dict(match_id=mid, date=pd.Timestamp("2026-01-01") + pd.Timedelta(days=7 * i), A=a, B=b, res=res, fold="h2026a", elo_A=e)
        r.update({f"m|p_{k}": v for k, v in zip(("A", "B", "draw"), p)})
        r.update({f"m|q_{k}": v for k, v in zip(("A", "B", "draw"), q)})
        out.append(r)
    return pd.DataFrame(out)


@unittest.skipIf(S is None, "model dependencies not installed")
class Orient(unittest.TestCase):
    def test_flip_to_side_a_and_toss_rule(self):
        F = forecasts([("1", "India", "England", "A", (0.5, 0.3, 0.2), (0.5, 0.3, 0.2), 0.6)])
        p = pd.DataFrame([three("1", "polymarket", "close", "England", "India", 0.3, 0.5, 0.2, age=60),
                          three("1", "polymarket", "h24", "England", "India", 0.3, 0.5, 0.2, age=0),
                          three("1", "kalshi", "close", "England", "India", 0.3, 0.5, 0.2, age=300),
                          two_sides("1", "betfair", "close", "England", "India", 0.4)])
        o = S.orient(p, F)
        pm = o[(o.source == "polymarket") & (o.state == "close")].iloc[0]
        self.assertAlmostEqual(pm.pA, 0.5)
        self.assertAlmostEqual(pm.pB, 0.3)
        self.assertAlmostEqual(pm.two, 0.5 / 0.8)
        self.assertAlmostEqual(pm.half, 0.6)
        self.assertAlmostEqual(pm.rA, 0.5)
        self.assertFalse(pm.toss)                                 # a Polymarket bucket an hour old has not seen the toss
        self.assertTrue(o[(o.source == "kalshi")].iloc[0].toss)   # a standing Kalshi quote has
        self.assertFalse(o[o.state == "h24"].toss.any())
        self.assertAlmostEqual(o[o.source == "betfair"].iloc[0].two, 0.6)

    def test_wrong_sides_refused(self):
        F = forecasts([("1", "India", "England", "A", (0.5, 0.3, 0.2), (0.5, 0.3, 0.2), 0.6)])
        with self.assertRaises(ValueError):
            S.orient(pd.DataFrame([three("1", "kalshi", "close", "India", "Pakistan", 0.5, 0.3, 0.2)]), F)


@unittest.skipIf(S is None, "model dependencies not installed")
class Consensus(unittest.TestCase):
    def test_median_two_way_and_draw_and_toss_filter(self):
        F = forecasts([("1", "India", "England", "A", (0.5, 0.3, 0.2), (0.5, 0.3, 0.2), 0.6)])
        p = pd.DataFrame([three("1", "kalshi", "close", "India", "England", 0.48, 0.32, 0.20),
                          two_sides("1", "betfair", "close", "India", "England", 0.70),
                          two_sides("1", "pinnacle", "close", "India", "England", 0.62),
                          three("1", "polymarket", "close", "India", "England", 0.20, 0.60, 0.20, age=400)])   # stale: left out
        c = S.consensus(S.orient(p, F)).iloc[0]
        self.assertAlmostEqual(c.two, 0.62)                       # median of 0.60, 0.70, 0.62
        self.assertAlmostEqual(c.pD, 0.20)
        self.assertAlmostEqual(c.pA + c.pB + c.pD, 1.0)
        self.assertAlmostEqual(c.pA, 0.8 * 0.62)
        self.assertTrue(c.toss)
        self.assertEqual(c.sources, "betfair+kalshi+pinnacle")

    def test_books_on_one_feed_count_once(self):
        F = forecasts([("1", "India", "England", "A", (0.5, 0.3, 0.2), (0.5, 0.3, 0.2), 0.6)])
        p = pd.DataFrame([two_sides("1", b, "h24", "India", "England", 0.70) for b in ("unibet", "betrivers", "prolineplus", "leovegas")] +
                         [two_sides("1", "pinnacle", "h24", "India", "England", 0.60),
                          three("1", "ladbrokes", "h24", "India", "England", 0.44, 0.36, 0.20),
                          three("1", "coral", "h24", "India", "England", 0.44, 0.36, 0.20),
                          three("1", "kalshi", "h24", "India", "England", 0.48, 0.32, 0.30 - 0.10)])
        o = S.orient(p, F)
        self.assertEqual(o.set_index("source")["feed"].to_dict()["prolineplus"], "kambi")
        c = S.consensus(o).iloc[0]
        self.assertEqual(c.feeds, 4)                              # kambi, pinnacle, entain, kalshi
        self.assertAlmostEqual(c.two, 0.60)                       # median of 0.70, 0.60, 0.55, 0.60; not the Kambi 0.70
        self.assertAlmostEqual(S.fair_value(o, "A"), 0.46)        # entain 0.44 and kalshi 0.48, each once

    def test_fair_value_of_half_payoff(self):
        g = pd.DataFrame([dict(structure="three_binary", pA=0.5, pB=0.3, pD=0.2, half=0.6),
                          dict(structure="two_way_half", pA=np.nan, pB=np.nan, pD=np.nan, half=0.64)])
        self.assertAlmostEqual(S.fair_value(g, "A_half"), 0.62)
        self.assertAlmostEqual(S.fair_value(g, "B_half"), 0.38)
        self.assertAlmostEqual(S.fair_value(g, "draw"), 0.2)


@unittest.skipIf(S is None, "model dependencies not installed")
class Costs(unittest.TestCase):
    def test_venue_costs(self):
        self.assertAlmostEqual(S.cost("pinnacle", 0.5), 0.5)
        self.assertAlmostEqual(S.cost("betfair", 0.5), 1 / (1 + 0.95))          # evens, 5% commission on the win
        self.assertAlmostEqual(S.cost("polymarket", 0.5), 0.5 + S.POLY_HALF_SPREAD)
        self.assertAlmostEqual(S.cost("kalshi", 0.5, 0.02), 0.51 + 0.07 * 0.51 * 0.49)
        self.assertLessEqual(S.cost("polymarket", 0.995), S.MAX_PRICE)

    def test_bookmaker_costs_its_odds_and_unknown_sources_are_refused(self):
        self.assertAlmostEqual(S.cost("prolineplus", 0.55), 0.55)
        self.assertAlmostEqual(S.cost("draftkings", 0.55), 0.55)
        with self.assertRaises(ValueError):
            S.cost("somewhere", 0.5)

    def test_draw_no_bet_payoff(self):
        self.assertEqual(S.payoff("A_dnb", 0.6).tolist(), [1.0, 0.0, 0.6])       # the stake comes back on a draw
        self.assertEqual(S.payoff("B", 0.6).tolist(), [0.0, 1.0, 0.0])
        g = pd.DataFrame([dict(structure="three_binary", pA=0.5, pB=0.3, pD=0.2, half=0.6)])
        self.assertAlmostEqual(S.fair_value(g, "A_dnb", 0.6), 0.5 + 0.2 * 0.6)
        self.assertAlmostEqual(S.kelly([0.5, 0.3, 0.2], S.payoff("A_dnb", 0.5), 0.5), 0.25, places=3)   # (0.5 - 0.3) / 0.8 at evens

    def test_kelly(self):
        self.assertAlmostEqual(S.kelly([0.6, 0.4, 0.0], (1, 0, 0), 0.5), 0.2, places=3)
        self.assertEqual(S.kelly([0.4, 0.6, 0.0], (1, 0, 0), 0.5), 0.0)

    def test_half_loss(self):
        ll, br = S.losses("half", [0.5], ["draw"])
        self.assertAlmostEqual(ll[0], np.log(2))
        self.assertAlmostEqual(br[0], 0.0)


@unittest.skipIf(S is None, "model dependencies not installed")
class Betting(unittest.TestCase):
    def setUp(self):
        self.F = forecasts([("1", "India", "England", "A", (0.70, 0.20, 0.10), (0.72, 0.18, 0.10), 0.7),
                            ("2", "India", "England", "B", (0.30, 0.50, 0.20), (0.30, 0.50, 0.20), 0.4)])
        self.p = pd.DataFrame([
            three("1", "kalshi", "h24", "India", "England", 0.50, 0.30, 0.20, spread=0.02),
            two_sides("1", "pinnacle", "h24", "India", "England", 0.55, implied=0.96),
            three("1", "kalshi", "close", "India", "England", 0.56, 0.26, 0.18, spread=0.02),
            three("2", "polymarket", "h24", "India", "England", 0.30, 0.50, 0.20),
            three("2", "polymarket", "close", "India", "England", 0.30, 0.50, 0.20, age=200)])

    def test_best_venue_payoff_and_clv(self):
        o = S.orient(self.p, self.F)
        o = pd.concat([o, S.consensus(o)], ignore_index=True)
        B = S.bets(o, self.F, ["m"])
        b = B[(B.state == "h24") & (B.match_id == "1") & (B.edge_min == 0.0)].iloc[0]
        kal = S.cost("kalshi", 0.50, 0.02)
        pin = 0.55 * 0.96
        self.assertEqual(b.payoff, "A")
        self.assertEqual(b.source, "kalshi" if kal < pin else "pinnacle")
        self.assertAlmostEqual(b.price, min(kal, pin))
        self.assertAlmostEqual(b.ret, 1 / b.price - 1)
        self.assertAlmostEqual(b.fair_close, 0.56)
        self.assertAlmostEqual(b.move, 0.06)
        self.assertAlmostEqual(b.clv, 0.56 / b.price - 1)
        self.assertGreater(b.kelly_f, 0)
        self.assertLessEqual(b.kelly_f, S.KELLY_CAP)
        # match 2: the model agrees with the price, no bet; its stale close is not bet with the toss-known forecast
        self.assertFalse(((B.match_id == "2") & (B.state == "close")).any())
        self.assertFalse(((B.match_id == "2") & (B.edge_min == 0.03)).any())

    def test_draw_no_bet_bet_settles_at_the_stake_on_a_draw(self):
        F = forecasts([("1", "India", "England", "draw", (0.60, 0.20, 0.20), (0.60, 0.20, 0.20), 0.7)])
        p = pd.DataFrame([price_row("1", "draftkings", "h24", "draw_no_bet", "India", "England", two=0.625, r1=0.66, r2=0.40),
                          three("1", "kalshi", "close", "India", "England", 0.52, 0.28, 0.20, spread=0.02)])
        o = S.orient(p, F)
        B = S.bets(pd.concat([o, S.consensus(o)], ignore_index=True), F, ["m"])
        b = B[(B.state == "h24") & (B.edge_min == 0.0)].iloc[0]
        self.assertEqual((b.payoff, b.source), ("A_dnb", "draftkings"))
        self.assertAlmostEqual(b.edge, 0.60 + 0.20 * 0.66 - 0.66)
        self.assertAlmostEqual(b.ret, 0.0)                         # drawn: stake back
        self.assertAlmostEqual(b.fair_close, 0.52 + 0.20 * 0.66)

    def test_run_writes_every_table(self):
        r = S.run(self.F, self.p, ["m"], n_boot=50)
        for k in ("accuracy", "calibration", "information", "betting", "bets", "movement", "power", "coverage", "bet_mix"):
            self.assertIn(k, r)
        self.assertTrue(len(r["accuracy"]))
        self.assertTrue(len(r["betting"]))


@unittest.skipIf(S is None, "model dependencies not installed")
class Power(unittest.TestCase):
    def test_sample_size_formula(self):
        self.assertEqual(S.n_needed(1.0, S.Z80), 1.0)
        self.assertAlmostEqual(S.mde(0.3, 100), S.Z80 * 0.03)
        self.assertAlmostEqual(S.n_needed(0.3, 0.01), np.ceil((S.Z80 * 30) ** 2))


@unittest.skipIf(S is None, "model dependencies not installed")
class Cached(unittest.TestCase):
    def test_on_the_backtest_if_present(self):
        from models.intl.backtest import folds
        from models.intl.market.prices import OUT
        need = [folds.fold_dir("baseline", f) / "sim_unc_fix_lofo.parquet" for f in folds.FOLDS] + [OUT / "prices.csv.gz",
                                                                                                    folds.BASE / "elo.parquet"]
        if not all(p.exists() for p in need):
            self.skipTest("cached backtest simulations or prices absent")
        try:
            F = S.load_forecasts(["baseline:unc_fix_lofo"])
        except ImportError:
            self.skipTest("no parquet reader installed")
        r = S.run(F, S.load_prices(state=None), ["baseline:unc_fix_lofo"], n_boot=50)
        c = r["coverage"].set_index(["state", "source"])
        self.assertEqual(c.loc[("close", "consensus"), "matches"], 44)
        self.assertEqual(c.loc[("h24", "consensus"), "matches"], 40)


if __name__ == "__main__":
    unittest.main()
