"""Stream 6 (simulator uncertainty): sim.js options are optional and bit-identical when absent; shock sizing
from held-out residuals never looks ahead. Node-dependent tests skip without node; nothing needs the gitignored data."""
# %% imports
import json
import shutil
import subprocess
import unittest

import numpy as np
import pandas as pd

from models.intl.uncertainty import simcheck

HAS_NODE = shutil.which("node") is not None


# %% simulator options
@unittest.skipUnless(HAS_NODE, "node not installed")
class SimOptions(unittest.TestCase):
    def test_absent_options_bit_identical(self):
        for fmt in ("test", "odi"):
            self.assertEqual(simcheck.digests(fmt), simcheck.GOLDEN[fmt], fmt)

    def test_neutral_options_bit_identical(self):
        p = simcheck.synthetic_params("test")
        p["shock"]["L_side"] = [[0, 0], [0, 0]]
        neutral = {"homeScale": 1, "teamAdj": {"A": [0, 0], "B": [0, 0]}, "availQ": None, "diag": True}
        self.assertEqual(simcheck.digests("test", extra_opts=neutral, params=p), simcheck.GOLDEN["test"])
        po = simcheck.synthetic_params("odi")
        self.assertEqual(simcheck.digests("odi", extra_opts={"homeScale": 1}, params=po), simcheck.GOLDEN["odi"])

    def test_options_take_effect(self):
        p = simcheck.synthetic_params("test")
        job = dict(simcheck.fixtures("test")[0], n=600)

        def run(params=p, **opts):
            return simcheck.run_cli(params, [dict(job, opts=dict(job["opts"], **opts))], hists=[])["home"]["summary"]

        base = run()
        q = simcheck.synthetic_params("test")
        q["shock"]["L_side"] = [[0.1, 0], [0.2, 0.1]]
        self.assertNotEqual(run(q)["p_A"], base["p_A"])
        up = run(teamAdj={"A": [0.3, -0.3], "B": [0, 0]})
        self.assertGreater(up["A"]["t1_mean"], base["A"]["t1_mean"] + 50)
        self.assertGreater(up["p_A"], base["p_A"])
        self.assertLess(run(homeScale=0)["p_A"], base["p_A"])
        short = run(availQ=[150, 160])
        self.assertLess(short["overs_mean"], 161)
        self.assertGreater(short["p_draw"], base["p_draw"])
        self.assertLess(run(availQ=[150, 160], overs=400)["p_draw"], short["p_draw"])   # overs wins over availQ

    def test_day_night_and_own_conditions(self):
        """sim_params.night acts only on a match marked so; sim_params.own only when one side alone is in its own conditions."""
        p = simcheck.synthetic_params("test")
        wkt = [0.0] * 11
        wkt[3] = 0.4                               # wickets about half as likely again
        zero = [0.0] * 11
        q = dict(p, night={"all": wkt, "spin": zero}, own={"edge": [-x for x in wkt], "edge_spin": zero, "asia": ["X"]})
        job = simcheck.fixtures("test")[0]         # side X, at home in country X, against Y

        def run(params, country="X", **opts):
            j = dict(job, opts=dict({"country": country, "home": None}, **opts))
            return simcheck.run_cli(params, [j])["home"]["summary"]
        plain = run(p)
        if plain is None:
            self.skipTest("node not available")
        self.assertEqual(run(dict(p, night=q["night"])), plain)                    # a day match
        self.assertEqual(run(p, night=True), plain)                                # a fit without the term
        lit = run(dict(p, night=q["night"]), night=True)
        self.assertLess(lit["match_runs"], 0.9 * plain["match_runs"])
        own = run(dict(p, own=q["own"]))
        self.assertGreater(own["p_A"], plain["p_A"] + 0.05)                        # X in Asia against Y: X's edge
        abroad = run(dict(p, own=q["own"]), country="Y")
        self.assertLess(abroad["p_A"], run(p, country="Y")["p_A"] - 0.05)          # and Y's elsewhere
        self.assertEqual(run(dict(p, own=dict(q["own"], asia=["X", "Y"]))), plain)  # two sides of a kind: nobody's
        self.assertEqual(run(dict(p, own=q["own"]), country="_default"), run(p, country="_default"))

    def test_a_newcomers_own_terms_replace_the_average_ones(self):
        """roles[id].own swaps the average newcomer's share of the prior for the man's own; without it nothing changes."""
        p = simcheck.synthetic_params("test")
        job = simcheck.fixtures("test")[0]
        job = dict(job, n=400, A=dict(job["A"]))
        zero = [0.0] * 11
        better = [0.0] * 11
        better[7] = 1.0                                                    # more fours off his bat
        ids = [f"new{k}" for k in range(11)]
        job["A"]["order"], job["A"]["plan"] = ids, [dict(b, id=i) for b, i in zip(job["A"]["plan"], ids[::-1])]
        role = {i: {"bat": "middle", "bowl": "pace_front"} for i in ids}

        def run(own=None, average=None):
            q = dict(p, newcomer={"bat": {r: average or zero for r in p["batter_priors"]}, "bowl": {r: zero for r in p["bowler_priors"]}})
            j = dict(job, A=dict(job["A"], roles={i: dict(r, **({"own": own} if own else {})) for i, r in role.items()}))
            return simcheck.run_cli(q, [j], hists=[])[job["id"]]["summary"]
        plain = run()
        self.assertEqual(run({"bat": zero, "bowl": zero}), plain)
        self.assertEqual(run({"bat": better, "bowl": zero}, better), plain)
        self.assertGreater(run({"bat": better, "bowl": zero})["A"]["t1_mean"], plain["A"]["t1_mean"] + 20)

    def test_a_swing_is_shared_by_what_it_names(self):
        """sim_params.swings: a match's is shared by all its innings, a side's by its two, an innings' and a man's by nothing else."""
        p, runs, wicket = simcheck.synthetic_params("test"), [0.0] * 11, [0.0] * 11
        runs[6:], wicket[3] = [0.3] * 5, 0.8
        job = dict(simcheck.fixtures("test")[0], n=3000)
        job["opts"] = dict(job["opts"], diag=True, batFirst="A", overs=450)
        p["shock"] = dict(p["shock"], L_match=[[0, 0], [0, 0]], L_inn=[[0, 0], [0, 0]])

        def run(**swings):
            q = dict(p, swings=swings) if swings else p
            r = simcheck.run_cli(q, [job], hists=["A.players", "B.players"])["home"]
            d = pd.DataFrame(r["diag"]["inn"], columns=["inn", "a", "score", "wk", "legal", "end", "target", "lead", "b0"])
            d = d.assign(m=(d["inn"] == 1).cumsum())
            t = d[d["end"] != 3].pivot_table(index="m", columns="inn", values="score")
            men = {k: v["r1"] for k, v in r["hists"]["A.players"].items()}
            bowl = {k: v["w1"] for k, v in r["hists"]["B.players"].items() if v["nw"]}
            sd = lambda h: np.sqrt(np.average(np.arange(len(h)) ** 2, weights=h) - np.average(np.arange(len(h)), weights=h) ** 2)
            return dict(summary=r["summary"], ab=t[1].corr(t[2]), aa=t[1].corr(t[3]), sd=t[1].std(), man=sd(men[job["A"]["order"][0]]),
                        bowler=np.mean([sd(h) for h in bowl.values()]))
        plain = run()
        self.assertEqual(run(match=[], side=[], inn=[], bat=[], bowl=[])["summary"], plain["summary"])
        self.assertLess(abs(plain["ab"]), 0.08)
        m, side, inn = run(match=[runs]), run(side=[runs]), run(inn=[runs])
        self.assertGreater(m["ab"], 0.3)
        self.assertLess(abs(side["ab"]), 0.08)
        self.assertGreater(side["aa"], plain["aa"] + 0.2)
        self.assertGreater(inn["sd"], 1.2 * plain["sd"])
        self.assertLess(abs(inn["ab"]), 0.08)
        self.assertGreater(run(bat=[wicket])["man"], 1.1 * plain["man"])
        self.assertGreater(run(bowl=[wicket])["bowler"], 1.05 * plain["bowler"])

    def test_a_swing_that_passes_lasts_as_long_as_it_should(self):
        """sim_params.swings.stage is drawn again every stage_overs overs of an innings, .short every short_overs, .spell when a bowler begins a
        spell: with nothing else moving, the chances of a delivery differ between two stages or two spells and stay the same inside one."""
        p, runs = simcheck.synthetic_params("test"), [0.0] * 11
        runs[10] = 1.0                                                    # sixes alone, so that the size of the swing can be read off a delivery
        job = dict(simcheck.fixtures("test")[0], n=6)
        job["opts"] = dict(job["opts"], diag="balls", overs=450)
        p["shock"] = dict(p["shock"], L_match=[[0, 0], [0, 0]], L_inn=[[0, 0], [0, 0]])

        def balls(**swings):
            q = dict(p, swings=dict(match=[], side=[], inn=[], bat=[], bowl=[], **swings), stage_overs=20, short_overs=5, spell_gap=3)
            b = pd.DataFrame(simcheck.run_cli(q, [job], hists=[])["home"]["diag"]["balls"]).iloc[:, [0, 1, 4, 5, 14, 19]]
            b.columns = ["inn", "over", "bowler", "legal", "dot", "six"]
            b["i"] = ((b["inn"].diff() != 0) | (b["legal"].diff() < 0)).cumsum()
            b["odds"] = np.log(b["six"] / b["dot"])
            return b
        moved = lambda b, by: b.groupby(by)["odds"].mean().groupby(level=0).std().mean()
        with_, without = balls(stage=[runs]), balls()
        self.assertGreater(moved(with_.assign(s=with_["over"] // 20), ["i", "s"]), 0.5)
        self.assertLess(moved(without.assign(s=without["over"] // 20), ["i", "s"]), 0.3)
        b = with_.assign(s=with_["over"] // 20, half=with_["over"] % 20 // 10).groupby(["i", "s", "half"])["odds"].mean().unstack()
        self.assertGreater(b[0].corr(b[1]), 0.8)
        b = balls(short=[runs])
        self.assertGreater(moved(b.assign(s=b["over"] // 5), ["i", "s"]), 0.5)
        self.assertLess(b.groupby(["i", b["over"] // 5])["odds"].std().mean(), 0.5 * b.groupby(["i", b["over"] // 20])["odds"].std().mean())
        b = balls(stage=[], late_stage=[runs])                            # only the last two innings swing then
        m = b.assign(s=b["over"] // 20).groupby(["inn", "i", "s"])["odds"].mean().groupby(level=[0, 1]).std().groupby(level=0).mean()
        self.assertGreater(m.loc[3], 2 * m.loc[1])
        b = balls(spell=[runs])
        o = b.groupby(["i", "bowler", "over"], as_index=False)["odds"].mean()
        gap = o.groupby(["i", "bowler"])["over"].diff()
        o["spell"] = ((gap > 3) | gap.isna()).cumsum()
        near = o.groupby("spell")["odds"]
        self.assertLess(near.std().mean(), 0.5 * o.groupby(["i", "bowler"])["odds"].std().mean())
        for k in ("stage", "short", "spell"):                              # how long it lasts has to be said
            with self.assertRaises(subprocess.CalledProcessError):
                simcheck.run_cli(dict(p, swings={k: [runs]}), [job], hists=[])

    def test_the_terms_of_the_crease_act_where_they_should(self):
        """The tables for the balls after a wicket, who is in with whom, the ball of the over, a man's own score, a bowler's first over and
        the end and start of a day: a set of byes that no other delivery can bring comes on every delivery a row names, and on no other."""
        p, zero = simcheck.synthetic_params("test"), [0.0] * 11
        never, sure = list(zero), list(zero)
        never[2], sure[2] = -60.0, 120.0
        job = dict(simcheck.fixtures("test")[0], n=12)
        job["opts"] = dict(job["opts"], diag="balls", overs=450)
        role = [0, 0, 1, 1, 2, 2, 2, 3, 4, 5, 6]                         # opener ... number eight, nine, ten, eleven
        for side in "AB":
            for k, i in enumerate(job[side]["order"]):
                p["batters"][i] = dict(p["batters"][i], ro=role[k])

        def rows(**tables):
            r = simcheck.run_cli(dict(p, had=never * 6, **tables), [job], hists=[])["home"]["diag"]["balls"]
            d = pd.DataFrame([x[:9] for x in r], columns=["inn", "over", "stk", "nst", "bowler", "legal", "cls", "bat", "runs"])
            d["i"] = ((d["inn"] != d["inn"].shift()) | (d["legal"] < d["legal"].shift())).cumsum()
            d["m"] = ((d["inn"] == 1) & (d["i"] != d["i"].shift())).cumsum()
            fell = d["cls"].isin([3, 4])
            last = pd.Series(np.where(fell, np.arange(len(d)), np.nan)).groupby(d["i"]).transform(lambda x: x.shift().ffill())
            d["since"] = (np.arange(len(d)) - last - 1).fillna(-1).astype(int)
            d["faced"] = d["cls"].ne(0).groupby([d["i"], d["stk"]]).cumsum() - d["cls"].ne(0)
            group = np.maximum(np.array(role) - 2, 0)
            d["a"], d["b"], d["ball"] = group[d["stk"]], group[d["nst"]], d["legal"] - 6 * d["over"]
            ok = ~d["cls"].isin([0, 1])
            d["gone"] = ok.groupby(d["m"]).transform(lambda x: x.cumsum().shift(fill_value=0))
            d["left"] = 540 - d["gone"] % 540
            d["own"] = d["bat"].groupby([d["i"], d["stk"]]).cumsum() - d["bat"]
            d["bowled"] = ok.groupby([d["i"], d["bowler"]]).cumsum() - ok
            return d, d["cls"].eq(2)

        def table(n, k):
            return [x for j in range(n) for x in (sure if j == k else zero)]
        edges = dict(since_edges=[0, 1, 4, 12, 30], since_end=60)
        for tables, named in (
                (dict(since=table(10, 0), **edges), lambda d: d["since"].eq(0) & (d["faced"] <= d["since"])),                       # the new man's first ball
                (dict(since=table(10, 7), **edges), lambda d: d["since"].between(4, 11) & (d["faced"] > d["since"])),               # the man who stayed
                (dict(pair=table(25, 9), farm=zero * 24), lambda d: d["a"].eq(1) & d["b"].eq(4)),                                    # an eight with an eleven
                (dict(pair=zero * 25, farm=table(24, 5)), lambda d: (d["a"] < d["b"]) & (d["b"] >= 3) & d["ball"].eq(5)),        # the better man, last ball
                (dict(pair=zero * 25, farm=table(24, 12)), lambda d: (d["a"] > d["b"]) & (d["a"] >= 3) & d["ball"].eq(0)),       # a ten, first ball
                (dict(mark=table(3, 1), mark_edges=[45, 50, 60]), lambda d: d["own"].between(50, 59)),                               # a man in his fifties
                (dict(mark=table(2, 0), mark_edges=[45, 50]), lambda d: d["own"].between(45, 49)),                                   # five short of it
                (dict(fresh=table(2, 0)), lambda d: d["bowled"].eq(0)),                                                              # a bowler's first ball
                (dict(fresh=table(2, 1)), lambda d: d["bowled"].between(1, 5)),                                                      # the rest of his first over
                (dict(stumps=table(4, 3)), lambda d: (d["gone"] >= 540) & (d["left"] > 510)),                                        # the first five overs of a day
                (dict(stumps=table(3, 1)), lambda d: d["left"].between(7, 30))):                                                     # the last five
            d, byes = rows(**tables)
            self.assertGreater(named(d).sum(), 10, list(tables))
            pd.testing.assert_series_equal(byes, named(d), check_names=False, obj=str(list(tables)))

    def test_who_faces_after_a_wicket(self):
        """sim_params.extras.strike: the chance that the man who comes in faces the next ball; without it he takes the place of the man who is out."""
        p, job = simcheck.synthetic_params("odi"), dict(simcheck.fixtures("odi")[0], n=60)
        job["opts"] = dict(job["opts"], diag="balls")

        def faces(**strike):
            q = dict(p, extras=dict(p["extras"], **({"strike": strike} if strike else {})))
            d = pd.DataFrame([[*x[:9], x[20]] for x in simcheck.run_cli(q, [job], hists=[])["home"]["diag"]["balls"]],
                             columns=["inn", "over", "stk", "nst", "bowler", "legal", "cls", "bat", "runs", "gone"])
            i = ((d["inn"] != d["inn"].shift()) | (d["legal"] < d["legal"].shift())).cumsum()
            down, n = d["gone"].gt(0).groupby(i).cumsum(), d.shift(-1)
            at = d["gone"].gt(0) & (n["over"] == d["over"]) & (i == i.shift(-1))
            pd.testing.assert_series_equal(d["gone"], d["cls"].map({3: 1, 4: 2}).fillna(0).astype(d["gone"].dtype), check_names=False)
            new = (n["stk"] == down + 1)[at]                               # the first two are 0 and 1, so the man after the first wicket is 2
            return new[d["cls"].eq(3)[at]], new[d["cls"].eq(4)[at]]
        evens = [[0.5, 0.5]] * 3
        caught, ran = faces(wicket=1.0, runout=[[0.0, 0.0]] * 3)
        self.assertGreater(len(caught), 300)
        self.assertGreater(len(ran), 10)
        self.assertTrue(caught.all() and not ran.any())
        caught, ran = faces(wicket=0.0, runout=[[1.0, 1.0]] * 3)
        self.assertTrue(ran.all() and not caught.any())
        self.assertAlmostEqual(faces(wicket=0.8, runout=evens)[0].mean(), 0.8, delta=0.07)
        self.assertTrue(faces()[0].all())

    def test_wides_and_no_balls_take_wickets(self):
        """sim_params.extras.lost: [stumped, run out] off a wide, off a no-ball. A stumping is one run and the bowler's, and never off a free hit."""
        p, job = simcheck.synthetic_params("odi"), dict(simcheck.fixtures("odi")[0], n=60)
        job["opts"] = dict(job["opts"], diag="balls")

        def balls(q, key="balls"):
            r = simcheck.run_cli(q, [job], hists=["A.players", "B.players"])["home"]
            d = pd.DataFrame([[*x[:9], x[20]] for x in r["diag"]["balls"]], columns=["inn", "over", "stk", "nst", "bowler", "legal", "cls", "bat", "runs", "gone"])
            wk = sum(k * n for t in "AB" for v in r["hists"][t + ".players"].values() for k, n in enumerate(v["w1"]))
            return d, r["summary"], wk
        lost = lambda **x: dict(p, extras=dict(p["extras"], lost={"wide": [0.0, 0.0], "noball": [0.0, 0.0], **x}))
        d, s, wk = balls(lost(wide=[1.0, 0.0]))
        wide, free = d["cls"].eq(0), d["cls"].shift().eq(1) & d["cls"].eq(0)
        self.assertTrue(d.loc[wide & ~free, "gone"].eq(1).mean() > 0.97)     # but for the odd wide after a wide off a free hit
        self.assertTrue(d.loc[free, "gone"].eq(0).all())
        self.assertTrue(d.loc[wide & d["gone"].eq(1), "runs"].eq(1).all())
        self.assertEqual(wk, d["gone"].eq(1).sum())                          # the bowler's wickets
        d, s, wk = balls(lost(noball=[0.0, 1.0]))
        self.assertTrue(d.loc[d["cls"].eq(1), "gone"].eq(2).all())
        self.assertEqual(wk, d["cls"].eq(3).sum())                           # nobody's

    def test_the_doubt_about_a_man_lasts_the_match(self):
        """sim_params.swings.bat_doubt and bowl_doubt are drawn once a match: a man's chances then move together in his side's two innings. What
        he has from bat and bowl, his day, is new in each."""
        p, runs = simcheck.synthetic_params("test"), [0.0] * 11
        runs[10] = 1.0                                                    # sixes alone, read off the chances of each delivery
        job = dict(simcheck.fixtures("test")[0], n=60)
        job["opts"] = dict(job["opts"], diag="balls", batFirst="A", overs=450)
        p["shock"] = dict(p["shock"], L_match=[[0, 0], [0, 0]], L_inn=[[0, 0], [0, 0]])

        def together(man, **kinds):
            """The correlation between a man's average log-odds of a six in the first and in the third innings, and the spread of either."""
            r = simcheck.run_cli(dict(p, swings=dict(dict(match=[], side=[], inn=[], bat=[], bowl=[]), **kinds)), [job], hists=[])["home"]
            b = pd.DataFrame(r["diag"]["balls"]).iloc[:, [0, 2, 4, 14, 19]]
            b.columns = ["inn", "bat", "bowl", "dot", "six"]
            b["m"] = (b["inn"].diff() < 0).cumsum()
            v = np.log(b["six"] / b["dot"]).groupby([b["m"], b["inn"], b[man]]).agg(["mean", "size"])
            v = v.loc[v["size"] >= 12, "mean"]
            t = (v - v.groupby(level=[1, 2]).transform("mean")).unstack("inn")[[1, 3]].dropna()
            self.assertGreater(len(t), 100)
            return t[1].corr(t[3]), t[1].std()
        for man in ("bat", "bowl"):
            day, doubt = together(man, **{man: [runs]}), together(man, **dict(dict(bat_doubt=[], bowl_doubt=[]), **{man + "_doubt": [runs]}))
            self.assertLess(abs(day[0]), 0.3)
            self.assertGreater(doubt[0], 0.65)
            self.assertAlmostEqual(doubt[1] / day[1], 1.0, delta=0.2)      # one innings alone swings as much either way
        both = together("bat", bat=[runs], bat_doubt=[runs], bowl_doubt=[])
        self.assertAlmostEqual(both[0], 0.5, delta=0.25)                   # his day comes on top of it

    def test_free_hit_and_last_ball(self):
        """The two ODI terms touch only the balls they name."""
        p = simcheck.synthetic_params("odi")
        job = dict(simcheck.fixtures("odi")[0], n=4000)

        def run(**extra):
            return simcheck.run_cli(dict(p, **extra), [job], hists=[])["home"]["summary"]
        six, out = [0.0] * 11, [0.0] * 11
        six[10], out[4] = 9.0, 9.0                # nearly every one of these balls a six, or a run out
        plain, free, last = run(), run(free_hit=six), run(last_ball=out)
        self.assertGreater(free["match_sixes"], plain["match_sixes"])
        self.assertAlmostEqual(free["A"]["w1_mean"], plain["A"]["w1_mean"], delta=0.15)
        full = last["first"]["A"]["n"] and last["A"]["w1_mean"] - plain["A"]["w1_mean"]
        self.assertGreater(full, 0.05)            # one more wicket whenever the first innings lasts its overs
        self.assertLess(full, 0.6)

    def test_unrated_bowler_subtype_and_no_calib(self):
        p = simcheck.synthetic_params("test")
        job = dict(simcheck.fixtures("test")[1], n=400)      # side B has an unrated pace bowler

        def runs(params, roles_sub=None):
            j = json_copy(job)
            if roles_sub:
                j["B"]["roles"]["Ynew"]["sub"] = roles_sub
            return simcheck.run_cli(params, [j], hists=[])["neutral"]["summary"]["A"]["t1_mean"]

        base = runs(p)
        q = json_copy(p)
        q["sub"]["pace_X"] = [v - 1.0 if k != 5 else 0.0 for k, v in enumerate(q["sub"]["pace_R"])]
        q["sub_lhb"]["pace_X"], q["sub_phase"]["pace_X"] = q["sub_lhb"]["pace_R"], q["sub_phase"]["pace_R"]
        q["sub_unrated"] = {"pace": "pace_X"}
        self.assertNotEqual(runs(q), base)
        self.assertEqual(runs(q, "pace_U"), base)            # roles[id].sub wins over sub_unrated
        self.assertEqual(runs(p, "nonsense"), base)          # an unknown subtype falls back
        c = json_copy(p)
        c["calib"] = {"wk": [[0.2, -0.3]] * 10}          # the wickets-fallen offsets failed their test and were removed
        self.assertEqual(runs(c), base)

    def test_diag_records(self):
        job = dict(simcheck.fixtures("test")[0], n=50)
        r = simcheck.run_cli(simcheck.synthetic_params("test"), [dict(job, opts=dict(job["opts"], diag=True))], hists=[])["home"]
        inn, mt = np.array(r["diag"]["inn"]), np.array(r["diag"]["match"])
        self.assertEqual(len(mt), 50)
        self.assertTrue(set(inn[:, 0]) <= {1, 2, 3, 4})
        self.assertAlmostEqual(r["summary"]["match_runs"], inn[:, 2].sum() / 50)
        self.assertEqual(int(mt[:, 1].sum()), int(inn[:, 4].sum()))   # every legal ball belongs to an innings


# %% shock sizing from held-out residuals
def synthetic_resid(n_match=60, sd=(0.15, 0.3, 0.2), balls=200, seed=0):
    """Per-ball held-out rows for the eight folds with known scoring-axis shocks (match, side, innings SD)."""
    from models.intl.backtest import folds
    rng = np.random.default_rng(seed)
    out = {}
    for fi, f in enumerate(folds.FOLDS):
        lo, _ = folds.window(f)
        rows = []
        for m in range(n_match):
            zm, zs = rng.normal(0, sd[0]), {t: rng.normal(0, sd[1]) for t in ("India", "England")}
            for inn, t in enumerate(("India", "England", "India", "England"), 1):
                z = zm + zs[t] + rng.normal(0, sd[2])
                rows.append(pd.DataFrame({"match_id": f"{f}-{m}", "date": lo + pd.Timedelta(days=m % 150), "inn": inn, "bat_team": t,
                                          "bowl_team": "England" if t == "India" else "India", "country": "India", "venue": "v",
                                          "runs_total": 0.5 + 0.5 * z + rng.normal(0, 1, balls), "xr": 0.5, "vr": 1.0,
                                          "w": 0.02 + rng.normal(0, 0.14, balls), "xw": 0.02, "vw": 0.0196, "vrw": 0.0,
                                          "g_rr": 0.5, "g_wr": 0.0, "g_rw": 0.0, "g_ww": 0.02, "legal": True}))
        out[f] = pd.concat(rows, ignore_index=True)
    return out


class Sizing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        from pathlib import Path
        from models.intl.backtest import folds
        try:
            import pyarrow  # noqa: F401
        except ImportError:
            try:
                import fastparquet  # noqa: F401
            except ImportError:
                raise unittest.SkipTest("no parquet engine installed")
        cls.td = tempfile.TemporaryDirectory()
        cls.base = Path(cls.td.name)
        for f, d in synthetic_resid().items():
            p = folds.fold_dir("synth", f, cls.base)
            p.mkdir(parents=True)
            d.to_parquet(p / "resid.parquet", index=False)

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def test_training_folds_never_include_the_scored_fold(self):
        from models.intl.backtest import folds
        from models.intl.uncertainty import sizing
        for f in folds.FOLDS:
            self.assertNotIn(f, sizing.training_folds(f, "lofo"))
            strict = sizing.training_folds(f, "strict")
            self.assertTrue(all(folds.window(g)[1] <= folds.cut_of(f) for g in strict))
        self.assertEqual(sizing.training_folds(folds.FOLDS[0], "strict"), [])
        self.assertEqual(sizing.training_folds(folds.FOLDS[-1], "strict"), folds.FOLDS[:-1])

    def test_pooled_moments_equal_one_pass(self):
        from models.intl.conditions.shocks import moments, sizes
        from models.intl.uncertainty import sizing
        gs = [sizing.fold_innings("synth", f, self.base) for f in ("h2023a", "f2023", "h2024a")]
        a, b = sizes(sizing.pool([moments(g) for g in gs])), sizes(moments(pd.concat(gs)))
        for k in a:
            np.testing.assert_allclose(a[k], b[k], atol=1e-12)

    def test_recovers_known_sizes(self):
        from models.intl.uncertainty import sizing
        s = sizing.fold_sizes("synth", "h2026b", "lofo", self.base)["S"]
        for k, true in zip(("match", "side", "inn"), (0.15, 0.3, 0.2)):
            self.assertAlmostEqual(np.sqrt(s[k][0, 0]), true, delta=0.35 * true)

    def test_edit(self):
        from models.intl.uncertainty import sizing
        sp = {"shock": {"L_match": [[0.05, 0], [0, 0.02]], "L_inn": [[0.1, 0], [0, 0.05]]}}
        e = sizing.make_edit("synth", "strict", base=self.base)
        first = e(json_copy(sp), "h2023a")
        self.assertEqual(first, sp)                       # strict, first fold: in-sample sizes kept, no side shock
        later = e(json_copy(sp), "h2025a")
        self.assertIn("L_side", later["shock"])
        L = np.array(later["shock"]["L_side"])
        self.assertAlmostEqual(L[0, 0], sizing.chol(sizing.fold_sizes("synth", "h2025a", "strict", self.base)["S"]["side"])[0][0])

    def test_chol(self):
        from models.intl.uncertainty import sizing
        S = np.array([[0.04, 0.01], [0.01, 0.0025]])     # rank one
        L = np.array(sizing.chol(S))
        np.testing.assert_allclose(L @ L.T, S, atol=1e-5)
        S = np.array([[0.04, 0.01], [0.01, 0.09]])
        L = np.array(sizing.chol(S))
        np.testing.assert_allclose(L @ L.T, S, atol=1e-5)


def json_copy(x):
    return json.loads(json.dumps(x))


class Unrated(unittest.TestCase):
    def test_blend(self):
        from models.intl.uncertainty import unrated
        sp = simcheck.synthetic_params("test")
        for s in ("pace_L", "LB", "SLA", "SLW"):
            for k in ("sub", "sub_lhb", "sub_phase"):
                sp[k][s] = sp[k]["pace_R" if s == "pace_L" else "OB"]
        out = unrated.add_blend(json_copy(sp), {"pace": {"pace_R": 0.75, "pace_L": 0.25}, "spin": {"OB": 0.5, "LB": 0.2, "SLA": 0.3, "SLW": 0.0}})
        np.testing.assert_allclose(out["sub"]["pace_X"], sp["sub"]["pace_R"], atol=1e-4)
        np.testing.assert_allclose(out["sub_phase"]["spin_X"], sp["sub_phase"]["OB"], atol=1e-4)
        self.assertEqual(out["sub_unrated"], {"pace": "pace_X", "spin": "spin_X"})
