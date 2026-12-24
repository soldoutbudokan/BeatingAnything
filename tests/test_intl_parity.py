"""The check that the simulator prices a delivery as the fit does (models/intl/parity.py): match states rebuilt from its log of deliveries."""
import json
import unittest
from types import SimpleNamespace

import numpy as np
import pandas as pd

from models.intl.config import CLASSES, FORMATS

try:
    from models.intl import parity
except ImportError:                                                           # no numba or pyarrow on this machine
    parity = None

RUNS = {"r1": 1, "r2": 2, "r4": 4, "r6": 6}


def delivery(inn, over, stk, nst, bowl, legal, came, total=None, gone=0):
    """A line of the simulator's log: who is where, what came, the chances it used and whether anybody was out."""
    bat = RUNS.get(came, 0)
    return [inn, over, stk, nst, bowl, legal, CLASSES.index(came), bat, bat if total is None else total, *[1 / len(CLASSES)] * len(CLASSES), gone]


def side(name):
    p = name[:2]
    return {"name": name, "order": [f"{p}{k}" for k in range(11)], "plan": [{"id": f"{p}{k}"} for k in range(6, 11)]}


def params():
    men = [f"{t}{k}" for t in ("In", "Au") for k in range(11)]
    return {"batters": {p: {"hand": "R", "tl": 0, "ro": min(int(p[2:]) // 2, 6)} for p in men},
            "bowlers": {p: {"sub": "RF", "spin": 0} for p in men}}


@unittest.skipIf(parity is None, "model dependencies not installed")
class States(unittest.TestCase):
    def frame(self, key, log, sides, **opts):
        job = {"id": "m", "A": side("India"), "B": side("Australia"), "opts": {"country": "India", "venue": "Eden", "night": False, **opts}}
        M = SimpleNamespace(idx={"years": [2024, 2025]}, env=lambda c: {"season": "India 2025"})
        return parity.frame(key, [job], [{"diag": {"balls": log, "inn": sides}}], params(), M, 420)[0]

    def test_a_wicket_off_a_wide_counts_and_a_wicket_ball_is_one(self):
        log = [delivery(1, 0, 0, 1, 0, 0, "wide", 1, gone=1), delivery(1, 0, 2, 1, 0, 0, "r1"), delivery(1, 0, 1, 2, 0, 1, "wicket", gone=1),
               delivery(1, 0, 3, 2, 0, 2, "r4")]
        b = self.frame("odi", log, [[1, 1]])
        self.assertEqual(b["wkts_before"].tolist(), [0, 1, 1, 2])
        self.assertEqual(b["score_before"].tolist(), [0, 1, 2, 2])
        self.assertEqual(b["batter"].tolist(), ["In0", "In2", "In1", "In3"])
        self.assertEqual(b["bf_before"].tolist(), [0, 0, 0, 0])
        self.assertEqual(b["since_w"].tolist(), [-1, 0, 1, 0])                # the wide that took a wicket starts the count too
        self.assertEqual(b["over_had"].tolist(), [0, 0, 1, 2])
        self.assertEqual(b["bowler"].unique().tolist(), ["Au6"])

    def test_the_target_and_the_lead_follow_the_innings_before(self):
        log = [delivery(1, 0, 0, 1, 0, 0, "r6"), delivery(1, 0, 0, 1, 0, 1, "r4"), delivery(2, 0, 0, 1, 0, 0, "r1"), delivery(2, 0, 1, 0, 0, 1, "r0")]
        b = self.frame("odi", log, [[1, 1], [2, 0]])
        self.assertEqual(b["bat_team"].tolist(), ["India"] * 2 + ["Australia"] * 2)
        self.assertEqual(b["target"].tolist()[2:], [11.0, 11.0])
        self.assertTrue(b["target"][:2].isna().all())
        self.assertEqual(b["lead_before"].tolist(), [0, 6, -10, -9])
        self.assertEqual((b["bat_home"].tolist(), b["bowl_home"].tolist()), ([True, True, False, False], [False, False, True, True]))

    def test_a_second_simulated_match_starts_from_nothing(self):
        log = [delivery(1, 0, 0, 1, 0, 0, "r6"), delivery(2, 0, 0, 1, 0, 0, "r1"), delivery(1, 0, 0, 1, 0, 0, "r4"), delivery(1, 0, 0, 1, 0, 1, "r0")]
        b = self.frame("odi", log, [[1, 1], [2, 0], [1, 1]])
        self.assertEqual(b["match_id"].tolist(), ["m#0", "m#0", "m#1", "m#1"])
        self.assertEqual(b["score_before"].tolist(), [0, 0, 0, 4])

    def test_the_ball_after_a_no_ball_is_a_free_hit(self):
        log = [delivery(1, 0, 0, 1, 0, 0, "noball", 1), delivery(1, 0, 0, 1, 0, 0, "wide", 1), delivery(1, 0, 0, 1, 0, 0, "r0"), delivery(1, 0, 0, 1, 0, 1, "r0")]
        self.assertEqual(self.frame("odi", log, [[1, 1]])["free_hit"].astype(bool).tolist(), [False, True, True, False])

    def test_bare_men_carry_nothing_of_their_own(self):
        z, own = [0.0] * len(CLASSES), [0.3] * len(CLASSES)
        sp = {"swings": {"match": own}, "shock": {"L_match": [[.1, 0], [0, .1]], "dir_r": [1.0]},
              "batters": {"a": {**{k: own for k in ("b", "pp", "de", "sp", "ea", "aw")}, "hand": "L", "tl": 1, "ro": 5}},
              "bowlers": {"b": {**{k: own for k in ("b", "pp", "de", "lh", "aw")}, "sub": "RF", "spin": 0}}}
        s = parity.bare(sp)
        self.assertEqual((s["swings"], s["shock"]), (None, {"L_match": [[0.0, 0.0], [0.0, 0.0]], "dir_r": [1.0]}))
        self.assertEqual(s["batters"]["a"], {**{k: z for k in ("b", "pp", "de", "sp", "ea", "aw")}, "hand": "L", "tl": 1, "ro": 5})
        self.assertEqual(s["bowlers"]["b"]["b"], z)
        self.assertEqual(sp["batters"]["a"]["b"], own)                        # the parameters passed in stay as they were


@unittest.skipIf(parity is None, "model dependencies not installed")
class ThisBuild(unittest.TestCase):
    def test_simulator_and_fit_agree_on_the_build_of_this_machine(self):
        """Skipped without a build, or with one whose export is not of the fit beside it."""
        import subprocess
        for key in ("odi", "test"):
            fmt = FORMATS[key]
            made = fmt.proc / "parity.json"
            if not made.exists() or not (fmt.proc / "model.pkl").exists() or made.stat().st_mtime < (fmt.proc / "model.pkl").stat().st_mtime:
                self.skipTest(f"no finished build of the {key} model here")
            self.assertLess(json.loads(made.read_text())["widest"], parity.CLOSE)
            if subprocess.run(["node", "--version"], capture_output=True).returncode:
                self.skipTest("no node")
            self.assertLess(parity.check(key, matches=2, n=1)["gap"].max(), parity.CLOSE)


if __name__ == "__main__":
    unittest.main()
