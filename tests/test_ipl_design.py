"""The T20 design with sized priors (models/ipl/design.py): what it reads of a delivery, the rows it makes, and a fit taken through to the
simulator."""
import contextlib
import io
import json
import pickle
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from models.ipl.config import CLASSES, FRANCHISE, REF, STATIC, TIERS, twelve
from models.ipl.prep import AGE_LABELS, BF_EDGES, EXP_LABELS, RRR_EDGES, bucket, home_sides, of_delivery

try:
    from models.intl.fit import RANDOM, forecast_part
    from models.ipl import design, final_fit, parity, ratings
    from models.ipl.fit import design_opts, fit_model, indices
    from models.ipl.holdout import forecast
    from models.ipl.sim import Params, sim_match
except ImportError:                                                           # numba is not in the locked test requirements
    design = None

CHANCE = np.array([.04, .01, .02, .05, .01, .33, .34, .06, .01, .08, .05])
SUBTYPE = ["pace_R", "OB", "pace_L", "LB", "SLA", "pace_R"]                   # of each side's six bowlers


def league(seasons=(2019, 2020), matches=10, seed=0):
    """Made-up IPL deliveries with every column the design reads: sides A to D, whose men bat in the order of their numbers and whose last
    six bowl. A side plays at its own ground when it is named first."""
    rng, rows = np.random.default_rng(seed), []
    for y in seasons:
        for g in range(matches):
            a, b = rng.choice(list("ABCD"), 2, replace=False)
            target = np.nan
            for inn, (bat, bowl) in enumerate(((a, b), (b, a)), 1):
                score, down, legal, two, faced, own = 0, 0, 0, [0, 1], np.zeros(12, int), np.zeros(12, int)
                while legal < 120 and down < 10 and not score >= target:
                    over, (s, n) = legal // 6, two
                    c = str(rng.choice(CLASSES, p=CHANCE))
                    made = {"r1": 1, "r2": 2, "r3": 3, "r4": 4, "r6": 6}.get(c, 0)
                    k = 5 + (over % 6)
                    rows.append((f"{y}{g:02d}", pd.Timestamp(f"{y}-04-01") + pd.Timedelta(days=g), f"IPL|{y}", str(y), f"ground {a}", inn, over, legal, down, faced[s],
                                 own[s], score, target, f"{bat}{s}", f"{bat}{n}", f"{bowl}{k}", SUBTYPE[k - 5], s + 1, c, bat, bowl))
                    score, faced[s], own[s] = score + made + (c in ("wide", "noball", "byes")), faced[s] + (c != "wide"), own[s] + made
                    legal += c not in ("wide", "noball")
                    if c in ("wicket", "runout"):
                        down += 1
                        two[0] = down + 1
                    two = two[::-1] if made % 2 else two
                    two = two[::-1] if legal % 6 == 0 and c not in ("wide", "noball") else two
                target = score + 1
    f = pd.DataFrame(rows, columns=["match_id", "date", "comp_season", "season", "venue", "inn", "over", "legal_before", "wkts_before", "bf_before", "brun_before",
                                    "score_before", "target", "batter", "non_striker", "bowler", "bowl_subtype", "bat_pos", "cls", "bat_team", "bowl_team"])
    f["comp"], f["legal"], f["y"] = "IPL", ~f["cls"].isin(["wide", "noball"]), f["cls"].map({c: i for i, c in enumerate(CLASSES)})
    f["target"] = f["target"].where(f["inn"] == 2)
    f["bowl_spin"], f["bat_hand"] = f["bowl_subtype"].isin(["OB", "LB", "SLA"]), np.where(f["batter"].str[1:].astype(int) % 3 == 0, "L", "R")
    f["phase"], f["bf_b"] = np.select([f["over"] < 6, f["over"] < 15], [0, 1], 2), bucket(f["bf_before"].to_numpy(), BF_EDGES)
    f["rrr"] = (f["target"] - f["score_before"]) * 6 / np.maximum(120 - f["legal_before"], 1)
    f["rrr_b"] = np.where(f["inn"] == 2, bucket(f["rrr"].fillna(8).to_numpy(), RRR_EDGES), -1)
    f["exp_bat_row"], f["exp_bowl_row"], f["age_bat_b"], f["age_bowl_b"] = 0, 1, 2, len(AGE_LABELS) - 1
    f["bat_home"], f["bowl_home"] = (f["venue"].str[-1] == f[c] for c in ("bat_team", "bowl_team"))
    f["franchise"] = f["match_id"].astype(int) % 2 == 0        # as if every other match came from another kind of league
    return f.assign(**of_delivery(f))


