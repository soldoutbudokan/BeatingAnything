"""Who comes in at the fall of a wicket (models/intl/nextin.py, models/ipl/nextin.py and the simulators): every side of the code works out the same
facts and scores, the men chosen are those the weights ask for, and without weights the order is kept to."""
import json
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock

import numpy as np
import pandas as pd

from models.intl import nextin
from models.intl.config import ROOT
from models.intl.orders import looseness
from models.intl.uncertainty import simcheck

try:
    import numba
except ImportError:   # numba is not in the locked test requirements
    numba = None

HAS_NODE = shutil.which("node") is not None
USUAL = [[1.1 + k, min(0.11 * k, 1.0), 1.0 + 0.05 * k, 0.5 - 0.2 * k, 1.0 - 0.3 * k] for k in range(11)]


def node(sim, script, data):
    """What a script prints as JSON, given S = a browser engine and d = the data."""
    with tempfile.NamedTemporaryFile("w", suffix=".json") as t:
        json.dump(data, t)
        t.flush()
        js = f"const S=require({json.dumps(str(ROOT / 'docs' / 'models' / sim / 'sim.js'))}),d=JSON.parse(require('fs').readFileSync(process.argv[1]));console.log(JSON.stringify({script}))"
        return json.loads(subprocess.run(["node", "-e", js, t.name], capture_output=True, text=True, check=True).stdout)


def states(key, n=3000, seed=3):
    """Random moments of an innings: rows of FACTS as `choices` makes them."""
    rng, X = np.random.default_rng(seed), np.zeros((n, len(nextin.FACTS)))
    f = {k: i for i, k in enumerate(nextin.FACTS)}
    X[:, f["nth"]], X[:, f["o"]], X[:, f["wk"]] = rng.integers(0, 9, n), rng.random(n), rng.integers(1, 9, n)
    X[:, f["gap"]] = np.where(X[:, 0] == 0, 0, X[:, 0] * 2 * rng.random(n))
    X[:, f["place"]] = np.minimum(X[:, f["gap"]] + rng.uniform(2, 8, n), 11)
    X[:, f["came"]], X[:, f["hit"]], X[:, f["hold"]], X[:, f["opp"]] = rng.random(n), rng.normal(size=n), rng.normal(size=n), rng.random(n) < 0.4
    X[:, f["loose"]], X[:, f["due"]] = rng.uniform(0.5, 3, n), rng.uniform(0.5, 3, n)
    if key == "test":
        X[:, f["clock"]] = np.where(rng.random(n) < 0.5, rng.uniform(70, 95, n), rng.uniform(0, 440, n))
    return X


# weights that leave no choice, for sides whose men usually come in as they are listed, just before half way, the ninth of them at the very end
KEEP = {**{f"nth{k}": -30.0 * k for k in range(1, 6)}, "nth_more": -30.0}
FORCED = {"hand": {"opp": 400.0}, "first": {"up_first": 200.0}, "five": {"up_five": 200.0}, "half": {"late": -3e5}, "dusk": {f"eve{k}": 500.0 for k in (1, 2, 3)}}
HANDS = "RLRLLRLRRLR"


def sent(rule, left, wk, mate, half, clock=0.0):
    """Who comes in under KEEP and one of FORCED. left: who has yet to bat; mate: the man still in; half: whether half of the innings has gone; clock: overs
    of the match."""
    dusk = any(a <= clock < b for a, b in nextin.EVENINGS)
    q = {"hand": [k for k in left if HANDS[k] != HANDS[mate]], "first": left[1:] if wk == 1 else [], "five": left[1:] if wk >= 5 else [], "half": [k for k in left if k == 8 and half],
         "dusk": [k for k in left if k + 1 >= nextin.TAIL and dusk]}[rule]
    return (q or left)[0]


