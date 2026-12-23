"""The words and sizes behind the method page and the diagnostics, and the pitch dials that come from the fit's own swings."""
import re
import unittest

import numpy as np

from models.intl.config import CLASSES, ROOT

try:
    from models.intl import ratings, terms
except ImportError:         # GitHub's runner has no numba
    ratings = terms = None


@unittest.skipIf(terms is None, "needs numba")
class Terms(unittest.TestCase):
    def test_every_block_of_the_design_has_its_words(self):
        source = (ROOT / "models" / "intl" / "fit.py").read_text()
        blocks = set(re.findall(r'D\.add\(\s*"(\w+)"', source))
        self.assertGreater(len(blocks), 60)
        tried = {"dn", "ha_y", "chase_w", "rbf", "step_"}        # options no published model has
        known = set(terms.TERMS) | set(terms.SWING_NAMES) | {"level"} | tried
        self.assertEqual(blocks - known, set())

    def test_names_are_the_outcomes_a_covariance_has(self):
        from models.intl.priors import NAMES
        self.assertEqual(terms.NAMES, list(NAMES))

    def test_a_part_with_nothing_is_named_and_not_shown(self):
        big, none = (np.eye(10) * 0.04).tolist(), (np.eye(10) * 1e-7).tolist()
        words = dict(over="over", late="second innings", signed="", early="powerplay", late_phase="death", early_bf=10)
        rows, nothing = terms.term_rows({"io": 0, "cell": 0, "gs": 0}, {"ridge_io": big, "ridge_cell": none, "ridge_gs": none, "walk_gs": big}, words)
        self.assertEqual([r[0] for r in rows], ["innings x over", "calendar year"])
        self.assertEqual(rows[0][2:], ("0.20", "0.20", "0.20"))
        self.assertEqual(rows[1][2], "0.00, a year 0.20")       # nothing to start from, but it walks
        self.assertEqual(nothing, ["innings x over x wickets down"])

    def test_swings_say_how_long_they_last(self):
        c = (np.eye(10) * 0.01).tolist()
        rows = terms.swing_rows({"ridge_re_match": c, "ridge_re_short": c}, {"short_overs": 5})
        self.assertEqual(rows, [("the match", "both sides: pitch, ball, weather", "0.10", "0.10", "0.10"), ("a short stage", "every 5 overs", "0.10", "0.10", "0.10")])


@unittest.skipIf(ratings is None, "needs numba")
class EasyDay(unittest.TestCase):
    EXTRAS = dict(wide_mean=1.1, nb_bat_mean=0.6, ro_runs_mean=0.3, runout_striker=0.5, bye_mean=1.2)

    def setUp(self):
        self.at = {c: i for i, c in enumerate(CLASSES)}
        often = dict(wide=0.02, noball=0.005, byes=0.01, wicket=0.02, runout=0.002, r0=0.6, r1=0.24, r2=0.05, r3=0.003, r4=0.04, r6=0.01)
        self.rates = np.array([often[c] for c in CLASSES])

    def runs_a_wicket(self, swing):
        p = self.rates * np.exp(swing)
        return ratings.total_row(p, self.EXTRAS) / (p[self.at["wicket"]] + p[self.at["runout"]])

    def test_a_swing_of_one_axis_is_that_axis_the_easy_way_round(self):
        v = np.zeros(len(CLASSES))
        v[self.at["wicket"]], v[self.at["r4"]] = -0.1, 0.2
        for sign in (1, -1):        # an axis has no sign of its own
            np.testing.assert_allclose(ratings.easy_day([sign * v], self.rates, self.EXTRAS), v, atol=1e-12)

    def test_it_is_one_standard_deviation_of_runs_a_wicket(self):
        r = np.random.default_rng(1)
        V = r.normal(0, 0.02, (4, len(CLASSES)))
        V[:, self.at["r0"]] = 0.0
        day, none = ratings.easy_day(V, self.rates, self.EXTRAS), np.zeros(len(CLASSES))
        sd = np.std([np.log(self.runs_a_wicket(s)) for s in r.standard_normal((4000, 4)) @ V])
        self.assertAlmostEqual(np.log(self.runs_a_wicket(day) / self.runs_a_wicket(none)) / sd, 1.0, delta=0.06)
        self.assertGreater(self.runs_a_wicket(day), self.runs_a_wicket(-day))


if __name__ == "__main__":
    unittest.main()
