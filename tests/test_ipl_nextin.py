"""Who comes in at a wicket in the IPL (models/ipl/nextin.py): which eleven could bat, a man's usual place and time, the Python simulator against the
page's, and the order kept to without weights."""
import json
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl import nextin as shared
from models.intl.orders import looseness
from models.ipl import nextin, process, sim
from models.ipl.config import EXPORT, ROOT

HAS_NODE = shutil.which("node") is not None
USUAL = [[1.1 + k, min(0.1 * k, 1.0), 1.4, 0.3 - 0.2 * k, 0.8 - 0.25 * k] for k in range(11)]
# weights under which nearly everybody's facts count
WEIGHTS = {"nth1": -0.3, "nth2": -0.6, "nth3": -0.9, "nth4": -1.2, "nth5": -1.4, "gap1": -0.4, "gap2": -0.3, "gap3": -0.6, "gap_o": -0.5, "hit": -0.1, "hit_o": 1.5, "hit_wk": -0.1,
           "hold": 0.4, "hold_o": 0.3, "opp": 0.4, "opp_early": 0.3, "soon": -2.5, "late": -1.5, "late2": -3.0, "came_o": -1.0, "came_wk": 0.2,
           "up_first": -0.4, "up_five": -0.2, "up_due": 0.6, "up_loose": -0.3}


# weights that leave no choice, for sides whose men usually come in as they are listed, just before half way, the ninth of them at the very end
KEEP = {**{f"nth{k}": -30.0 * k for k in range(1, 6)}, "nth_more": -30.0}
FORCED = {"hand": {"opp": 400.0}, "first": {"up_first": 200.0}, "five": {"up_five": 200.0}, "half": {"late": -3e5}}
HANDS = "RLRLLRLRRLR"


def sent(rule, been, wk, mate, half):
    """Who comes in under KEEP and one of FORCED. been: who has been in; mate: the man still in; half: whether half of the innings has gone."""
    left = [k for k in range(11) if k not in been]
    q = {"hand": [k for k in left if HANDS[k] != HANDS[mate]], "first": left[1:] if wk == 1 else [], "five": left[1:] if wk >= 5 else [], "half": [k for k in left if k == 8 and half]}[rule]
    return (q or left)[0]


class Elevens(unittest.TestCase):
    def test_who_could_bat_when_a_substitute_came_on(self):
        """A side of twelve bats with the substitute if he came in, or if it batted second and the man he came on for did not; else with that man."""
        twelve, eleven = [f"a{k}" for k in range(12)], [f"b{k}" for k in range(11)]
        m = pd.DataFrame({"match_id": [1, 2, 3, 4], "players": [json.dumps({"A": twelve, "B": eleven})] * 4})
        subs = pd.DataFrame({"match_id": [1, 2, 3, 4], "team": "A", "player_in": "a11", "player_out": "a10"})
        q = nextin.elevens(m, subs, {"1": ("A", {"a0", "a11"}), "2": ("A", {"a0"}), "3": ("B", {"a0"}), "4": ("B", {"a0", "a10"})})
        without = {i: ({*twelve} - {*q[i, "A"]}).pop() for i in "1234"}
        self.assertEqual(without, {"1": "a10", "2": "a11", "3": "a10", "4": "a11"})
        self.assertEqual(q["1", "B"], eleven)