def innings(fmt, weights, n=400, order=None, side=None, **opts):
    """The first innings of a made-up fixture in which who comes in is chosen: a list of (the men in the order they came in, [legal balls, wickets] when
    each did), by simulation. The men are numbered down the order."""
    p = simcheck.synthetic_params(fmt)
    if weights is not None:
        p["next"] = {"weights": weights, "of": nextin.OF[fmt], "usual": USUAL}
    job = dict(simcheck.fixtures(fmt)[0], n=n)
    job["A"] = dict(job["A"], **({"order": order} if order else {}), **(side or {}))
    b = np.array(simcheck.run_cli(p, [dict(job, opts=dict(job["opts"], batFirst="A", diag="balls", **opts))], hists=[])["home"]["diag"]["balls"])[:, :6].astype(int)
    out, last = [], None
    for inn, over, a, c, _, legal in b:
        if inn != 1:
            last = None
            continue
        if last is None or (legal == 0 and last > 0):
            out.append(([a, c], [(0, 0)] * 2))
        for who in (a, c):
            if who not in out[-1][0]:
                out[-1][0].append(who), out[-1][1].append((legal, len(out[-1][0]) - 2))
        last = legal
    return out


@unittest.skipUnless(HAS_NODE, "node not installed")
class BothSides(unittest.TestCase):
    def test_the_same_facts_get_the_same_score(self):
        rng = np.random.default_rng(1)
        for key, sim, test in (("odi", "cricket", False), ("test", "cricket", True), ("t20", "ipl", False)):
            X = states(key)
            T = nextin.terms(key, X)
            w = {k: round(float(v), 3) for k, v in zip(T, rng.normal(size=len(T)))}
            clock = X[:, nextin.FACTS.index("clock")]
            eve = np.select([(clock >= a) & (clock < b) for a, b in nextin.EVENINGS], [1, 2, 3], 0) if test else np.zeros(len(X), int)
            f = [dict(zip(nextin.FACTS, map(float, r)), eve=int(e)) for r, e in zip(X, eve)]
            z = node(sim, "(function(){const g=S.nextOf({weights:d.w,of:1,usual:[]},d.test).w;return d.f.map(f=>S.nextScore(g,{place:[f.place,f.place-f.gap],came:[f.came],loose:[f.loose,f.due],"
                     "hit:[f.hit],hold:[f.hold]},0,f.nth,1,f.o,f.wk,f.opp>0,f.eve))})()", dict(w=w, test=test, f=f))
            np.testing.assert_allclose(z, sum(w[k] * v for k, v in T.items()), atol=1e-9, err_msg=key)
            self.assertTrue(all(np.ptp(np.asarray(v, float)) > 0 for v in T.values()), key)

    def test_a_place_in_the_order_has_its_own_usual_place_and_time(self):
        """How a man bats goes with him; the usual place, the time that belongs to it and how loose it is stay with the place in the order."""
        men = [{"next": [0.1 * k, -0.1 * k, k + 1.5, 0.1 * k, 0.5 + 0.1 * k], "hand": "L" if k % 2 else "R"} for k in range(11)]
        up = [men[k] for k in (0, 1, 6, 2, 3, 4, 5, 7, 8, 9, 10)]
        up[4] = {"hand": "R"}                                                        # nothing is known of him
        want = nextin.down(USUAL, up)
        np.testing.assert_allclose(want[2], [3.5, 0.2, 0.7, 0.6, -0.6])               # the seventh man at three
        np.testing.assert_allclose(want[3][:3], USUAL[4][:3])                         # an average side's fifth man, between the others
        np.testing.assert_allclose(want[4][3:], USUAL[4][3:])
        for sim in ("cricket", "ipl"):
            D = node(sim, "S.comers({next:{usual:d.u}},d.men)", dict(u=USUAL, men=up))
            np.testing.assert_allclose(np.c_[D["place"], D["came"], D["loose"], D["hit"], D["hold"]], want, atol=1e-9)
            self.assertEqual(D["left"], [m["hand"] == "L" for m in up])
        coming = [[1.0 + k, 0.05 * k, 1.5 - 0.1 * k] for k in range(11)]
        coming[7] = [8.0, None, None]
        D = node("ipl", "S.comers({next:{usual:d.u}},d.men,d.coming)", dict(u=USUAL, men=up, coming=coming))
        np.testing.assert_allclose(np.c_[D["place"], D["came"], D["loose"], D["hit"], D["hold"]], nextin.down(USUAL, up, coming), atol=1e-9)
        self.assertEqual([D["came"][7], D["loose"][7]], USUAL[7][1:3])

    def test_a_term_it_does_not_know_is_refused(self):
        for sim in ("cricket", "ipl"):
            with self.assertRaises(subprocess.CalledProcessError):
                node(sim, "S.nextOf({weights:{nth1:1,wind:1},of:300,usual:[]})", {})


