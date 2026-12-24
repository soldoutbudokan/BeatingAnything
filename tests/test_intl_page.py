"""The Test and ODI pages' own arithmetic (docs/models/cricket/app.js), run in node: what copies Python gives the same numbers as the Python,
and the reader's edits are checked before they are simulated."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
HAS_NODE = shutil.which("node") is not None

# the two scripts of the page, with as much of a browser as they touch while loading
PAGE = """
const fs = require('fs'), vm = require('vm'), [root, fmt, body] = process.argv.slice(1);
const el = () => new Proxy(function () {}, { get: (t, k) => k === Symbol.toPrimitive ? () => '' : k in t ? t[k] : el(), set: () => true, apply: () => el(), construct: () => el() });
const none = { getItem: () => null, setItem() {} };
const w = { CRICKET_FMT: fmt, console, URL, Math, Date, JSON, Map, Set, setTimeout, clearTimeout, addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }), localStorage: none, navigator: {}, location: { href: 'http://x/', hash: '' }, document: { currentScript: null, baseURI: 'http://x/', documentElement: el(), head: el(), body: el(), createElement: el, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] } };
w.window = w; w.globalThis = w; vm.createContext(w);
for (const f of ['assets/sheet.js', 'models/cricket/app.js']) vm.runInContext(fs.readFileSync(`${root}/docs/${f}`, 'utf8'), w, { filename: f });
const input = JSON.parse(fs.readFileSync(0, 'utf8')), CK = w.CK, D = CK.D;
const side = (key, get) => ({ get: k => get[k] == null ? null : get[k] });
D.players = input.players || []; D.pById = new Map(D.players.map(p => [p.id, p])); D.SCH = input.schedule || {}; D.T = input.teams || {}; D.regionOf = {};
process.stdout.write(JSON.stringify(new Function('CK', 'D', 'input', 'w', body)(CK, D, input, w)));
"""


def page(fmt, body, **given):
    r = subprocess.run(["node", "-e", PAGE, str(ROOT), fmt, body], input=json.dumps(given), capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise AssertionError(r.stderr[-1500:])
    return json.loads(r.stdout)


@unittest.skipUnless(HAS_NODE, "node not installed")
class Copies(unittest.TestCase):
    def test_the_blend_is_the_schedule_builds(self):
        from models.intl import elo_blend
        rng = np.random.default_rng(5)
        sides = ["India", "England", "Nepal", "Oman", "Nowhere"]
        elo = {"weight": 0.5, "H": 80.0, "other": 750.0, "as_of": "2026-12-19", "ratings": {"India": 1700.0, "England": 1540.0, "Nepal": 900.0, "Oman": 830.0}}
        cases = [dict(a=a, b=b, home=h, pA=float(x), pB=float((1 - x) * y)) for a in sides for b in sides if a != b
                 for h, x, y in zip((None, "A", "B"), rng.uniform(.02, .98, 3), rng.uniform(.7, 1, 3))]
        got = page("odi", "return input.cases.map(c => CK.blend(c.pA, c.pB, { a: { name: c.a }, b: { name: c.b }, home: c.home }));",
                   cases=cases, schedule={"elo": elo})
        for c, g in zip(cases, got):
            want = elo_blend.apply({"p_A": c["pA"], "p_B": c["pB"]}, c["a"], c["b"], c["home"], elo, elo["weight"])
            self.assertAlmostEqual(g["A"], want["p_A"], 9)
            self.assertAlmostEqual(g["B"], want["p_B"], 9)
            self.assertAlmostEqual(g["elo"], want["elo_blend"]["elo_p_A"], 4)

    def test_no_blend_where_the_schedule_has_none(self):
        ask = "return input.s.map(([a, b]) => CK.blend(.6, .4, { a: { name: a }, b: { name: b }, home: null }) !== null);"
        elo = {"weight": 0.5, "H": 80, "other": 750, "ratings": {"India": 1700, "England": 1540}, "not_between": ["India", "England"]}
        pairs = [["India", "England"], ["India", "Nepal"], ["Oman", "Nepal"]]
        self.assertEqual(page("odi", ask, s=pairs, schedule={"elo": elo}), [False, True, True])
        self.assertEqual(page("odi", ask, s=pairs, schedule={}), [False, False, False])

    def test_a_bowler_takes_over_as_in_the_schedule_build(self):
        from models.intl import schedule
        men = {"out": ("pace", None, 0), "quick": ("pace", [.5, .3, .2], 900), "spin": ("spin", [.1, .7, .2], 4000), "raw": ("spin", None, 0), "none": (None, None, 0)}
        players = [{"id": k, "name": k, "bowl_group": g, "bowl": {"role": "pace_front", "phase_mix": m, "career": {"balls": n}}} for k, (g, m, n) in men.items()]
        for key, had in (("test", {"nb": 24.0, "mid": 18.0, "old": 20.0}), ("odi", {"pp": 3.0, "mid": 3.0, "death": 1.5})):
            got = page(key, "D.captain = true; return Object.fromEntries(input.ids.map(id => [id, CK.takeOver(input.had, 'out', id)]));", players=players, ids=list(men)[1:], had=had)
            for new in got:
                picks = [({"out": "out", "kind": "pace", "slot": 9}, {"id": new, "group": men[new][0], "pos": "", "name": new})]
                with mock.patch.object(schedule, "plan_of", lambda fmt, q: q):
                    q = schedule.swap_plan(SimpleNamespace(key=key), [dict(id="out", **had)], picks, {}, {p["id"]: p for p in players})[new]
                want = [100 * x if key == "test" else x for x in q]
                np.testing.assert_allclose([got[new][k] for k in had], want, atol=0.0501, err_msg=f"{key} {new}")

    def test_an_odi_price_holds_half_the_tie(self):
        f = {"proj": {"p_A": .6, "p_B": .38, "p_tie": .02}}
        self.assertEqual([round(x, 9) for x in page("odi", "return ['A', 'B'].map(k => CK.fxWin(input.f, k));", f=f)], [.61, .39])
        self.assertEqual(page("test", "return ['A', 'B'].map(k => CK.fxWin(input.f, k));", f=f), [.6, .38])


@unittest.skipUnless(HAS_NODE, "node not installed")
class Reader(unittest.TestCase):
    def test_a_match_moves_on_by_the_readers_clock(self):
        f = [{"status": "pre", "start_utc": "2026-12-26T00:00:00Z", "end_utc": "2026-12-31T00:00:00Z"}, {"status": "in", "start_utc": "2026-12-26T00:00:00Z", "end_utc": "2026-12-31T00:00:00Z"}]
        ask = "return input.at.map(t => { w.Date.now = () => Date.parse(t); return input.f.map(CK.phase).join(' '); });"
        self.assertEqual(page("test", ask, f=f, at=["2026-12-25T00:00:00Z", "2026-12-28T00:00:00Z", "2027-01-02T00:00:00Z"]), ["pre in", "in in", "over over"])

    def test_no_man_bowls_more_than_every_other_over(self):
        order = [f"p{i}" for i in range(11)]
        plan = [{"id": "p10", "nb": 70, "mid": 20, "old": 20}] + [{"id": f"p{i}", "nb": 10, "mid": 20, "old": 20} for i in range(6, 10)]
        ask = "return input.plans.map(p => CK.checkPlan(p, input.order, input.usual).errs);"
        bad, good = page("test", ask, plans=[plan, [dict(plan[0], nb=30)] + plan[1:]], order=order)
        self.assertEqual((len(bad), len(good)), (1, 0))
        self.assertIn("64% of the new ball", bad[0])
        whole = [{"id": f"p{i}", "pp": 5 * (i > 8), "mid": 10 - 5 * (i > 8), "death": 0} for i in range(6, 11)]   # nobody at the death, and forty in the middle
        self.assertTrue(page("odi", ask, plans=[whole], order=order)[0])
        stranger = page("test", ask, plans=[plan[1:] + [{"id": "x", "nb": 30, "mid": 20, "old": 20}]], order=order)[0]
        self.assertIn("x is not in the XI", stranger)

    def test_lines_are_given_that_a_man_bats(self):
        # ten matches: he bats in four, for 0, 10, 10 and 60; the engine puts him down for nothing in the other six
        runs = [7] + [0] * 9 + [2] + [0] * 49 + [1]
        man = {"n": 10, "bat1": 4, "batm": 5, "b1": 100, "duck1": 1, "top1": 2, "c100": 0, "c50": 1, "r1": runs, "rm": runs, "f": [8, 2], "s": [10]}
        got = page("test", "return CK.batRows({ players: { a: input.man } }, ['a', 'b']).map(r => { const { _p, _d, ...x } = r; return x; });", man=man)
        self.assertEqual(len(got), 1)
        r = got[0]
        self.assertAlmostEqual(r["runs"], 20)
        self.assertAlmostEqual(r["p50"], .25)
        self.assertAlmostEqual(r["pbat"], .4)
        self.assertAlmostEqual(r["balls"], 25)
        self.assertAlmostEqual(r["duck"], .25)
        self.assertAlmostEqual(r["top"], .2)       # the top-batter price stands whether he bats or not
        self.assertAlmostEqual(r["fours"], .4)     # 2 fours over the 5 matches in which he bats at all
        self.assertAlmostEqual(r["rm"], 80 / 5)

    def test_a_broken_link_falls_back_and_says_so(self):
        eleven = [f"p{i}" for i in range(11)]
        lineup = {"order": eleven, "plan": [{"id": "p10", "nb": 50, "mid": 50, "old": 50}, {"id": "p9", "nb": 50, "mid": 50, "old": 50}], "from_match": 1, "date": "2026-12-01", "country": "India"}
        ask = """const T = ['India', 'England'].map(name => ({ name, short: name.slice(0, 3).toUpperCase(), last_match: '2026-12-01', default: input.lineup })); D.teams = T; D.fxById = new Map(); D.venues = []; D.vById = new Map();
        D.tByName = new Map(T.map(t => [t.name, t])); D.tByShort = new Map(T.map(t => [t.short, t])); const SP = { env: { India: 1 }, venues: {} };
        return input.links.map(l => { const s = CK.matchState({ get: k => l[k] == null ? null : l[k] }, SP); return [s.n, s.fxGone, s.A.badOrder, s.A.order.join(), s.A.plan.length]; });"""
        ten, twice, other = ",".join(eleven[:10]), ",".join(eleven[:10] + ["p0"]), ",".join(reversed(eleven))
        links = [{}, {"n": "abc", "ao": ten}, {"n": "5", "ao": twice}, {"n": "1e9", "fx": "9"}, {"n": "2000", "ao": other, "ap": "p1:50_50_50,p1:10_10_10,p2:50_50_50"}]
        got, base = page("test", ask, links=links, lineup=lineup), ",".join(eleven)
        self.assertEqual(got[0], [4000, False, False, base, 2])
        self.assertEqual(got[1], [4000, False, True, base, 2])
        self.assertEqual(got[2], [4000, False, True, base, 2])
        self.assertEqual(got[3], [4000, True, False, base, 2])
        self.assertEqual(got[4], [2000, False, False, other, 2])

    def test_prices_in_a_file_are_plain_numbers(self):
        self.assertEqual(page("test", "return [.6, .25, 0, 1, null].map(CK.csvPrice);"), ["-150", "+300", "", "", ""])


if __name__ == "__main__":
    unittest.main()
