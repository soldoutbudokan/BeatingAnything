"""The weekly refit: when it is due, and what keeps a new build from being published."""
# %% imports
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl import refit


# %% a small published build
def build(seed=0):
    rng = np.random.default_rng(seed)
    men = [{"id": f"p{i}", "bat": {"all": {"avg": float(a), "sr": float(s)}}, "bowl": {"all": {"avg": float(b), "econ": float(e)}} if i % 2 else None}
           for i, (a, s, b, e) in enumerate(zip(rng.uniform(10, 50, 120), rng.uniform(60, 110, 120), rng.uniform(22, 45, 120), rng.uniform(4, 7, 120)))]
    sides = [{"name": n, "rating": {"win_pct_fm": p, "bat_first_total": 260.0 + 50 * p, "bowl_first_total": 290.0 - 40 * p}} for n, p in (("X", .6), ("Y", .5), ("Z", .4))]
    eleven = lambda s: {"order": [f"{s}{i}" for i in range(11)]}
    return {"meta": {"data_cutoff": "2026-12-09", "counts": {"matches": 907}}, "players": {"players": men}, "teams": {"teams": sides},
            "venues": {"venues": [{"venue": f"v{i}"} for i in range(40)]},
            "schedule": {"fixtures": [{"id": "1", "A": "X", "B": "Y", "date": "2027-01-03", "lineups": {"A": eleven("x"), "B": eleven("y")}, "proj": {"p_A": 0.55}},
                                      {"id": "2", "A": "X", "B": "Q", "date": "2027-01-05"}]}}


class Due(unittest.TestCase):
    def test_new_matches_make_it_due(self):
        old = build()
        m = lambda n, last: pd.DataFrame({"date": pd.to_datetime(["2020-01-01"] * (n - 1) + [last])})
        self.assertFalse(refit.due(old, m(907, "2026-12-09")))
        self.assertTrue(refit.due(old, m(908, "2026-12-09")))          # an old match that has come in late
        self.assertTrue(refit.due(old, m(907, "2026-12-16")))
        self.assertFalse(refit.due(old, m(900, "2026-12-02")))


class Faults(unittest.TestCase):
    def setUp(self):
        self.old, self.new = build(), build()

    def only(self, *words):
        got = refit.faults(self.old, self.new)
        self.assertEqual(len(got), 1, got)
        for w in words:
            self.assertIn(w, got[0])

    def test_a_small_step_is_fine(self):
        rng = np.random.default_rng(1)
        for p in self.new["players"]["players"]:
            p["bat"]["all"]["avg"] *= float(np.exp(0.02 * rng.standard_normal()))
        self.new["players"]["players"].append(dict(self.new["players"]["players"][1], id="new"))
        self.new["teams"]["teams"].pop()                               # one side's last match got too old
        self.new["schedule"]["fixtures"][0]["proj"]["p_A"] = 0.62
        self.assertEqual(refit.faults(self.old, self.new), [])

    def test_older_data(self):
        self.new["meta"]["data_cutoff"] = "2026-11-01"
        self.only("before the old build")

    def test_men_are_gone(self):
        self.new["players"]["players"] = self.new["players"]["players"][:100]
        self.only("20 of 120 men are gone")

    def test_every_rating_moves(self):
        for p in self.new["players"]["players"]:
            p["bat"]["all"]["sr"] *= 1.08
        self.only("bat sr", "+7.7%")

    def test_ratings_are_shuffled(self):
        v = [p["bowl"]["all"]["econ"] for p in self.new["players"]["players"] if p["bowl"]]
        for p, x in zip((p for p in self.new["players"]["players"] if p["bowl"]), v[1:] + v[:1]):
            p["bowl"]["all"]["econ"] = x
        self.only("bowl econ", "correlation")

    def test_a_side_jumps(self):
        self.new["teams"]["teams"][0]["rating"]["win_pct_fm"] = 0.8
        self.only("X: chance against the full members 0.60 to 0.80")
        self.new = build()
        self.new["teams"]["teams"][1]["rating"]["bowl_first_total"] *= 1.3
        self.only("Y: bowl_first_total")

    def test_a_price_jumps_only_with_the_same_elevens(self):
        f = self.new["schedule"]["fixtures"][0]
        f["proj"]["p_A"] = 0.75
        self.only("X v Y on 2027-01-03: 0.55 to 0.75")
        f["lineups"]["A"]["order"] = f["lineups"]["A"]["order"][1:] + ["someone else"]
        self.assertEqual(refit.faults(self.old, self.new), [])

    def test_no_prices_at_all(self):
        del self.new["schedule"]["fixtures"][0]["proj"]
        self.only("no fixture has a price")

    def test_a_missing_number_is_a_fault_not_a_pass(self):
        for p in self.new["players"]["players"]:
            p["bat"]["all"]["avg"] = None
        self.only("only 0 men have bat avg")


class PutBack(unittest.TestCase):
    def test_the_old_files_come_back(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "a.json").write_text("old")
            (d / "sub").mkdir()
            files = {p: p.read_bytes() for p in d.iterdir() if p.is_file()}
            (d / "a.json").write_text("new"), (d / "b.json").write_text("new")
            refit.put_back(files, d)
            self.assertEqual(sorted(p.name for p in d.iterdir()), ["a.json", "sub"])
            self.assertEqual((d / "a.json").read_text(), "old")
            self.assertLess((d / "a.json").stat().st_mtime, 1)           # and the next build makes them again


class Leave(unittest.TestCase):
    def run_(self, body):
        code = f"import atexit\nfrom models.intl.refit import leave\natexit.register(lambda: print('shut down'))\ndef run(x):\n    print('worked', x)\n    {body}\nleave(run, 7)"
        return subprocess.run([sys.executable, "-W", "ignore", "-c", code], cwd=Path(refit.__file__).parents[2], capture_output=True, text=True)

    def test_the_process_ends_with_the_run(self):       # and not in Python's shutdown, where a library's thread aborted the first scheduled run
        for body, code, err in (("pass", 0, ""), ("raise SystemExit", 0, ""), ("raise SystemExit(3)", 3, ""),
                                ("raise SystemExit('not published: x')", 1, "not published: x"), ("raise ValueError('bad')", 1, "ValueError: bad")):
            r = self.run_(body)
            self.assertEqual((r.returncode, r.stdout), (code, "worked 7\n"), body)
            self.assertIn(err, r.stderr)


if __name__ == "__main__":
    unittest.main()