@unittest.skipUnless(HAS_NODE, "node not installed")
class Simulated(unittest.TestCase):
    def test_the_order_is_kept_to_where_nobody_is_worth_a_change(self):
        for fmt in ("odi", "test"):
            for men, _ in innings(fmt, {f"nth{k}": -60.0 for k in range(1, 6)}, 60):
                self.assertEqual(men, list(range(len(men))))

    def test_a_match_as_it_was_played_keeps_its_order(self):
        for fmt in ("odi", "test"):
            sent = lambda **side: [o for o, _ in innings(fmt, {"nth1": 3.0, "nth3": 2.0}, 40, side=side)]
            self.assertTrue(all(o == list(range(len(o))) for o in sent(kept=True)), fmt)
            self.assertFalse(all(o == list(range(len(o))) for o in sent()), fmt)

    def test_every_arrival_is_the_one_the_state_of_the_innings_asks_for(self):
        """Read off the deliveries alone: who had been in, who was still there, the wickets, the balls and the overs of the match."""
        for fmt in ("odi", "test"):
            half = nextin.OF[fmt] // 2
            for rule in FORCED if fmt == "test" else [r for r in FORCED if r != "dusk"]:
                p, job = simcheck.synthetic_params(fmt), dict(simcheck.fixtures(fmt)[0], n=120)
                p["next"] = {"weights": {**KEEP, **FORCED[rule]}, "of": nextin.OF[fmt], "usual": USUAL}
                for k, i in [(k, i) for s in "AB" for k, i in enumerate(job[s]["order"])]:
                    p["batters"][i] = {**p["batters"][i], "hand": HANDS[k], "next": [0.0, 0.0, k + 1.0, (half - 0.5) / (2 * half) if k != 8 else 1.0, 1.5]}
                balls = np.array(simcheck.run_cli(p, [dict(job, opts=dict(job["opts"], batFirst="A", diag="balls"))], hists=[])["home"]["diag"]["balls"])
                last, been, clock, n, other = (0, 0), [], 0, 0, 0
                for inn, a, c, legal, cls in balls[:, [0, 2, 3, 5, 6]].astype(int).tolist():
                    if inn != last[0] or legal < last[1]:
                        been, clock = [0, 1], 0 if inn <= last[0] or not last[0] else clock
                        self.assertEqual({a, c}, {0, 1})
                    for who, mate in ((a, c), (c, a)):
                        if who not in been:
                            left = [k for k in range(11) if k not in been]
                            self.assertEqual(who, sent(rule, left, len(been) - 1, mate, legal >= half, clock / 6), (fmt, rule, been, mate, legal, clock / 6))
                            n, other = n + 1, other + (who != left[0])
                            been.append(who)
                    clock, last = clock + (cls > 1), (inn, legal)
                self.assertTrue(n > 1000 and other > 30, (fmt, rule, n, other))

    def test_every_man_bats_once_and_ten_wickets_need_eleven_men(self):
        got = innings("odi", {"nth1": 0.0}, 300)                                      # any of those left may come in
        self.assertTrue(all(len({*men}) == len(men) <= 11 and {*men[:2]} == {0, 1} for men, _ in got))
        third = np.bincount([men[2] for men, _ in got if len(men) > 2], minlength=11)[2:]
        self.assertGreater(third.min(), 0.05 * third.sum())                          # one in nine each

    def test_a_hitter_comes_in_early_only_in_the_last_overs(self):
        w = {**{f"nth{k}": -8.0 for k in range(1, 6)}, "hit_o": 0.0, "late": 0.0}
        p = innings("odi", w, 500)
        w["hit_o"] = 12.0                                                             # USUAL has the men at three as the better hitters: turn it round
        flip = [[a, b, c, -h, d] for a, b, c, h, d in USUAL]
        with unittest.mock.patch(f"{__name__}.USUAL", flip):
            q = innings("odi", w, 500)
        gone = lambda x, a, b: np.mean([men[k] != k for men, at in x for k in range(2, len(men)) if a <= at[k][0] < b and k < 8])
        self.assertLess(gone(p, 0, 300), 0.02)
        self.assertLess(gone(q, 0, 60), 0.15)
        self.assertGreater(gone(q, 240, 300), 0.6)

    def test_a_night_watchman_comes_in_at_dusk(self):
        w = {**{f"nth{k}": -7.0 for k in range(1, 6)}, "eve1": 14.0}
        got = innings("test", w, 500)
        early = [men[k] >= 7 for men, at in got for k in range(2, min(len(men), 7)) if at[k][0] < 74 * 6]
        dusk = [men[k] >= 7 for men, at in got for k in range(2, min(len(men), 7)) if 77 * 6 <= at[k][0] < 87 * 6]
        self.assertGreater(len(dusk), 50)
        self.assertLess(np.mean(early), 0.05)
        self.assertGreater(np.mean(dusk), 0.9)