class Usual(unittest.TestCase):
    def frame(self, rows):
        """Two balls a man: he comes in at `legal` balls and a partner faces with him."""
        f = pd.DataFrame(rows, columns=["match_id", "date", "comp", "bat_team", "batter", "legal_before"])
        f["non_striker"] = f.groupby("match_id")["batter"].shift(1).fillna(f.groupby("match_id")["batter"].shift(-1))
        return f.assign(date=pd.to_datetime(f["date"]), innings=1, inn=1, wkts_before=0)

    def test_place_and_time_come_from_the_same_matches(self):
        rows = [(f"m{i}", f"2024-04-0{i}", "IPL", "A", p, b) for i in range(1, 5) for p, b in (("u", 0), ("v", 0), ("x", 30 * i))]
        rows += [("t", "2023-12-01", "T20I", "Z", p, b) for p, b in (("u", 0), ("v", 0), ("w", 6), ("x", 90))]
        at = process.places(self.frame(rows))
        q = lambda day: process.usual_spot(at, "x", "A", pd.Timestamp(day), 2024)
        self.assertIsNone(q("2023-12-01"))
        self.assertEqual(q("2023-12-02"), (4.0, 0.75, looseness([4])))
        w, few = 0.5 ** (np.arange(3)[::-1] / process.PLACE_HALF_LIFE), process.PLACE_USUAL
        place, when, loose = q("2024-04-04")
        self.assertAlmostEqual(place, (3 * w.sum() + few * np.mean([4, 3, 3, 3])) / (w.sum() + few))
        self.assertAlmostEqual(when, (w @ [0.25, 0.5, 0.75] + few * np.mean([0.75, 0.25, 0.5, 0.75])) / (w.sum() + few))
        self.assertAlmostEqual(loose, looseness([4, 3, 3, 3]))

    def test_a_shortened_match_says_nothing_of_a_place(self):
        """As in the choice of the next man, which is fitted without them."""
        f = self.frame([(f"m{i}", f"2024-04-0{i}", "IPL", "A", p, b) for i in (1, 2) for p, b in (("u", 0), ("v", 0), ("x", 30 * i))])
        with unittest.mock.patch.object(pd, "read_parquet", return_value=f.assign(reduced=f["match_id"] == "m2")):
            at = process.History.places.func(None)
        self.assertEqual([len(v[0]) for v in at.values()], [1, 1, 1])
        self.assertEqual(process.usual_spot(at, "x", "A", pd.Timestamp("2024-05-01"), 2024)[1], 0.25)

    def test_a_choice_is_made_on_the_season_of_its_match(self):
        """His places in a season and the one before count, more in that season; those of later ones, or of a table that knows only the older, do not."""
        rows = [(f"m{y}", f"{y}-04-01", "IPL", "A", p, b) for y, at in ((2022, 5), (2023, 3), (2024, 2)) for b, p in enumerate([*"abcdefg"[:at], "x"])]
        f = self.frame(rows)
        at, records = process.places(f), types.SimpleNamespace(of=lambda p, place, date: (place, -place))
        day = pd.Timestamp("2024-04-01")
        self.assertEqual(nextin.known_of(at, records)("A", day, ["x", "nobody"]), {"x": (*(q := process.usual_spot(at, "x", "A", day, 2024)), q[0], -q[0])})
        self.assertNotEqual(process.usual_spot(at, "x", "A", day, 2023), q)
        self.assertEqual(nextin.known_of(at, records, 2023)("A", day, ["x"])["x"][:3], process.usual_spot(at, "x", "A", day, 2023))

    def test_the_table_knows_who_is_left_handed(self):
        xi = [f"p{k}" for k in range(11)]
        rows = [dict(match_id=i, date=pd.Timestamp(d), comp="IPL", bat_team="A", batter=xi[k + 1], non_striker=xi[k], innings=1, inn=1, legal_before=6 * k, wkts_before=k, cls="r1", runs_bat=1, bat_pos=k + 2,
                     player_out="", wicket_kind="", reduced=r) for i, d, r in (("1", "2024-04-01", False), ("2", "2024-04-05", False), ("3", "2024-04-09", True)) for k in range(10)]
        f = pd.DataFrame(rows)
        tables = {"matches.parquet": pd.DataFrame({"match_id": [*"123"], "comp": "IPL", "players": json.dumps({"A": xi})}), "styles.parquet": pd.DataFrame({"bat_hand": ["L", "R"]}, index=["p3", "p4"]),
                  "impact_subs.parquet": pd.DataFrame(columns=["match_id", "team", "player_in", "player_out"])}
        with unittest.mock.patch.object(pd, "read_parquet", side_effect=lambda path, **k: tables[path.name]):
            t = nextin.table(f, nextin.known_of(process.places(f), shared.Records(f, "t20")))
        self.assertEqual({*t["match"]}, {"2"})                                          # nobody is known before the first, and the third was shortened
        opp = np.split(t["X"][:, shared.FACTS.index("opp")], t["start"][1:])
        self.assertEqual([x.tolist() for x in opp[:3]], [[0, 1] + [0] * 7, [1] + [0] * 7, [1] * 7])      # p1 is in, then p2, then p3 himself
        self.assertEqual(t["pick"].tolist(), [0] * 8)

    def test_what_the_simulator_is_told(self):
        """Each man's facts by name, from matches before the day, as they stand in the latest season for the side he last played for in the IPL."""
        def played(i, day, comp, team, order, runs=1):
            return [dict(match_id=i, date=pd.Timestamp(day), comp=comp, bat_team=team, batter=p, non_striker=order[k - 1], innings=1, inn=1, legal_before=6 * k, wkts_before=max(k - 1, 0), cls="r1" if j else "wicket",
                         runs_bat=runs * j, bat_pos=k + 1, player_out="" if j else p, wicket_kind="" if j else "bowled", reduced=False) for k, p in enumerate(order) for j in range(3, -1, -1)]
        xi, day = [*"abcdefghij"], pd.Timestamp("2025-03-20")
        at = lambda k: [*xi[:k], "x", *xi[k:]]
        f = pd.DataFrame(played("1", "2023-04-01", "IPL", "B", at(8)) + played("2", "2024-04-01", "IPL", "A", at(5)) + played("3", "2024-04-05", "IPL", "A", at(3)) + played("4", "2024-11-01", "BBL", "Z", at(1)))
        later = pd.DataFrame(played("5", "2025-03-20", "IPL", "B", at(0), 6))
        told, asked = [], []
        with unittest.mock.patch.object(nextin, "table", side_effect=lambda f, known: f["date"].max()), \
                unittest.mock.patch.object(shared, "weights", side_effect=lambda t, before: asked.append((t, before)) or {"nth1": -1.0}):
            for g, year in ((pd.concat([f, later]), None), (f, None), (f, 2025)):
                told.append(nextin.put({"batters": {"x": {"b": 1}, "stranger": {}}}, day, g, year))
        self.assertEqual(asked, [(pd.Timestamp("2024-11-01"), day)] * 3)
        self.assertEqual(told[0], told[1])
        places, records = process.places(f), shared.Records(f, "t20")
        for q, year in ((told[1], 2024), (told[2], 2025)):
            place, came, loose = process.usual_spot(places, "x", "A", day, year)
            self.assertEqual(q["batters"], {"x": {"b": 1, "next": [round(v, 3) for v in (*records.of("x", place, day), place, came, loose)]}, "stranger": {}})
        self.assertNotEqual(told[1]["batters"], told[2]["batters"])
        self.assertEqual((told[1]["next"]["of"], told[1]["next"]["weights"]), (120, {"nth1": -1.0}))
        self.assertTrue((np.diff([u[0] for u in told[1]["next"]["usual"]]) >= 0).all())

    def test_a_man_who_never_faced_a_ball_came_in_too(self):
        f = pd.DataFrame({"match_id": 1, "date": pd.Timestamp("2024-04-01"), "comp": "IPL", "bat_team": "A", "innings": 1, "inn": 1, "batter": ["a", "a", "c"], "non_striker": ["b", "d", "d"],
                          "legal_before": [0, 60, 61], "wkts_before": [0, 1, 2]})
        at = process.places(f)
        self.assertEqual({p: (float(v[2][0]), float(v[4][0])) for p, v in at.items()}, {"a": (1.0, 0.0), "b": (2.0, 0.0), "d": (3.0, 0.5), "c": (4.0, 61 / 120)})