def index(f):
    """As fit_model has it: the IPL is a league like the others."""
    *a, comps, seasons = indices(f)
    return (*a, sorted({*comps, "IPL"}), seasons)


def men(f):
    """What prep.player_covariates and prep.load_styles say of the men of league()."""
    ids = sorted(set(f["batter"]) | set(f["bowler"]) | set(f["non_striker"]))
    cov = pd.DataFrame({"now_bat": [min(int(p[1:]) // 2, 6) for p in ids], "now_bowl": 1, "exp_bat": 0, "exp_bowl": 1, "dob": pd.NaT}, index=ids)
    for t, side in ((t, s) for t in TIERS for s in ("bat", "bowl")):
        cov[f"{side}_tier_{t}"] = 0.25 if t in TIERS[:2] else 0.0
    kind = f.drop_duplicates("bowler").set_index("bowler")["bowl_subtype"].reindex(ids)
    styles = pd.DataFrame({"bat_hand": ["L" if int(p[1:]) % 3 == 0 else "R" for p in ids], "bowl_subtype": kind.fillna("pace_U"),
                           "bowl_group": np.where(kind.isin(["OB", "LB", "SLA"]), "spin", "pace")}, index=ids)
    return cov, styles


class OfTheDelivery(unittest.TestCase):
    def test_nothing_of_a_later_match_is_read(self):
        f = league()
        early = f[f["date"] <= f["date"].unique()[7]]
        cols = ["bat_pos_mean", "role_bat_row", "role_ns_row", "since_w", "over_had", "bowl_opm", "role_bowl_row", "free_hit", "bowl_legal_before"]
        again = pd.DataFrame(of_delivery(early.drop(columns=cols)), index=early.index)
        pd.testing.assert_frame_equal(again[cols], early[cols])

    def test_the_side_at_home_is_the_one_that_mostly_plays_there(self):
        m = pd.DataFrame([("1", "g1", "A", "B"), ("2", "g1", "C", "A"), ("3", "g1", "A", "D"), ("4", "g2", "A", "B"), ("5", "g2", "C", "D"), ("6", "g2", "B", "C"),
                          ("7", "g3", "D", "A")], columns=["match_id", "venue", "team1", "team2"]).assign(comp="IPL", comp_season="IPL|2024")
        abroad = m.assign(comp="T20I", comp_season="T20I|2024", match_id="i" + m["match_id"])
        last = pd.DataFrame([("8", "g1", "B", "C", "Qualifier 1"), ("9", "g1", "D", "A", "Final"), ("10", "g3", "D", "B", "Eliminator"), ("11", "g3", "B", "D", "Semi Final")],
                            columns=["match_id", "venue", "team1", "team2", "stage"]).assign(comp="IPL", comp_season="IPL|2024")
        home = home_sides(pd.concat([m, abroad, last]).fillna({"stage": ""})).dropna()
        # g2 has no such side, g3 too few matches, internationals none; a knock-out between two others leaves the ground's side as it is
        self.assertEqual(home.to_dict(), {"1": "A", "2": "A", "3": "A", "9": "A"})

    def test_a_side_keeps_its_ground_when_others_are_moved_there(self):
        """Delhi and Jaipur in 2025: half the matches are enough at a ground that was the side's the season before."""
        rows = [(y, "g1", "A", o) for y, o in ((2024, "B"), (2024, "C"), (2024, "D"), (2025, "B"), (2025, "C"))] + [(2025, "g1", "C", "D"), (2025, "g1", "B", "D")]
        rows += [(2026, "g1", "A", "B"), (2026, "g1", "C", "D"), (2026, "g1", "A", "D"), (2025, "g2", "B", "A"), (2025, "g2", "B", "C"), (2025, "g2", "C", "D")]
        m = pd.DataFrame(rows, columns=["year", "venue", "team1", "team2"]).assign(comp="IPL", stage="")
        m["comp_season"], m["match_id"] = "IPL|" + m["year"].astype(str), [str(k) for k in range(len(m))]
        # 2026 is a season after one in which it was not the ground's by the count of 80%
        self.assertEqual(home_sides(m).dropna().to_dict(), {str(k): "A" for k in range(5)})


    def test_leagues_and_dates_with_twelve_men_a_side(self):
        self.assertEqual([twelve("IPL", d) for d in ("2022-05-29", "2023-04-01", "2027-04-01")], [False, True, True])
        comp = pd.Series(["SMA", "SMA", "SMA", "T20I", "ILT"])
        self.assertEqual(twelve(comp, pd.to_datetime(["2021-11-04", "2023-11-01", "2024-12-01", "2023-11-01", "2024-01-20"])).tolist(), [False, True, False, False, True])
        self.assertTrue({"IPL", "BBL", "BPL"} <= FRANCHISE and not {"T20I", "SMA", "NTB"} & FRANCHISE)


@unittest.skipIf(design is None, "model dependencies not installed")
class Level(unittest.TestCase):
    """What a league season adds to every ball (ratings.Model.season)."""

    def setUp(self):
        M, self.at = ratings.Model.__new__(ratings.Model), 0
        M.sized, M.comps, M.blocks = True, ["BBL", "IPL"], {}
        M.ends = {"IPL|2021": "2021-05-30", "IPL|2022": "2022-05-29", "BBL|2022/23": "2023-02-04"}
        seasons, years = sorted(M.ends), ["2021", "2022", "2023"]
        for name, labels in (("cs", seasons), ("cs_ph", [f"{s}_p{p}" for s in seasons for p in (0, 2)]), ("comp", M.comps), ("comp_ph", [f"{c}_p{p}" for c in M.comps for p in (0, 2)]),
                             ("gs", years), ("gs_ph", [f"{y}_p{p}" for y in years for p in (0, 2)]), ("twelve", ["all", "p0", "p2"])):
            M.blocks[name] = (self.at, labels, "l0")
            self.at += len(labels)
        M.W = np.random.default_rng(0).normal(size=(self.at, 11))
        self.M, self.row = M, lambda b, label: M.blk(b)[M.blocks[b][1].index(label)]

    def test_a_season_to_come_is_like_the_leagues_last_in_the_last_year_seen(self):
        add = lambda season, year, more: [self.row("cs", season) + self.row("comp", "IPL") + self.row("gs", year) + (self.row("twelve", "all") if more else 0),
                                          *(self.row("cs_ph", f"{season}_{p}") + self.row("comp_ph", f"IPL_{p}") + self.row("gs_ph", f"{year}_{p}")
                                            + (self.row("twelve", p) if more else 0) for p in ("p0", "p2"))]
        np.testing.assert_allclose(self.M.season("IPL|2022"), add("IPL|2022", "2022", False))
        np.testing.assert_allclose(self.M.season("IPL|2023"), add("IPL|2022", "2023", True))         # and it is the first with twelve a side
        np.testing.assert_allclose(self.M.season("IPL|2026"), add("IPL|2022", "2023", True))
        self.assertEqual((self.M.seen("BBL|2023/24"), self.M.seen("IPL|2021")), ("BBL|2022/23", "IPL|2021"))


@unittest.skipIf(design is None, "model dependencies not installed")
class Rows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = league()
        cls.cov, cls.styles = men(cls.f)
        cls.lam = final_fit.best_hyper(STATIC / "hyper_t20.json")[1]
        cls.opts, cls.idx = design_opts(cls.f, cls.lam), index(cls.f)
        cls.D, cls.X = design.build(cls.f, cls.cov, *cls.idx, cls.opts)

    def block(self, name, X=None):
        o, labels, _ = self.D.blocks[name]
        return (self.X if X is None else X)[:, o:o + len(labels)].toarray(), labels

    def test_every_ball_has_one_row_of_each_block_that_covers_the_match(self):
        for b in ("level", "io", "ipw", "cell", "bf", "sub", "gs", "comp", "cs", "venue", "bat", "bowl", "bat_role", "bowl_role", "bat_exp", "bowl_age", "had"):
            np.testing.assert_array_equal(self.block(b)[0].sum(1), 1, err_msg=b)
        for b in self.D.blocks:
            if not b.endswith("_tier"):
                self.assertLessEqual(self.block(b)[0].sum(1).max(), 1, b)
        self.assertEqual(set(self.D.blocks) >= {"since", "pair", "farm", "mark", "fresh", "ev", "ha", *(b for b, k in RANDOM.items() if k in self.lam)}, True)

    def test_events_belong_to_the_right_balls(self):
        ev, f = self.block("ev")[0], self.f
        before = f.assign(prev=f.groupby(["match_id", "inn"])["cls"].shift())
        plain = before["prev"].notna() & (before["prev"] != "wide")            # after a wide a free hit stands
        np.testing.assert_array_equal(ev[plain, 0], before["prev"][plain] == "noball")
        np.testing.assert_array_equal(ev[:, 1], (f["inn"] == 1) & (f["legal_before"] == 119))
        own, other = self.block("re_fmatch"), self.block("re_match")                     # a match swings as those of its kind of league do
        np.testing.assert_array_equal(own[0].sum(1), f["franchise"])
        np.testing.assert_array_equal(other[0].sum(1), ~f["franchise"])
        self.assertEqual(sorted(own[1] + other[1]), sorted(f["match_id"].unique()))
        own, other = self.block("re_finn"), self.block("re_inn")                         # and an innings as well
        np.testing.assert_array_equal(own[0].sum(1), f["franchise"])
        np.testing.assert_array_equal(other[0].sum(1), ~f["franchise"])
        self.assertEqual(sorted(own[1] + other[1]), sorted({f"{m}|{i}" for m, i in zip(f["match_id"], f["inn"])}))
        self.assertEqual(self.block("twelve")[0].sum(), 0)
        late = design.build(f.assign(date=f["date"] + pd.Timedelta(days=1600)), self.cov, *self.idx, self.opts)[1]
        np.testing.assert_array_equal(self.block("twelve", late)[0], np.stack([np.ones(len(f)), f["phase"] == 0, f["phase"] == 2], 1))
        ha = self.block("ha")[0]
        np.testing.assert_array_equal(ha[:, 0], f["venue"].str[-1] == f["bat_team"])
        self.assertTrue((ha.sum(1) <= 1).all())

    def test_men_who_change_have_a_row_a_year_and_a_forecast_what_is_left_of_the_last(self):
        lam = {**self.lam, "fade": 5.0}
        D, X = design.build(self.f, self.cov, *self.idx, design_opts(self.f, lam))
        o, labels, _ = D.blocks["bat_was"]
        i, j = X[:, o:o + len(labels)].nonzero()
        self.assertEqual(i.tolist(), list(range(len(self.f))))
        years = np.where(self.f["date"].dt.year == 2020, "|01", "|02")                                 # the fit ends with the season of 2020
        self.assertEqual([labels[k] for k in j], (self.f["batter"] + years).tolist())
        W = np.random.default_rng(0).normal(size=(D.p, 10))
        g = forecast_part(dict(W=W, p=D.p, blocks=D.blocks, idx={}, lam=lam))
        D2, X2 = design.build(self.f, self.cov, *self.idx, design_opts(self.f, g["lam"]))
        for i, p in enumerate(self.idx[0]):
            last = next(y for y in (1, 2) if f"{p}|0{y}" in labels)                                    # not everybody played in 2020
            both = W[D.blocks["bat"][0] + i] + np.exp(-(last - 0.25) / 5) * W[o + labels.index(f"{p}|0{last}")]
            np.testing.assert_allclose(g["W"][D2.blocks["bat"][0] + i], both)
        self.assertEqual((X2.shape[1], {k: v[0] for k, v in D2.blocks.items()}), (len(g["W"]), {k: v[0] for k, v in g["blocks"].items()}))

    def test_men_and_grounds_the_fit_has_not_met_have_no_row_and_a_year_to_come_is_like_the_last(self):
        g = self.f.tail(50).assign(batter="new", bowler="man", venue="elsewhere", date=pd.Timestamp("2031-04-01"), comp_season="IPL|2031")
        X = design.build(g, self.cov, *self.idx, self.opts)[1]
        for b in ("bat", "bat_spin", "bowl", "bowl_pp", "venue", "cs"):
            self.assertEqual(self.block(b, X)[0].sum(), 0, b)
        got, years = self.block("gs", X)
        self.assertEqual((got.sum(0) > 0).tolist(), [y == years[-1] for y in years])


@unittest.skipIf(design is None, "model dependencies not installed")
class ThroughToTheSimulator(unittest.TestCase):
    """A saved fit with a made-up value in every row: what comes out of the simulator is what went in."""

    @classmethod
    def setUpClass(cls):
        rng, cls.f = np.random.default_rng(3), league()
        cls.cov, cls.styles = men(cls.f)
        cls.lam, idx = final_fit.best_hyper(STATIC / "hyper_t20.json")[1], index(cls.f)
        opts = design_opts(cls.f, cls.lam)
        D, _ = design.build(cls.f, cls.cov, *idx, opts)
        W, given = rng.normal(0, .1, (D.p, 10)), rng.normal(0, .1, (D.p, 10))
        W[0], given[0] = (np.delete(np.log(CHANCE / CHANCE[REF]), REF) for _ in range(2))           # the overall level
        half = {"ridge_" + b: (np.eye(10) * .04).tolist() for b in RANDOM if b in D.blocks}
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.path = Path(tmp.name) / "model.pkl"
        cls.path.write_bytes(pickle.dumps(dict(W=W, given=given, sd=np.ones_like(W), blocks=D.blocks, p=D.p, half_life=4.0, lam=cls.lam, ref_date="2020-04-10",
                                               iters=1, idx=idx, opts=opts, priors=half, doubt={"match": np.eye(10) * .01, "bat": np.eye(10) * .02})))
        cls.D, cls.W, cls.idx, cls.opts = D, W, idx, opts
        cls.M = ratings.Model(cls.path, given=True)
        cls.last = pd.Series(pd.Timestamp("2020-04-10"), index=cls.cov.index)
        cls.BAT, cls.BOWL, pb, pw = ratings.folded_players(cls.M, cls.cov, cls.styles, last_top=cls.last)
        ex = {"wide_runs": {"v": [1, 5], "p": [.9, .1]}, "nb_bat": {"v": [0, 4], "p": [.8, .2]}, "bye_runs": {"v": [1], "p": [1.0]},
              "runout_runs": {"v": [0, 1], "p": [.6, .4]}, "runout_striker": .5}
        cls.raw = json.loads(json.dumps(ratings.write_sim_params(cls.M, cls.BAT, cls.BOWL, pb, pw, ex, list(cls.cov.index), list(idx[2]), cls.styles, {},
                                                                 path=Path(tmp.name) / "sim.json", default_env="IPL|2020")))
        cls.sides = [{"name": t, "order": [f"{t}{i}" for i in range(11)], "plan": [{"id": f"{t}{i}", "pp": 1, "mid": 2, "death": 1} for i in range(5, 10)]} for t in "AB"]

    def test_the_simulator_prices_every_ball_as_the_fit_does(self):
        g = parity.fit_gap(self.M, self.BAT, self.BOWL, self.cov, self.styles, self.raw, self.sides, "ground A", "IPL|2020", n=6)
        self.assertGreater(len(g), 1000)
        self.assertEqual(set(g["inn"]), {1, 2})
        self.assertLess(g["gap"].max(), parity.CLOSE)
        # and it sees a term that is not where it should be
        off = {**self.raw, "free_hit": self.raw["last_ball"], "last_ball": self.raw["free_hit"]}
        self.assertGreater(parity.fit_gap(self.M, self.BAT, self.BOWL, self.cov, self.styles, off, self.sides, "ground A", "IPL|2020", n=6)["gap"].max(), parity.CLOSE)

    def test_a_forecast_leaves_the_swings_out_and_has_men_as_they_are_now(self):
        X = design.build(self.f, self.cov, *self.idx, self.opts)[1]
        own = np.concatenate([np.arange(o, o + len(labels)) for b, (o, labels, _) in self.D.blocks.items() if b not in (*RANDOM, "bat_was", "bowl_was")])
        eta = np.asarray(X[:, own] @ self.W[own])
        for block, who in (("bat_was", "batter"), ("bowl_was", "bowler")):          # what is left of a man's last year, whatever year the delivery is from
            o, labels, _ = self.D.blocks[block]
            last = {}
            for k, (p, y) in enumerate(x.rsplit("|", 1) for x in labels):
                last.setdefault(p, np.exp(-(int(y) - 0.25) / 5) * self.W[o + k])
            eta += np.stack([last[p] for p in self.f[who]])
        eta = np.insert(eta, REF, 0.0, axis=1)
        P = np.exp(eta) / np.exp(eta).sum(1, keepdims=True)
        np.testing.assert_allclose(forecast(self.path, self.f, self.cov), P, atol=1e-6)
        some = self.f["comp_season"] == "IPL|2020"                               # a season still to come is priced like the last one seen
        np.testing.assert_allclose(forecast(self.path, self.f[some].assign(comp_season="IPL|2021"), self.cov), P[some], atol=1e-6)

    def test_a_match_is_played_with_swings_and_with_a_side_at_home(self):
        P = Params(self.raw)
        self.assertEqual(set(P.swings), {"match", "side", "inn", "short", "bat", "bowl", "spell", "bat_doubt"} & set(P.swings))
        self.assertGreaterEqual(len(P.swings["match"]), 10)
        total = lambda raw, home="A": sim_match(Params(raw), *self.sides, "ground A", n=1000, seed=1, bat_first="A", home=home)["A"]["score"]
        self.assertGreater(np.std(total(self.raw)), 1.1 * np.std(total({**self.raw, "swings": None})))        # days differ more when they can swing
        up = {**self.raw, "ha": {"bat_home": [0] * 9 + [.5, .5], "bowl_home": [0] * 11}}
        self.assertGreater(total(up).mean(), total(up, "B").mean() + 5)


@unittest.skipIf(design is None, "model dependencies not installed")
class SmallFit(unittest.TestCase):
    def test_a_fit_reads_its_sizes_from_the_file_and_starts_from_another(self):
        f = league(matches=4)
        cov, _ = men(f)
        lam = final_fit.best_hyper(STATIC / "hyper_t20.json")[1]
        from models.intl import priors as PR
        D, X = design.build(f, cov, *index(f), design_opts(f, lam))
        q = PR.PriorFitter(X, f["y"].to_numpy(), np.ones(len(f)), D, lam)
        file = {"cov": {p.name: (np.eye(10) * .01).tolist() for p in q.parts}, "outcomes": PR.NAMES, "doubt": {"match": (np.eye(10) * .01).tolist()}, "share": [.9] * 10}
        with mock.patch.object(PR, "load", return_value=file), mock.patch.object(PR, "SHARED", 150):     # fewer rows solved together: quicker here
            fitr, D, idx = fit_model(f, cov, lam, 4.0, f["date"].max(), maxiter=30, tol=1e-4)
            again, *_ = fit_model(f, cov, lam, 4.0, f["date"].max(), maxiter=30, tol=1e-4, start=(fitr.W, D.blocks))
        self.assertIn("IPL", idx[3])
        self.assertLess(again.res.nit, fitr.res.nit)
        out = final_fit.saved(fitr, D, idx, 4.0, lam, f["date"].max())
        self.assertEqual(out["given"].shape, out["W"].shape)
        np.testing.assert_allclose(out["doubt"]["match"], np.eye(10) * .01)
        self.assertEqual(set(out["priors"]), set(file["cov"]))
        self.assertEqual(len(EXP_LABELS) * 7, len(D.blocks["bat_exp"][1]))

    def test_the_steps_of_the_sizing_hand_on_to_one_another(self):
        """models/ipl/sizes.py, a round of each step on a few matches: every step starts from what the one before left, and changes its own sizes."""
        from models.intl import priors as PR
        from models.ipl import sizes
        f = league(matches=2)
        cov, _ = men(f)
        train = lambda year, lam, half_life: (f, np.ones(len(f)), cov, index(f), design_opts(f, {**lam, "priors": sizes.NAME}))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(sizes, "training", train), mock.patch.object(sizes, "PROC", Path(d)), \
                mock.patch.object(PR, "STATIC", Path(d)), mock.patch.object(PR, "SHARED", 150), \
                mock.patch.object(PR, "doubt", lambda fitr, f: {"match": 0.01 * np.eye(10)}), contextlib.redirect_stdout(io.StringIO()):
            read = lambda: json.loads((Path(d) / "priors_2019.json").read_text())
            sizes.size(2019, 1, 1)
            first = read()
            sizes.size_swings(2019, 1, 1)
            second = read()
            sizes.size(2019, 1, 1, hold=True)
            third = read()
            sizes.write_doubt(2019)
            sizes.publish(2019)
            out = PR.load(sizes.NAME)
        swing = {"ridge_" + b for b in RANDOM} & set(first)
        self.assertEqual({k for k in first if first[k] != second[k]}, swing)
        self.assertEqual({k for k in first if second[k] != third[k]} & swing, set())
        self.assertGreater(len({k for k in first if second[k] != third[k]}), 20)
        self.assertEqual(set(out["cov"]), set(third))
        np.testing.assert_allclose(out["cov"]["ridge_bat"], third["ridge_bat"], rtol=1e-3)
        self.assertEqual((len(out["share"]), out["doubt"]["match"][0][0]), (10, 0.01))


if __name__ == "__main__":
    unittest.main()