# %% the facts of past arrivals
def match(i, day, side, order, step=10, over0=0):
    """Deliveries of an innings of singles in which a wicket falls every `step` balls and the men come in in this order."""
    rows, a, b, n = [], order[0], order[1], 2
    for k in range(step * (len(order) - 1)):
        rows.append(dict(match_id=i, date=pd.Timestamp(day), inn=1, bat_team=side, batter=a, non_striker=b, legal_before=k, wkts_before=k // step, m_legal_before=over0 * 6 + k,
                         cls="wicket" if k % step == step - 1 else "r1", runs_bat=int(k % step != step - 1), bat_pos=order.index(a) + 1, player_out=a if k % step == step - 1 else "",
                         wicket_kind="caught" if k % step == step - 1 else ""))
        if k % step != step - 1:
            a, b = b, a
        elif n < len(order):
            a, n = order[n], n + 1
    return rows


class Facts(unittest.TestCase):
    def setUp(self):
        xi = [f"p{k}" for k in range(11)]
        moved = [xi[k] for k in (0, 1, 5, 2, 3, 4, 6, 7, 8, 9, 10)]
        self.xi, self.f = xi, pd.DataFrame(match("a", "2020-01-01", "X", xi) + match("b", "2020-02-01", "X", xi) + match("c", "2020-03-01", "X", moved, over0=70))

    def test_who_came_in_when_and_with_whom(self):
        a = nextin.arrivals(self.f)
        a = a[a["match_id"] == "c"]
        self.assertEqual(a["man"].tolist()[:4], ["p0", "p1", "p5", "p2"])
        self.assertEqual((a["balls"].tolist()[2:4], a["wk"].tolist()[2:4], a["mate"].tolist()[2:4]), ([10, 20], [1, 2], ["p0", "p5"]))
        self.assertAlmostEqual(a["clock"].tolist()[2], 70 + 10 / 6)

    def test_a_choice_knows_only_earlier_matches(self):
        """At the first wicket of the third match the man at six came in: he was fourth in line, and every fact is that of the two matches before."""
        known = nextin.Known("odi", self.f)
        a = nextin.arrivals(self.f)
        t = nextin.choices("odi", a, {(i, "X"): self.xi for i in "abc"}, known, {"p5": True})
        self.assertEqual([*np.unique(t["match"])], ["b", "c"])                         # nobody had a usual place before the first
        k = int(np.flatnonzero(t["match"] == "c")[0])
        x = pd.DataFrame(t["X"][t["start"][k]:t["start"][k] + t["size"][k]], columns=nextin.FACTS)
        self.assertEqual((int(t["size"][k]), int(t["pick"][k]), x["nth"].tolist()), (9, 3, list(range(9))))
        np.testing.assert_allclose(x["place"], np.arange(3, 12))
        np.testing.assert_allclose(x["gap"], np.arange(9))
        np.testing.assert_allclose(x["came"], np.arange(1, 10) * 10 / 300)
        self.assertEqual((x["opp"].tolist(), x["wk"].unique().tolist()), ([0, 0, 0, 1, 0, 0, 0, 0, 0], [1.0]))
        np.testing.assert_allclose(x["o"], 10 / 300)
        np.testing.assert_allclose((x["due"], x["loose"]), looseness([3, 3]))         # every place the same two matches running
        day, more = pd.Timestamp("2020-03-01"), self.f[self.f["match_id"] == "c"]
        for d in ("2020-03-01", "2020-04-01"):                                        # what he does on the day or after it makes no difference
            other = nextin.Known("odi", pd.concat([self.f, more.assign(match_id="d", date=pd.Timestamp(d), runs_bat=6, legal_before=2 * more["legal_before"])]))
            self.assertGreater(other.records.mean[0], known.records.mean[0])
            for k in ("rate", "stay", "mean"):                                        # the usual rates of a place are the whole table's
                setattr(other.records, k, getattr(known.records, k))
            for p, q in known("X", day, self.xi).items():
                self.assertEqual(other("X", day, [p])[p], q)
                self.assertNotEqual(other("X", pd.Timestamp("2020-05-01"), [p])[p], q)

    def test_the_clock_of_an_innings_stops_at_its_usual_length(self):
        f = pd.DataFrame(match("a", "2020-01-01", "X", self.xi) + match("b", "2020-02-01", "X", self.xi, step=100))
        t = nextin.choices("test", nextin.arrivals(f), {(i, "X"): self.xi for i in "ab"}, nextin.Known("test", f), {})
        np.testing.assert_allclose(t["X"][t["start"], nextin.FACTS.index("o")], np.minimum(np.arange(1, 9) * 100 / 540, 1.0))

    def test_two_with_one_usual_place_are_not_put_in_the_order_of_the_match(self):
        place = {p: float(k) for k, p in enumerate(self.xi, 1)} | {"p3": 4.5, "p4": 4.5}
        known = lambda side, day, men: {p: (place[p], 0.1, 1.0, 0.0, 0.0) for p in men}
        a = nextin.arrivals(self.f[self.f["match_id"] == "c"])
        self.assertEqual(*(nextin.choices("odi", a, {("c", "X"): xi}, known, {})["pick"].tolist() for xi in (self.xi, self.xi[::-1])))

    def test_a_record_leans_on_the_men_of_his_place(self):
        """Without a ball faced a man has the usual rates of his place; with many he has his own."""
        r = nextin.Records(self.f, "odi")
        rate = lambda k, day="2021-01-01": r.of(f"p{k}", k + 1.0, pd.Timestamp(day))
        hit, hold = r.of("nobody", 1.0, pd.Timestamp("2021-01-01"))
        self.assertAlmostEqual(hit, (r.rate[0] / r.mean[0] - 1) / 0.15)
        self.assertAlmostEqual(hold, np.log(r.stay[0] / r.mean[1]) / 0.4)
        self.assertEqual(r.of("p3", 4.0, pd.Timestamp("2019-01-01")), r.of("nobody", 4.0, pd.Timestamp("2019-01-01")))
        self.assertTrue(np.isfinite([rate(k) for k in range(9)]).all())

    def test_a_run_out_counts_for_the_man_who_was_out(self):
        """At whichever end; a stumping off a wide counts too, a man who retires is not out."""
        def held(k, **row):
            f = self.f.reset_index(drop=True)
            at = f.index[(f["match_id"] == "a") & (f["batter"] == "p0") & (f["non_striker"] == "p1") & (f["cls"] == "r1")][0]
            for c, v in row.items():
                f.loc[at, c] = v
            r = nextin.Records(f, "odi").past[f"p{k}"][1][1]
            return r.tolist()
        self.assertEqual((held(0), held(1)), ([9.0, 10.0, 1.0], [4.0, 5.0, 1.0]))
        out = dict(cls="runout", player_out="p1", wicket_kind="run out")
        self.assertEqual((held(0, **out), held(1, **out)), ([9.0, 10.0, 1.0], [4.0, 5.0, 2.0]))
        self.assertEqual(held(0, cls="wide", player_out="p0", wicket_kind="stumped"), [8.0, 9.0, 2.0])
        self.assertEqual(held(0, player_out="p0", wicket_kind="retired hurt"), [9.0, 10.0, 1.0])

    def test_what_the_simulator_is_told(self):
        """Each man's facts by name and an average side's by place, from the matches before the day."""
        xi, day, asked = self.xi[::-1], pd.Timestamp("2020-03-01"), []
        m = pd.DataFrame({"match_id": [*"abc"], "date": self.f.drop_duplicates("match_id")["date"].tolist(), "team1": "X", "team2": "Y", "players": json.dumps({"X": xi, "Y": []})})
        tables = {"matches.parquet": m, "styles.parquet": pd.DataFrame({"bat_hand": ["L"]}, index=["p5"])}
        with unittest.mock.patch.object(pd, "read_parquet", side_effect=lambda path, **k: tables[path.name]), \
                unittest.mock.patch.object(nextin, "weights", side_effect=lambda t, before: asked.append((t["date"].max(), before)) or {"nth1": -1.0}), \
                unittest.mock.patch.object(nextin, "FIRST", pd.Timestamp("2019-01-01")):
            f = self.f.assign(reduced=False, runs_bat=self.f["runs_bat"] * np.where(self.f["batter"] == "p5", 2, 1))
            got = nextin.put({"batters": {"p5": {"b": 1}, "p9": {}, "stranger": {}}}, "odi", day, f)
            self.assertEqual(got, nextin.put({"batters": {"p5": {"b": 1}, "p9": {}, "stranger": {}}}, "odi", day, f[f["date"] < day]))
        self.assertEqual(asked, [(pd.Timestamp("2020-02-01"), day)] * 2)
        known = nextin.Known("odi", f[f["date"] < day])
        place, came, loose, hit, hold = known("X", day, ["p5"])["p5"]
        np.testing.assert_allclose((place, came, loose), (6.0, 40 / 300, looseness([6, 6])), atol=1e-8)
        self.assertGreater(abs(hit - hold), 0.1)
        self.assertEqual(got["batters"], {"p5": {"b": 1, "next": [round(v, 3) for v in (hit, hold, place, came, loose)]}, "p9": {"next": got["batters"]["p9"]["next"]}, "stranger": {}})
        self.assertEqual((got["next"]["of"], got["next"]["weights"]), (300, {"nth1": -1.0}))
        self.assertEqual([u[0] for u in got["next"]["usual"]], [float(k) for k in range(1, 12)])
        np.testing.assert_allclose(got["next"]["usual"][5], known("X", pd.Timestamp("2020-02-01"), ["p5"])["p5"], atol=6e-4)


