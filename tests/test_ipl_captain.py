"""The captain's choice of bowler in T20s (models/ipl/captain.py): both simulators know the same facts and give them the same score, the overs
keep the laws, a fixed list of bowlers is kept to, and the men picked are those the weights ask for."""
import json
import shutil
import subprocess
import tempfile
import unittest

import numpy as np

from models.ipl import captain, sim
from models.ipl.config import EXPORT, ROOT

try:
    import numba
    from models.intl import captain as shared
except ImportError:   # numba is not in the locked test requirements
    shared = None

HAS_NODE = shutil.which("node") is not None
JS = str(ROOT / "docs" / "models" / "ipl" / "sim.js")
# weights that make every kind of fact count: a new man, a spell, wickets, runs, overs left, hands
WEIGHTS = {"share0": 1.0, "share1": 0.6, "share2": 0.9, "cont0": 2.0, "cont1": 1.0, "cont2": 1.5, "back0": 0.5, "left": 0.5, "spell2": -0.4, "used2_6": -0.6, "used3_12": -0.7, "used1_16": 0.5,
           "few1_10": -0.6, "late0_14": 0.8, "late2_8": -1.5, "late3_18": 1.0, "rest6": 0.4, "opens": 0.6, "first_change": 1.0, "saved9": -2.0, "saved18": 1.5, "pace_saved8": -0.7, "spin_from6": 0.7, "spin_from18": -1.0, "off": -0.5, "off_left1": 0.8,
           "leg_left2": -0.9, "new_late": -0.8, "share_new": 0.4, "usual_new": 0.5, "usual_back_late": 0.7, "wickets_cont": 0.3, "dear_cont": -0.4, "dear_back": -0.3, "hit_cont": -1.2,
           "struck": 0.8, "fell_new": -0.4}


def node(script, *data):
    """What a script prints as JSON, given S = the browser engine and d = the data."""
    with tempfile.NamedTemporaryFile("w", suffix=".json") as t:
        json.dump(data[0] if len(data) == 1 else data, t)
        t.flush()
        js = f"const S=require({json.dumps(JS)}),d=JSON.parse(require('fs').readFileSync(process.argv[1]));console.log(JSON.stringify({script}))"
        return json.loads(subprocess.run(["node", "-e", js, t.name], capture_output=True, text=True, check=True).stdout)


class Watched(captain.Attack):
    """A captain who writes down every over: [the over, who bowled it, the score and wickets before it, left-handers in, its runs and wickets against the bowler]."""

    def begin(self, n):
        super().begin(n)
        self.log = []

    def pick(self, u, o, balls, runs, wkts, score, down, fell, lefts):
        j = super().pick(u, o, balls, runs, wkts, score, down, fell, lefts)
        self.log.append([np.full(len(j), o), j, score.copy(), down.copy(), lefts.copy()])
        return j

    def bowled(self, o, j, runs, wkts):
        super().bowled(o, j, runs, wkts)
        self.log[-1] += [runs.copy(), wkts.copy()]


def innings(P, men, order, n, seed=1):
    """Simulated first innings against a side's men: the result, and one row an over bowled, by simulation: [simulation, over, bowler, score and wickets
    before it, left-handers in, runs and wickets against the bowler]."""
    side = Watched(P, men)
    res = sim.sim_innings(P, np.random.default_rng(seed), n, order, side, P.raw["venue_neutral"], np.zeros(sim.NC), 1)
    v = np.stack([np.stack([np.arange(n), *row], 1) for row in side.log], 1).reshape(n * 20, -1)
    return res, v[v[:, 1] * 6 < res["legal"][v[:, 0].astype(int)]]


