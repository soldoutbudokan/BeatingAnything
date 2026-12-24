"""The captain's choice of bowler (models/intl/captain.py, nextBowler in docs/models/cricket/sim.js): both sides know the same facts and give
them the same score, simulated innings keep the laws, and the fit finds the weights that made the choices."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from models.intl import config
from models.intl.uncertainty import simcheck

try:
    import numba
    from models.intl import captain
except ImportError:   # numba is not in the locked test requirements
    captain = None

HAS_NODE = shutil.which("node") is not None
# weights that make every kind of fact count: a new man, a spell, wickets, runs, overs left
WEIGHTS = {"odi": {"share0": 1.0, "share1": 0.7, "share2": 0.9, "cont0": 2.0, "cont1": 1.5, "cont2": 1.0, "back0": 0.3, "usual_new": 0.5, "usual_back": 0.4, "left": 0.6,
                   "spell4": -0.8, "struck": 0.9, "hit": -1.2, "dear_back": -0.3, "wickets_back": 0.3, "opens": 1.0, "spin_new": -0.7, "kept40": 0.8, "fell_new": -0.4,
                   "spin_from15": 0.6, "spin_from48": -1.5, "late5_8": -2.0, "late7_30": -1.5, "used5_15": -0.5, "used8_35": -0.6, "few3_25": -0.4, "few_20": 0.3, "to_come": 0.2, "must": 0.5,
                   "pace_saved35": -0.7, "one_left": 1.0, "hold_two": -0.5, "off": -0.3, "off_left2": 1.0, "leg_left1": -0.6},
           "test": {"share0": 1.0, "share1": 0.8, "share2": 0.9, "cont0": 3.0, "cont1": 2.5, "cont2": 2.5, "pace_spell5": -1.0, "spin_cont1": 0.8, "rest": 0.5, "load": -3.0,
                    "pace_used5_20": 0.4, "pace_used10_35": -0.7, "spin_used3_20": 0.5, "opener_used7_20": -1.0, "opener_used10_80": 1.0, "pace_rest5": -0.5, "pace_rest14": 0.6,
                    "spin_rest10": 0.4, "day_new20": 0.8, "ball_opener": 2.0, "ball_waits": -1.5, "hit_back": -0.4, "load0": 1.0, "opens_usual": -0.5,
                    "usual_new": 0.6, "usual_new_late": 0.2, "struck": 1.2, "hit": -0.8, "dear_cont": -0.2, "ball_spin": -1.0, "opens": 1.0, "spin_fourth": 0.5, "spin_wear": 0.4, "ball_fresh": 1.0, "ball_tired": -0.8,
                    "spin_from0": -1.0, "spin_from55": 0.5, "off_left1": 0.5, "leg_left2": -0.7}}


def simulate(fmt, n=40, weights=None, sixth=False, **opts):
    """The deliveries of the first made-up fixture under a captain: rows [innings, over, striker, partner, bowler, legal balls before, outcome,
    bat runs, runs, ...] and the innings in order. sixth: the side in the field has another man to turn to."""
    job = dict(simcheck.fixtures(fmt)[0], n=n)
    if sixth:
        job["B"] = dict(job["B"], plan=[{"id": e, "pp": 2, "mid": 6, "death": 2} for e in job["B"]["order"][5:11]])
    params = dict(simcheck.synthetic_params(fmt), captain=WEIGHTS[fmt] if weights is None else weights)
    r = simcheck.run_cli(params, [dict(job, opts=dict(job["opts"], batFirst="A", diag="balls", **opts))], hists=[])["home"]["diag"]
    return job, r["balls"], r["inn"]


def overs(balls):
    """One row an over: innings number (over all simulations), innings of the match, over, bowler, runs, runs he conceded, wickets, all that fell,
    legal balls, striker and partner at its first ball."""
    out, inn, key, last = [], -1, None, 999
    for b in balls:
        if key is None or b[0] != key[0] or b[1] < key[1] or b[5] < last:
            inn += 1
            key = None
        if key != (b[0], b[1]):
            key = (b[0], b[1])
            out.append([inn, b[0], b[1], b[4], 0, 0, 0, 0, 0, b[2], b[3]])
        o, last = out[-1], b[5]
        o[4] += b[8]
        o[5] += b[8] if b[6] != 2 else 0
        o[6] += b[6] == 3
        o[7] += b[6] in (3, 4)
        o[8] += b[6] > 1
    return np.array(out)


@unittest.skipUnless(HAS_NODE, "node not installed")
class Simulated(unittest.TestCase):
    def test_every_innings_can_be_finished_within_the_laws(self):
        """Nobody bowls two overs running, an ODI bowler has ten at most, and the men left can always bowl the overs left: with five
        bowlers of ten overs each, one wrong choice at 40 overs leaves an innings that cannot be finished."""
        for fmt in ("odi", "test"):
            _, balls, _ = simulate(fmt, 120)
            v = overs(balls)
            for i in np.unique(v[:, 0]):
                x = v[v[:, 0] == i]
                self.assertTrue((np.diff(x[:, 2]) == 1).all())
                self.assertTrue((np.diff(x[:, 3]) != 0).all(), fmt)
                if fmt == "odi":
                    self.assertLessEqual(np.bincount(x[:, 3]).max(), 10)
                    if x[:, 7].sum() < 10 and x[0, 1] == 1:
                        self.assertEqual(len(x), 50)

    def test_a_bowler_on_a_good_day_bowls_more(self):
        """With a weight on wickets the overs of a man who took one in the first ten go up; without it they do not."""
        got = {}
        for w in (0.0, 1.5):
            _, balls, _ = simulate("odi", 500, {"share0": 1.0, "share1": 1.0, "share2": 1.0, "wickets_cont": w, "wickets_back": w}, sixth=True)
            v = overs(balls)
            v = v[v[:, 1] == 1]
            early = v[v[:, 2] < 10]
            wk, n = np.zeros((v[:, 0].max() + 1, 6)), np.zeros((v[:, 0].max() + 1, 6))
            np.add.at(wk, (early[:, 0], early[:, 3]), early[:, 6])
            np.add.at(n, (v[:, 0], v[:, 3]), 1)
            a = wk[:, 0] > 0          # the first man of the plan
            full = np.isin(np.arange(len(n)), v[v[:, 2] == 49][:, 0])
            got[w] = n[a & full, 0].mean() - n[~a & full, 0].mean()
        self.assertLess(abs(got[0.0]), 0.7)
        self.assertGreater(got[1.5], got[0.0] + 0.7)

    def test_a_sides_own_list_of_overs_is_kept(self):
        job = simcheck.fixtures("odi")[0]
        ids = [e["id"] for e in job["B"]["plan"]]
        job = dict(job, n=20, B=dict(job["B"], schedule=[ids[o % 5] for o in range(50)]), opts=dict(job["opts"], batFirst="A", diag="balls"))
        r = simcheck.run_cli(dict(simcheck.synthetic_params("odi"), captain=WEIGHTS["odi"]), [job], hists=[])["home"]["diag"]["balls"]
        self.assertTrue(all(b[4] == b[1] % 5 for b in r if b[0] == 1))

    def test_a_term_it_does_not_know_is_refused(self):
        with self.assertRaises(subprocess.CalledProcessError):
            simulate("odi", 1, {"share0": 1.0, "wind": 1.0})


@unittest.skipIf(captain is None or not HAS_NODE, "numba or node not installed")
class BothSides(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.threads = numba.get_num_threads()
        numba.set_num_threads(1)

    @classmethod
    def tearDownClass(cls):
        numba.set_num_threads(cls.threads)

    def test_the_same_facts_get_the_same_score(self):
        rng, n = np.random.default_rng(5), 1500
        for key in ("odi", "test"):
            test, f = key == "test", {k: i for i, k in enumerate(captain.FACTS)}
            X = np.zeros((n, len(f)))
            o = rng.integers(0, 170 if test else 50, n)
            used = np.minimum(rng.integers(0, 40 if test else 10, n) * (rng.random(n) < 0.8), (o + 1) // 2)
            new = used == 0
            X[:, f["o"]], X[:, f["used"]], X[:, f["inn"]] = o, used, rng.integers(1, 5 if test else 3, n)
            X[:, f["gap"]] = np.where(new, 99, np.where(rng.random(n) < 0.4, 2, rng.integers(3, 80, n)))
            X[:, f["L"]] = np.where(new, 0, np.minimum(rng.integers(1, 14, n), np.maximum(used, 1)))
            for k in ("sh", "sh0", "sh2"):
                X[:, f[k]] = rng.random(n) * (rng.random(n) < 0.85)
            for k, top in (("wk", 8), ("conc", 90), ("lw", 4), ("lc", 26)):
                X[:, f[k]] = rng.integers(0, top, n) * ~new
            X[:, f["tot"]], X[:, f["spin"]], X[:, f["rr"]] = rng.random(n) * (1 if test else 12), rng.random(n) < 0.4, 8 * rng.random(n)
            X[:, f["wt"]], X[:, f["fell"]], X[:, f["clock"]] = rng.integers(0, 10, n), rng.integers(0, 3, n), 440 * rng.random(n) * test
            X[:, f["turn"]], X[:, f["lefts"]] = X[:, f["spin"]] * rng.integers(0, 3, n), rng.integers(0, 3, n)
            T = captain.terms(key, X)
            b = {k: round(float(v), 3) for k, v in zip(T, rng.normal(size=len(T)))}
            js = ("const S=require(process.argv[1]),d=JSON.parse(require('fs').readFileSync(process.argv[2]));const g=S.captainOf(d.b,d.test);"
                  "console.log(JSON.stringify(d.f.map(f=>S.captainScore(d.test,g,f))))")
            with tempfile.NamedTemporaryFile("w", suffix=".json") as t:
                json.dump(dict(b=b, test=test, f=[dict(zip(captain.FACTS, map(float, r))) for r in X]), t)
                t.flush()
                sim = config.ROOT / "docs" / "models" / "cricket" / "sim.js"
                z = json.loads(subprocess.run(["node", "-e", js, str(sim), t.name], capture_output=True, text=True, check=True).stdout)
            np.testing.assert_allclose(z, sum(b[k] * v for k, v in T.items()), atol=1e-9, err_msg=key)

    def test_simulated_choices_are_those_the_weights_ask_for(self):
        """Every over of simulated matches walked through the fitting side: it must find every choice open, and with the facts it keeps and
        the weights the simulator had, each fact of the man chosen must come out as often as it should."""
        for key, n in (("odi", 80), ("test", 25)):
            job, balls, inns = simulate(key, n)
            v = overs(balls)
            first = np.flatnonzero(np.r_[True, np.diff(v[:, 0]) != 0])
            last = np.r_[first[1:], len(v)]
            clock = v[:, 8].cumsum() - v[:, 8]
            start = np.r_[0, np.cumsum(np.diff(v[first, 1]) < 0)]                  # which match an innings is of
            begin = np.array([clock[first[np.argmax(start == m)]] for m in start])
            share, spin, turn = np.zeros((len(first), captain.MOST, 4)), np.zeros((len(first), captain.MOST)), np.zeros((len(first), captain.MOST))
            params = simcheck.synthetic_params(key)
            left = {t: np.array([params["batters"].get(p, {}).get("hand") == "L" for p in job[t]["order"]], float) for t in "AB"}
            lefts = np.zeros(len(v))
            for k, a in enumerate(first):
                bat = "A" if inns[k][1] else "B"
                side = job["B" if bat == "A" else "A"]
                lefts[a:last[k]] = left[bat][v[a:last[k], 9]] + left[bat][v[a:last[k], 10]]
                S = np.array([[e[p] for p in (("pp", "mid", "death") if key == "odi" else ("nb", "mid", "old"))] for e in side["plan"]], float)
                share[k, :len(S), :3] = S / S.sum(0)
                share[k, :len(S), 3] = share[k, :len(S), :3] @ captain.WHOLE[key]
                spin[k, :len(S)] = [params["bowlers"][e["id"]]["spin"] for e in side["plan"]]
                turn[k, :len(S)] = [captain.TURN.get(params["bowlers"][e["id"]]["sub"], 0) for e in side["plan"]]
            N = len(v) * captain.MOST
            out, size, pick, row = np.zeros((N, len(captain.FACTS))), *(np.zeros(len(v), np.int64) for _ in range(3))
            r, c = captain._facts(v[:, 2], v[:, 1].astype(float), v[:, 4].astype(float), v[:, 5].astype(float), v[:, 6].astype(float), v[:, 7].astype(float),
                                  (clock - np.repeat(begin, last - first)) / 6.0, lefts, v[:, 3], first, last, share, spin, turn, np.full(len(first), 5),
                                  config.FORMATS[key].max_bowler_overs, 50, np.array(captain.PHASES[key]), 0, out, size, pick, row)
            self.assertEqual(c, len(v))
            t = dict(size=size[:c], start=np.r_[0, np.cumsum(size[:c])[:-1]], pick=pick[:c])
            T = captain.terms(key, out[:r])
            Z = np.stack(list(T.values()), 1)
            P, _ = captain._chances(t, Z, np.array([WEIGHTS[key].get(k, 0.0) for k in T]))
            y, g = np.zeros(r), np.repeat(np.arange(c), t["size"])
            y[t["start"] + t["pick"]] = 1
            each = lambda x: np.stack([np.bincount(g, x[:, j], c) for j in range(x.shape[1])], 1)                  # sums over a choice's candidates
            spread = (each(Z ** 2 * P[:, None]) - each(Z * P[:, None]) ** 2).sum(0)                                # what the chances say, not what came out
            z = (Z * (y - P)[:, None]).sum(0) / np.sqrt(np.maximum(spread, 0.5 * Z.max(0) ** 2 + 1e-9))
            self.assertLess(np.abs(z).max(), 4.2, (key, list(T)[np.abs(z).argmax()]))
            self.assertLess(np.sqrt((z ** 2).mean()), 1.4)


@unittest.skipIf(captain is None, "numba not installed")
class Fit(unittest.TestCase):
    def test_who_can_still_finish_an_innings(self):
        """The rule against every order of the overs left, for four men with two overs each."""
        def possible(rest, prev, left):
            return left == 0 or any(rest[k] and k != prev and possible(rest[:k] + (rest[k] - 1,) + rest[k + 1:], k, left - 1) for k in range(len(rest)))
        for used in np.ndindex(3, 3, 3, 3):
            for left in range(0, 6):
                for j in range(4):
                    if used[j] < 2:
                        rest = tuple(2 - u - (k == j) for k, u in enumerate(used))
                        self.assertEqual(bool(captain._enough(np.array(used, float), j, 2, left)), possible(rest, j, left), (used, j, left))

    def test_the_weights_behind_the_choices_are_found(self):
        rng, n = np.random.default_rng(3), 6000
        size = rng.integers(3, 8, n)
        start = np.r_[0, np.cumsum(size)[:-1]]
        X, b = rng.normal(size=(size.sum(), 4)), np.array([0.8, -0.5, 0.0, 1.5])
        g = np.repeat(np.arange(n), size)
        u = X @ b + rng.gumbel(size=len(X))
        pick = np.array([u[a:a + s].argmax() for a, s in zip(start, size)])
        got, se = captain.fit_terms(dict(size=size, start=start, pick=pick), X, np.ones(n))
        self.assertTrue((np.abs(got - b) < 4 * se).all(), (got, se))
        self.assertLess(se.max(), 0.04)
        self.assertEqual(len(g), len(X))


if __name__ == "__main__":
    unittest.main()