@unittest.skipIf(numba is None, "numba not installed")
class Fitted(unittest.TestCase):
    def test_the_weights_that_made_the_choices_are_found(self):
        rng, true = np.random.default_rng(4), {"nth1": -1.5, "nth2": -2.0, "hit_o": 1.2, "opp": 0.6, "late": -1.0, "up_due": 0.8, "up_first": -0.7}
        n, X, pick, p0 = 6000, [], [], []
        for _ in range(n):
            m = 5
            place, o, loose = np.sort(rng.uniform(3, 11, m)), rng.random(), rng.uniform(0.5, 3, m)
            x = np.c_[np.arange(m), place - place[0], place, rng.random(m), loose, rng.normal(size=(m, 2)), rng.random(m) < 0.4, np.full(m, o), np.full(m, rng.integers(1, 6)), np.zeros(m),
                      np.full(m, loose[0])]
            s = sum(true.get(k, 0.0) * v for k, v in nextin.terms("odi", x).items())
            p0.append(np.exp(s) / np.exp(s).sum())
            X.append(x), pick.append(rng.choice(m, p=p0[-1]))
        t = {"key": "odi", "X": np.concatenate(X), "size": np.full(n, 5), "start": 5 * np.arange(n), "pick": np.array(pick), "date": np.full(n, np.datetime64("2020-01-01", "ns")), "match": np.arange(n)}
        w = nextin.weights(t, "2020-06-01")
        for k in ("nth1", "nth2", "hit_o", "opp", "up_due", "up_first"):
            self.assertAlmostEqual(w[k], true[k], delta=0.35, msg=k)
        s = sum(w[k] * v for k, v in nextin.terms("odi", t["X"]).items()).reshape(n, 5)
        p = np.exp(s) / np.exp(s).sum(1, keepdims=True)
        self.assertLess(np.abs(p - np.array(p0)).mean(), 0.02)


if __name__ == "__main__":
    unittest.main()