class Attack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads((EXPORT / "sim_params.json").read_text())
        cls.raw["captain"] = WEIGHTS
        cls.P = sim.Params(cls.raw)
        teams = json.loads((EXPORT / "teams.json").read_text())["teams"]
        cls.teams = [{"name": t["name"], "order": t["order"], "plan": t["plan"], "venue": t["home_venue"]} for t in teams]
        cls.men = [[{"id": x["id"], "usual": [x["pp"] + .1, x["mid"] + .2, x["death"] + .1]} for x in t["plan"]] for t in cls.teams]

    def test_the_overs_keep_the_laws(self):
        for men in self.men[:3]:
            res, v = innings(self.P, men, self.teams[-1]["order"], 400)
            same = v[1:, 0] == v[:-1, 0]
            self.assertTrue((v[1:, 2] != v[:-1, 2])[same].all())                         # nobody bowls two in a row
            self.assertLessEqual(np.bincount((v[:, 0] * len(men) + v[:, 2]).astype(int)).max(), 4)
            self.assertEqual(int(res["legal"].max()), 120)
            np.testing.assert_array_equal(np.bincount(v[:, 0].astype(int)), np.ceil(res["legal"] / 6))
            who = np.full((400, 20), -1)
            who[v[:, 0].astype(int), v[:, 1].astype(int)] = v[:, 2]
            self.assertGreater(len(np.unique(who, axis=0)), 300)                         # it is no fixed list

    def test_five_men_with_four_each_get_through(self):
        men = [{"id": x["id"], "usual": [1.2, 1.8, 1.0]} for x in self.men[0][:5]]
        res, v = innings(self.P, men, self.teams[-1]["order"], 300)
        full = res["legal"][v[:, 0].astype(int)] == 120
        each = np.unique(v[full][:, [0, 2]], axis=0, return_counts=True)[1]
        self.assertGreater(len(each), 500)
        self.assertTrue((each == 4).all())

    def test_a_list_of_bowlers_is_kept_to(self):
        A, B = ({k: t[k] for k in ("name", "order", "plan")} for t in self.teams[:2])
        plain = sim.Params({k: v for k, v in self.raw.items() if k != "captain"})
        fixed = {**A, "schedule": sim.bowling_schedule(A["plan"])}, {**B, "schedule": sim.bowling_schedule(B["plan"])}
        one = sim.sim_match(plain, A, B, None, n=200, seed=3, bat_first="A")
        two = sim.sim_match(self.P, *fixed, None, n=200, seed=3, bat_first="A")
        np.testing.assert_array_equal(one["A"]["score"], two["A"]["score"])
        np.testing.assert_array_equal(one["winA"], two["winA"])

    def test_who_bowled_when_is_counted(self):
        for men in self.men[:2]:
            res, v = innings(self.P, men, self.teams[-1]["order"], 400)
            when = np.zeros((20, len(men)))
            np.add.at(when, (v[:, 1].astype(int), v[:, 2].astype(int)), 1 / 400)
            np.testing.assert_allclose(res["bowl_when"], when, atol=1e-9)
            self.assertAlmostEqual(float(res["bowl_when"][0].sum()), 1.0)

    @unittest.skipIf(shared is None, "numba not installed")
    def test_the_export_says_who_bowls_when(self):
        from models.ipl.export import bowling, history
        men = [{"id": "a", "usual": [2.0, 1.0, 1.0]}, {"id": "b", "usual": [0.5, 2.0, 0.0]}]
        a, b = np.zeros((20, 2)), np.zeros((20, 2))
        a[0, 0], b[0, 1] = 1.0, 1.0
        out = bowling({"name": "X", "attack": men}, [{"when": {"X": a, "Y": b}}, {"when": {"X": b}}, {"when": {"Z": b}}])
        self.assertEqual([x["id"] for x in out], ["a", "b"])
        self.assertEqual([x["when"][0] for x in out], [0.5, 0.5])
        self.assertEqual([x["usual"] for x in out], [x["usual"] for x in men])
        self.assertIsNone(bowling({"name": "X", "attack": None}, []))
        self.assertIsNone(history(sim.Params({k: v for k, v in self.raw.items() if k != "captain"}), None))   # the older design names its sides by the season

    @unittest.skipIf(not HAS_NODE, "node not installed")
    def test_the_page_lets_the_captain_choose(self):
        A, B = ({k: t[k] for k in ("name", "order", "plan")} for t in self.teams[:2])
        script = ("(async()=>{globalThis.self=globalThis;self.IPLSim=S;const m=await import(d.run),opts={venue:null},P=S.prepare(d.raw),of=(A,B)=>S.simMatchRaw(P,A,B,{venue:null,n:300,seed:7*7919+1}),"
                  "go=(A,B)=>m.run({sp:d.raw,A,B,opts,sims:300},{shard:0,shards:1,seed:7,progress(){}}).main,one=x=>JSON.stringify(x),list=t=>({...t,schedule:S.bowlingSchedule(t.plan)});"
                  "console.log(one([one(go({...d.A,captain:true},{...d.B,captain:true}))===one(of(d.A,d.B)),one(go(d.A,d.B))===one(of(list(d.A),list(d.B))),one(of(d.A,d.B))===one(of(list(d.A),list(d.B)))]))})()")
        with tempfile.NamedTemporaryFile("w", suffix=".json") as t:
            json.dump({"raw": self.raw, "A": A, "B": B, "run": JS.replace("sim.js", "sim-run.js")}, t)
            t.flush()
            js = f"const S=require({json.dumps(JS)}),d=JSON.parse(require('fs').readFileSync(process.argv[1]));{script}"
            got = json.loads(subprocess.run(["node", "-e", js, t.name], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(got, [True, True, False])

    def test_a_term_nobody_knows_is_refused(self):
        with self.assertRaisesRegex(ValueError, "wind"):
            captain.Attack(sim.Params({**self.raw, "captain": {"share0": 1.0, "wind": 1.0}}), self.men[0])

    @unittest.skipIf(not HAS_NODE, "node not installed")
    def test_both_engines_give_the_same_facts_the_same_score(self):
        rng, n = np.random.default_rng(5), 2000
        o = rng.integers(0, 20, n)
        used = np.minimum(rng.integers(0, 4, n) * (rng.random(n) < .8), (o + 1) // 2)
        new = used == 0
        f = dict(o=o, used=used, gap=np.where(new, 99, np.where(rng.random(n) < .4, 2, rng.integers(3, 20, n))), L=np.where(new, 0, np.minimum(rng.integers(1, 4, n), np.maximum(used, 1))),
                 **{k: rng.random(n) * (rng.random(n) < .85) for k in ("sh", "sh0", "sh2")}, tot=rng.random(n) * 5, spin=(rng.random(n) < .4).astype(int),
                 wk=rng.integers(0, 6, n) * ~new, conc=rng.integers(0, 60, n) * ~new, lw=rng.integers(0, 4, n) * ~new, lc=rng.integers(0, 32, n) * ~new,
                 rr=12 * rng.random(n), fell=rng.integers(0, 3, n), lefts=rng.integers(0, 3, n))
        f["turn"] = f["spin"] * rng.integers(0, 3, n)
        T = captain.terms(f)
        self.assertEqual(tuple(T), captain.NAMES)
        for k, x in T.items():
            self.assertGreater(np.ptp(x), 0, k)                                       # every term is tried
        b = {k: round(float(v), 3) for k, v in zip(T, rng.normal(size=len(T)))}
        rows = [{k: float(f[k][i]) for k in f} for i in range(n)]
        z = node("d.f.map(f=>S.captainScore(S.captainOf(d.b),f))", dict(b=b, f=rows))
        np.testing.assert_allclose(z, sum(b[k] * x for k, x in T.items()), atol=1e-9)
        with self.assertRaises(subprocess.CalledProcessError):
            node("S.captainOf(d)", {"share0": 1.0, "wind": 1.0})

    @unittest.skipIf(not HAS_NODE, "node not installed")
    def test_both_engines_use_the_men_alike(self):
        A, B = ({**{k: t[k] for k in ("name", "order", "plan")}, "attack": m} for t, m in zip(self.teams[:2], self.men[:2]))
        n = 6000
        py = sim.summarize(sim.sim_match(self.P, A, B, self.teams[0]["venue"], n=n, seed=2, bat_first="A"), A, B)
        js = node("S.simMatch(S.prepare(d[0]),d[1],d[2],{venue:d[3],n:d[4],seed:2,batFirst:'A'})", self.raw, A, B, self.teams[0]["venue"], n)
        for side, men in (("A", self.men[0]), ("B", self.men[1])):
            for x in men:
                a, b = py[side]["players"][x["id"]], js[side]["players"][x["id"]]
                self.assertAlmostEqual(a["overs_mean"], b["overs_mean"], delta=.09, msg=x["id"])
                self.assertAlmostEqual(a["conceded_mean"], b["conceded_mean"], delta=1.1, msg=x["id"])
        self.assertAlmostEqual(py["p_win_A"], js["p_win_A"], delta=.035)

    @unittest.skipIf(shared is None, "numba not installed")
    def test_simulated_choices_are_those_the_weights_ask_for(self):
        """The overs of simulated innings walked through the fitting side: with the facts it keeps and the weights the simulator had, each fact
        of the man chosen must come out as often as it should."""
        from models.intl.captain import FACTS, _chances, _facts
        men, n = self.men[1], 250
        res, v = innings(self.P, men, self.teams[-1]["order"], n, seed=4)
        i, last_over = v[:, 0].astype(int), np.r_[np.diff(v[:, 0]) != 0, True]
        runs = np.where(last_over, res["score"][i], np.r_[v[1:, 3], 0]) - v[:, 3]
        falls = np.where(last_over, res["wk"][i], np.r_[v[1:, 4], 0]) - v[:, 4]
        last = np.flatnonzero(last_over) + 1
        first = np.r_[0, last[:-1]]
        A = captain.Attack(self.P, men)
        share = np.zeros((n, captain.MOST, 4))
        share[:, :len(men), :3], share[:, :len(men), 3] = A.share, A.tot
        kind = np.zeros((2, n, captain.MOST))
        kind[0, :, :len(men)], kind[1, :, :len(men)] = A.spin, A.turn
        N = len(v) * captain.MOST
        out, size, pick, row = np.zeros((N, len(FACTS))), *(np.zeros(len(v), np.int64) for _ in range(3))
        r, c = _facts(v[:, 1].astype(np.int64), np.ones(len(v)), runs.astype(float), v[:, 6].astype(float), v[:, 7].astype(float), falls.astype(float), np.zeros(len(v)),
                      v[:, 5].astype(float), v[:, 2].astype(np.int64), first, last, share, *kind, np.full(n, len(men)), captain.CAP, captain.OF, np.array(captain.PHASES), 0,
                      out, size, pick, row)
        self.assertEqual(c, len(v))
        t = dict(size=size[:c], start=np.r_[0, np.cumsum(size[:c])[:-1]], pick=pick[:c])
        T = captain.columns(None, out[:r])
        Z = np.stack(list(T.values()), 1)
        P, _ = _chances(t, Z, np.array([WEIGHTS.get(k, 0.0) for k in T]))
        y, by = np.zeros(r), np.repeat(np.arange(c), t["size"])
        y[t["start"] + t["pick"]] = 1
        each = lambda x: np.stack([np.bincount(by, x[:, j], c) for j in range(x.shape[1])], 1)
        spread = (each(Z ** 2 * P[:, None]) - each(Z * P[:, None]) ** 2).sum(0)
        z = (Z * (y - P)[:, None]).sum(0) / np.sqrt(np.maximum(spread, 0.5 * (Z ** 2).max(0) + 1e-9))
        self.assertLess(np.abs(z).max(), 4.2, list(T)[np.abs(z).argmax()])
        self.assertLess(np.sqrt((z ** 2).mean()), 1.4)


if __name__ == "__main__":
    unittest.main()
