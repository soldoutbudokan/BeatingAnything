"""The one comparison of the new T20 design with the published one: what it refuses, what can stop the new design, and that it runs once."""
# %% imports
import json
import pickle
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from models.intl.config import file_stamp
from models.ipl import confirm
from models.ipl import walkforward as wf

try:
    import pyarrow  # noqa: F401
except ImportError:                                       # not in the locked test requirements
    pyarrow = None

Q = {f"q{q:02d}_t1": 160.0 + 20 * k for q, k in zip((5, 25, 50, 75, 95), (-2, -1, 0, 1, 2))}


class Folder(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        for m, k, v in ((confirm, "PROC", self.dir), (wf, "PROC", self.dir), (wf, "stamp", lambda: "now" + wf.DESIGN), (wf, "cutoff", lambda m, y: pd.Timestamp(f"{y}-03-20")), (wf, "ipl_matches", lambda: None)):
            p = mock.patch.object(m, k, v)
            p.start()
            self.addCleanup(p.stop)

    def forecasts(self, year, end, chance=.6, points=0.0, ids=("1", "2"), **more):
        d = pd.DataFrame([dict(match_id=i, date=pd.Timestamp(f"{year}-04-0{k + 1}"), year=year, team1="A", team2="B", venue="V", state=s, team1_won=float(k == 0), team1_bat_first=1.0,
                               t1_actual=160.0, t1_mean=160.0, sims=100, p_team1=chance if k == 0 else 1 - chance, made_from="x", **{a: b + points for a, b in Q.items()})
                          for k, i in enumerate(ids) for s in wf.STATES]).assign(**more)
        d.to_parquet(self.dir / f"process_{year}{end}.parquet")

    def fold(self, year, design, stamp=None, ref=None):
        """A fold's files, the forecasts made from the parameters that are there."""
        with wf.design(design):
            wf.model_path(year).write_bytes(pickle.dumps({"stamp": stamp or wf.stamp(), "ref_date": ref or f"{year}-03-19"}))
            wf.params_path(year).write_text(json.dumps({"design": design}))
            made = file_stamp(wf.params_path(year))
            wf.info_path(year).write_text(json.dumps({"stamp": stamp or wf.stamp(), "params": made}))
        self.forecasts(year, {"": "_plan"}.get(design, design), made_from=made)


# %% what a result may be made from
@unittest.skipIf(pyarrow is None, "pyarrow not installed")
class MadeFrom(Folder):
    def test_what_belongs_together_passes_and_nothing_else(self):
        def both():
            for d in ("", "_t20"):
                self.fold(2019, d)
        both()
        confirm.fresh((2019,))
        for spoil, why in ((lambda: self.fold(2019, "_t20", stamp="then"), "other settings"), (lambda: self.fold(2019, "", ref="2019-03-20"), "has seen"),
                           (lambda: (self.dir / "sim_params_roll_t20_2019.json").write_text("{}"), "not this fit's"), (lambda: self.forecasts(2019, "_plan"), "other parameters")):
            both()
            spoil()
            with self.assertRaisesRegex(RuntimeError, why):
                confirm.fresh((2019,))
        confirm.fresh((2019,), forecasts=False)                      # the last of them: the deliveries need no forecasts


# %% the measures
@unittest.skipIf(pyarrow is None, "pyarrow not installed")
class Measures(Folder):
    def test_each_measure_can_stop_the_new_design(self):
        self.forecasts(2019, "_plan")
        with mock.patch.object(confirm, "fresh"):
            for new, stops in ((dict(chance=.6), []), (dict(chance=.5), ["pre_news", "post_toss"]), (dict(points=30.0), ["first_innings"]), (dict(chance=.7), [])):
                self.forecasts(2019, "_t20", **new)
                r = confirm.matches(self.dir, (2019,))
                self.assertEqual(r["stopped_by"], stops)
                self.assertEqual({r[k]["matches"] for k in ("pre_news", "post_toss", "first_innings")}, {2})
        self.assertAlmostEqual(r["pre_news"]["new_minus_old"]["diff"], np.log(.6 / .7))
        self.assertAlmostEqual(r["first_innings"]["new"], 2 * (.05 * 40 + .25 * 20) * 2 / 5)

    def test_both_designs_price_the_same_matches_equally_often(self):
        self.forecasts(2019, "_plan")
        for more, why in ((dict(ids=("1", "3")), "same matches"), (dict(ids=("1",)), "same matches"), (dict(sims=50), "equally often")):
            self.forecasts(2019, "_t20", **more)
            with self.assertRaisesRegex(RuntimeError, why):
                confirm.rows((2019,))

    def test_a_tie_has_no_winner_but_a_first_innings(self):
        for end in ("_plan", "_t20"):
            self.forecasts(2019, end, team1_won=[1.0, 1.0, .5, .5])
        with mock.patch.object(confirm, "fresh"):
            r = confirm.matches(self.dir, (2019,))
        self.assertEqual((r["pre_news"]["matches"], r["post_toss"]["matches"], r["first_innings"]["matches"]), (1, 1, 2))

    def test_the_loss_a_delivery_is_taken_over_all_of_them(self):
        d = pd.DataFrame({"match_id": ["1", "2"], "balls": [100, 300], "published": [150.0, 450.0], "sized": [140.0, 450.0]})
        with mock.patch.object(confirm, "fresh"), mock.patch.object(wf, "balls", return_value=d):
            r = confirm.balls(self.dir, (2019, 2020))
        self.assertAlmostEqual(r["new_minus_old"]["diff"], -20 / 800)
        self.assertEqual((r["balls"], r["new_minus_old"]["matches"], sorted(r["seasons"])), (800, 4, ["2019", "2020"]))


# %% once
class Once(unittest.TestCase):
    def test_a_second_run_needs_a_reason_and_a_rehearsal_a_place_of_its_own(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(confirm, "balls", side_effect=[{"x": 1}, {"x": 2}]) as run, mock.patch("builtins.print"):
            confirm.main(["balls", "--out", t])
            self.assertEqual(run.call_args.args, (Path(t) / "ipl", confirm.SEASONS))
            with self.assertRaisesRegex(SystemExit, "made once"):
                confirm.main(["balls", "--out", t])
            confirm.main(["balls", "--out", t, "--again", "a crash"])
            self.assertEqual(json.loads((Path(t) / "ipl" / "sized.json").read_text())["balls"]["x"], 2)
            with self.assertRaisesRegex(SystemExit, "rehearsal"):
                confirm.main(["balls", "--seasons", "2019"])


if __name__ == "__main__":
    unittest.main()
