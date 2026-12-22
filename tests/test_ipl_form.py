"""The IPL season corrections (models/ipl/form.py): deliveries priced as the simulator prices them, nothing from the match's
own day or later, and ratings moved by the size asked for."""
# %% imports
import unittest
from unittest import mock

import numpy as np
import pandas as pd

from models.ipl import form
from models.ipl.config import EXPORT, TIERS
from models.ipl.sim import Params

EX = dict(wide_mean=1.2, nb_bat_mean=1.0, ro_runs_mean=0.4, bye_mean=1.5)
RUNS = np.array([0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 6], float)


# %% one delivery at a time, written out as the simulator's loop has it
def slow(P, r, ex):
    env, inn, ph = P.raw["default_env"], r.innings, r.phase
    a, w = P.batter(r.batter), P.bowler(r.bowler)
    v = P.raw["venues"].get(r.venue) or P.raw["venue_neutral"]
    eph = P.env_phase.get(env)
    z = P.base[inn - 1, r.over, min(r.wkts_before, 7)] + P.env[env] + np.asarray(v["base"], float)
    if eph is not None:
        z = z + (eph[inn - 1][ph] if eph.ndim == 3 else eph[ph])
    z = z + (np.asarray(v["i2"]) if inn == 2 else 0) + (np.asarray(v["spin"]) if w.get("spin") else 0)
    z = z + P.sub[w["sub"]] + P.sub_phase[w["sub"]][ph] + np.asarray(w["b"]) + np.asarray(a["b"])
    z = z + {0: np.asarray(w["pp"]) + np.asarray(a["pp"]), 2: np.asarray(w["de"]) + np.asarray(a["de"])}.get(ph, 0)
    z = z + (np.asarray(a["sp"]) if w.get("spin") else 0) + (np.asarray(a["ea"]) if r.bf_before < P.early_bf else 0)
    z = z + (P.sub_lhb[w["sub"]] + np.asarray(w["lh"]) if a.get("hand") == "L" else 0)
    z = z + np.asarray((a.get("ty") or {}).get(w["sub"], 0))
    z = z + P.bf[ph, [i for i, e in enumerate(P.bf_edges) if r.bf_before >= e][-1]]
    if inn == 2:
        rate = (r.target - r.score_before) * 6 / max(120 - r.legal_before, 1)
        rb = min(sum(rate >= e for e in P.rrr_edges), 7)
        z = z + P.chase[ph, rb]
        if P.chase_hi is not None and rate >= 20:
            z = z + P.chase_hi[ph, int(rate >= 24)]
        if P.chase_w is not None:
            left = 10 - r.wkts_before
            z = z + P.chase_w[ph, rb, 0 if left <= 3 else 1 if left <= 6 else 2]
    p = np.exp(z - z.max())
    p /= p.sum()
    C = form.C
    return (p @ RUNS + p[C["wide"]] * ex["wide_mean"] + p[C["noball"]] * (1 + ex["nb_bat_mean"])
            + p[C["runout"]] * ex["ro_runs_mean"] + p[C["byes"]] * ex["bye_mean"])


def deliveries(P, n=400, seed=3):
    rng = np.random.default_rng(seed)
    over, inn = rng.integers(0, 20, n), rng.integers(1, 3, n)
    bats, bowls, grounds = (list(P.raw[k])[:60] + ["nobody"] for k in ("batters", "bowlers", "venues"))
    return pd.DataFrame(dict(innings=inn, over=over, phase=np.select([over < 6, over < 15], [0, 1], 2), wkts_before=rng.integers(0, 10, n),
                             bf_before=rng.integers(0, 60, n), legal_before=over * 6 + rng.integers(0, 6, n),
                             score_before=rng.integers(0, 150, n), target=np.where(inn == 2, rng.integers(150, 230, n), np.nan),
                             batter=rng.choice(bats, n), bowler=rng.choice(bowls, n), venue=rng.choice(grounds, n)))