@unittest.skipUnless((EXPORT / "sim_params.json").exists(), "no published IPL export")
class Simulated(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads((EXPORT / "sim_params.json").read_text())
        teams = json.loads((EXPORT / "teams.json").read_text())["teams"]
        cls.teams = [{k: t[k] for k in ("name", "order", "plan")} for t in teams[:2]]
        rng, cls.next = np.random.default_rng(2), {"weights": WEIGHTS, "of": 120, "usual": USUAL}
        for t in cls.teams:
            for k, p in enumerate(t["order"]):
                cls.raw["batters"][p]["next"] = [round(v, 3) for v in (*rng.normal(size=2), k + 1.3, min(0.1 * k, 1.0), rng.uniform(0.6, 2.5))]
        cls.plain = sim.Params({k: v for k, v in cls.raw.items() if k != "next"})

    def test_without_weights_the_order_is_kept_to(self):
        A, B = self.teams
        r = sim.sim_match(self.plain, A, B, None, n=300, seed=1, bat_first="A")
        for t in "AB":
            np.testing.assert_array_equal(np.sort(r[t]["batted"], 1)[:, ::-1], r[t]["batted"])
        P = sim.Params({**self.raw, "next": {**self.next, "weights": {f"nth{k}": -80.0 for k in range(1, 6)}}})
        r = sim.sim_match(P, A, B, None, n=300, seed=1, bat_first="A")
        for t in "AB":
            np.testing.assert_array_equal(np.sort(r[t]["batted"], 1)[:, ::-1], r[t]["batted"])
            self.assertTrue((r[t]["batted"].sum(1) == np.minimum(r[t]["wk"] + 2, 11)).all())
        r = sim.sim_match(sim.Params({**self.raw, "next": self.next}), {**A, "kept": True}, B, None, n=300, seed=1, bat_first="A")      # as in a match that has been played
        same = [bool((np.sort(r[t]["batted"], 1)[:, ::-1] == r[t]["batted"]).all()) for t in "AB"]
        self.assertEqual(same, [True, False])

    def forced(self, rule):
        """The parameters and sides for which FORCED[rule] settles every arrival. When the men of A come in is said of the side, not of the men."""
        raw = {**self.raw, "batters": dict(self.raw["batters"]), "next": {"weights": {**KEEP, **FORCED[rule]}, "of": 120, "usual": USUAL}}
        due, (A, B) = [[k + 1.0, 59.5 / 120 if k != 8 else 1.0, 1.5] for k in range(11)], self.teams
        for t in (A, B):
            for k, p in enumerate(t["order"]):
                raw["batters"][p] = {**raw["batters"][p], "hand": HANDS[k], "next": [0.0, 0.0, *(due[k] if t is B else (k + 1.0, 1.0, 1.5))]}
        return raw, {**A, "coming": due}, B

    def test_every_arrival_is_the_one_the_state_of_the_innings_asks_for(self):
        """Python: at every wicket, by what the innings itself says of who is out, who has been in and how many balls have gone."""
        pick = nextin.Order.pick
        for rule in FORCED:
            seen = []

            def spy(order, *facts):
                who, x = pick(order, *facts), sys._getframe(1).f_locals
                at = x["wi"][x["can"]]
                seen.append((who, x["batted"][at].copy(), x["out"][at].copy(), x["legal"][at].copy()))
                return who
            raw, A, B = self.forced(rule)
            with unittest.mock.patch.object(nextin.Order, "pick", spy):
                sim.sim_match(sim.Params(raw), A, B, None, n=150, seed=1, bat_first="A")
            who, batted, out, legal = (np.concatenate(x) for x in zip(*seen))
            still = batted & ~out
            self.assertTrue((still.sum(1) == 1).all())
            want = [sent(rule, {*np.flatnonzero(b)}, w, m, l >= 60) for b, w, m, l in zip(batted, out.sum(1), still.argmax(1), legal)]
            self.assertEqual([x for x in zip(who.tolist(), want, legal.tolist()) if x[0] != x[1]][:5], [], rule)
            self.assertTrue(len(who) > 1000 and (who != (~batted).argmax(1)).sum() > 50, rule)

    @unittest.skipUnless(HAS_NODE, "node not installed")
    def test_every_arrival_on_the_page_is_too(self):
        """A copy of the page's engine writes down what it asks and whom it sends in. The man still in must be one of the last two, and a wicket takes a ball unless it
        falls to a wide or a no-ball, which few do."""
        js, old = (ROOT / "docs" / "models" / "ipl" / "sim.js").read_text(), "  function nextMan(P, rng, D, been, legal, wk, mate) {\n"
        self.assertEqual(js.count(old), 1)
        js = js.replace(old, "  function nextMan(P, rng, D, been, legal, wk, mate) { var k = sentIn(P, rng, D, been, legal, wk, mate); globalThis.LOG.push([legal, wk, mate, k, Array.from(been)]); return k; }\n"
                        + old.replace("nextMan", "sentIn"))
        run = ("const fs=require('fs'),d=JSON.parse(fs.readFileSync(process.argv[2])),S=require(process.argv[1]),o={};for(const k in d){globalThis.LOG=[];"
               "S.simMatch(S.prepare(d[k][0]),d[k][1],d[k][2],{n:150,seed:1,batFirst:'A'});o[k]=LOG}console.log(JSON.stringify(o))")
        with tempfile.TemporaryDirectory() as tmp:
            engine, data = Path(tmp, "sim.js"), Path(tmp, "d.json")
            engine.write_text(js), data.write_text(json.dumps({r: self.forced(r) for r in FORCED}))
            logs = json.loads(subprocess.run(["node", "-e", run, str(engine), str(data)], capture_output=True, text=True, check=True).stdout)
        for rule, log in logs.items():
            pair, before, other, free = set(), 0, 0, 0
            log = [x for x in log if len(x[4]) == 11]                                 # super overs are for three men
            for legal, wk, mate, who, been in log:
                been = {k for k in range(11) if been[k]}
                pair, before = ({0, 1}, 0) if len(been) == 2 else (pair, before)
                self.assertTrue(wk == len(been) - 1 and mate in pair and before <= legal <= 120, (rule, legal, wk, mate, been, pair))
                self.assertEqual(who, sent(rule, been, wk, mate, legal >= 60), (rule, legal, wk, mate, been))
                free += legal == before
                pair, before, other = {mate, who}, legal, other + (who != min({*range(11)} - been))
            self.assertTrue(len(log) > 1000 and other > 50, rule)
            self.assertLess(free / len(log), 0.02, rule)

    def test_the_choice_is_the_one_the_weights_ask_for(self):
        """In one state for many simulations: how often each man is picked against the chances his score gives him."""
        P = sim.Params({**self.raw, "next": self.next})
        side = nextin.Order(P, self.teams[0]["order"])
        batted = np.zeros((40000, 11), bool)
        batted[:, [0, 1, 4]] = True
        j = side.pick(np.random.default_rng(3).random(40000), batted, np.full(40000, 66), np.full(40000, 2), np.full(40000, 4))
        left = [k for k in range(11) if k not in (0, 1, 4)]
        X = np.array([[n, side.facts[k, 0] - side.facts[2, 0], *side.facts[k], side.left[k] != side.left[4], 66 / 120, 2, 0, side.facts[2, 2]] for n, k in enumerate(left)], float)
        s = sum(WEIGHTS.get(k, 0.0) * v for k, v in shared.terms("t20", X).items())
        np.testing.assert_allclose(np.bincount(j, minlength=11)[left] / 40000, np.exp(s) / np.exp(s).sum(), atol=0.01)
        self.assertEqual(int(np.isin(j, [0, 1, 4]).sum()), 0)

    @unittest.skipUnless(HAS_NODE, "node not installed")
    def test_both_engines_send_in_the_same_men(self):
        A, B = self.teams
        A = {**A, "coming": [[k + 1.2, None if k == 4 else min(0.09 * k, 1.0), None if k == 4 else 0.7 + 0.15 * k] for k in range(11)]}
        n, raw = 6000, {**self.raw, "next": self.next}
        py = sim.summarize(sim.sim_match(sim.Params(raw), A, B, None, n=n, seed=5, bat_first="A"), A, B)
        js = "const S=require(process.argv[1]),d=JSON.parse(require('fs').readFileSync(process.argv[2]));console.log(JSON.stringify(S.simMatch(S.prepare(d.raw),d.A,d.B,{n:d.n,seed:7,batFirst:'A'})))"
        with tempfile.NamedTemporaryFile("w", suffix=".json") as t:
            json.dump(dict(raw=raw, A=A, B=B, n=n), t)
            t.flush()
            js = json.loads(subprocess.run(["node", "-e", js, str(ROOT / "docs" / "models" / "ipl" / "sim.js"), t.name], capture_output=True, text=True, check=True).stdout)
        kept = sim.summarize(sim.sim_match(self.plain, A, B, None, n=n, seed=5, bat_first="A"), A, B)
        gap = []
        for side, T in (("A", A), ("B", B)):
            for p in T["order"]:
                a, b, c = (x[side]["players"][p] for x in (py, js, kept))
                self.assertAlmostEqual(a["p_bat"], b["p_bat"], delta=0.035, msg=p)
                self.assertAlmostEqual(a["balls_mean"], b["balls_mean"], delta=0.8, msg=p)
                gap.append(abs(a["p_bat"] - c["p_bat"]))
        self.assertGreater(max(gap), 0.1)                                              # and not those a fixed order sends in

    @unittest.skipUnless(HAS_NODE, "node not installed")
    def test_the_page_keeps_an_order_that_is_to_be_kept(self):
        """And refuses usual places for fewer men than there are."""
        A, B = self.teams
        js = "const S=require(process.argv[1]),d=JSON.parse(require('fs').readFileSync(process.argv[2])),P=S.prepare(d.raw);let e='';try{S.simMatch(P,{...d.A,coming:[]},d.B,{n:9,seed:7,batFirst:'A'})}catch(x){e=x.message}"
        js += "const r=S.simMatch(P,{...d.A,kept:true},d.B,{n:900,seed:7,batFirst:'A'});console.log(JSON.stringify([e,...['A','B'].map(t=>d[t].order.map(p=>r[t].players[p].p_bat))]))"
        with tempfile.NamedTemporaryFile("w", suffix=".json") as t:
            json.dump(dict(raw={**self.raw, "next": self.next}, A=A, B=B), t)
            t.flush()
            error, a, b = json.loads(subprocess.run(["node", "-e", js, str(ROOT / "docs" / "models" / "ipl" / "sim.js"), t.name], capture_output=True, text=True, check=True).stdout)
        self.assertEqual([sorted(x, reverse=True) == x for x in (a, b)], [True, False])
        self.assertIn("coming", error)

    def test_a_term_nobody_knows_is_refused(self):
        P = sim.Params({**self.raw, "next": {**self.next, "weights": {"nth1": -1.0, "wind": 1.0}}})
        with self.assertRaisesRegex(ValueError, "wind"):
            nextin.Order(P, self.teams[0]["order"])


if __name__ == "__main__":
    unittest.main()