def season(days=8, per=60, seed=5):
    """A made-up season: a delivery scores 1.4 on average, 0.5 more for "good", with nothing expected of either."""
    rng = np.random.default_rng(seed)
    n = days * per
    d = pd.DataFrame(dict(match_id=np.repeat(np.arange(days), per).astype(str), innings=np.tile([1, 2], n // 2),
                          date=np.repeat(pd.date_range("2024-04-01", periods=days), per), phase=np.tile([0, 1, 2], n // 3),
                          batter=rng.choice(["good", "plain", "other"], n), bowler=rng.choice(["x", "y"], n), x=1.4, year=2024))
    d["runs_total"] = rng.poisson(1.4 + 0.5 * (d["batter"] == "good"))
    return d


def covariates(ids, **over):
    c = pd.DataFrame(0.0, index=ids, columns=["career_balls_faced", "career_balls_bowled", *(f"{w}_tier_{t}" for w in ("bat", "bowl") for t in TIERS)])
    c[["career_balls_faced", "career_balls_bowled"]] = 1000.0
    for k, v in over.items():
        c[k] = pd.Series(v).reindex(ids).fillna(c[k])
    return c


# %% tests
class Pricing(unittest.TestCase):
    def test_every_term_matches_the_simulator(self):
        P = Params.load(EXPORT / "sim_params.json")
        b = deliveries(P)
        want = np.array([slow(P, r, EX) for r in b.itertuples()])
        np.testing.assert_allclose(form.expected_runs(P, b, EX), want, rtol=1e-10)


class Corrections(unittest.TestCase):
    ZERO = dict(bat=np.zeros(5), bowl=np.zeros(5))

    def setUp(self):
        p = mock.patch.object(form, "countries", lambda: pd.Series({"away": "Australia"}))
        p.start()
        self.addCleanup(p.stop)

    def test_groups(self):
        c = covariates(["new", "some", "away", "smat"], career_balls_faced={"new": 59, "some": 60, "away": 199, "smat": 200},
                       bat_tier_india_dom={"new": 0.9, "smat": 0.75}, bat_tier_dom={"smat": 0.1}, bat_tier_top_fr={"smat": 0.15})
        np.testing.assert_allclose(form.group_rows(["new", "some", "away", "smat", "unseen"], c, "bat"),
                                   [[1, 0, 0, 0, 0], [0, 1, 0, 0, 0], [0, 0, 1, 0, 0], [0, 0, 0, 0.75, 0.25], [1, 0, 0, 0, 0]])

    def test_only_earlier_days_count(self):
        d, c = season(), covariates(["good", "plain", "other", "x", "y"])
        whole = form.Form(2024, d, c, self.ZERO).before("2024-04-05")
        late = d.assign(runs_total=np.where(d["date"] >= "2024-04-05", 6, d["runs_total"]))        # the day itself, and after
        again = form.Form(2024, late, c, self.ZERO).before("2024-04-05")
        self.assertEqual([whole[0]("good"), whole[2]], [again[0]("good"), again[2]])
        bat, bowl, level = form.Form(2024, d, c, self.ZERO).before("2024-04-01")
        self.assertEqual((bat("good"), bowl("x"), level), (0.0, 0.0, 0.0))

    def test_a_batters_own_miss_is_shrunk_and_the_level_kept_apart(self):
        d, c = season(days=60), covariates(["good", "plain", "other", "x", "y"])
        bat, _, level = form.Form(2024, d, c, self.ZERO).before("2024-12-31")
        n = (d["batter"] == "good").sum()
        r = d["runs_total"] - d["x"]
        cell = r.groupby([d["innings"], d["phase"]]).transform("mean")
        self.assertAlmostEqual(bat("good"), (r - cell)[d["batter"] == "good"].sum() / (n + form.BAT_PRIOR))
        self.assertAlmostEqual(level, r.sum() / (len(d) + form.LEVEL_PRIOR))
        self.assertGreater(bat("good"), 0.1)
        self.assertEqual(bat("nobody"), 0.0)

    def test_groups_come_from_other_seasons(self):
        ids = ["good", "plain", "other", "x", "y"]
        c = covariates(ids, career_balls_faced={"good": 10.0})
        self.assertTrue((form.group_offsets([], {})["bat"] == 0).all())
        g = form.group_offsets([season(days=300)], {2024: c})
        self.assertGreater(g["bat"][0], 0.3)                    # men with under 60 deliveries: half a run more than expected
        self.assertLess(np.abs(g["bat"][1:]).max(), 1e-9)       # nobody is in the other groups
        f = form.Form(2025, season().assign(year=2025), c, g)
        bat, _, _ = f.before("2024-04-01")
        self.assertAlmostEqual(bat("good"), g["bat"][0])
        self.assertAlmostEqual(bat("a man the fold never saw"), g["bat"][0])
        self.assertEqual(bat("plain"), 0.0)


class Applied(unittest.TestCase):
    def test_a_correction_moves_scoring_by_its_size(self):
        P = Params.load(EXPORT / "sim_params.json")
        b = deliveries(P, 3000)
        b = b[b["innings"] == 1].reset_index(drop=True)
        x = form.expected_runs(P, b, EX)
        # the size of one unit of the scoring direction, measured as a fold does: runs a delivery for a small step
        step = form.Adjusted(P, lambda p: 0.01, lambda p: 0.0, 0.0, 1.0)
        unit = (form.expected_runs(step, b, EX) - x).mean() / 0.01
        for bat, bowl, level in ((0.1, 0, 0), (0, 0.1, 0), (0, 0, 0.1), (0.05, 0.03, 0.02)):
            Q = form.Adjusted(P, lambda p, v=bat: v, lambda p, v=bowl: v, level, unit)
            self.assertAlmostEqual((form.expected_runs(Q, b, EX) - x).mean(), 0.1, delta=0.01)
        self.assertTrue(np.allclose(form.expected_runs(P, b, EX), x), "the file itself must not change")


if __name__ == "__main__":
    unittest.main()
