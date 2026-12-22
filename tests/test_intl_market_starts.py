"""Scheduled starts from ESPN's score panel: which events count, one row per match, and the lookup (synthetic panels)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

try:
    from models.intl.market import collect as c
    from models.intl.market import starts as st
except ImportError:
    st = None


def panel(*events):
    """A score panel: events are (id, internationalClassId, start)."""
    ev = lambda i, cl, t: {"id": i, "date": t, "name": f"match {i}", "competitions": [{"class": {"internationalClassId": cl}}]}
    return {"scores": [{"leagues": [{"id": "1", "name": "A tour"}], "events": [ev(*e) for e in events] + [{}]}]}


@unittest.skipIf(st is None, "model dependencies not installed")
class Starts(unittest.TestCase):
    def test_only_mens_tests_and_odis_count(self):
        got = list(st.events(panel(("11", "1", "2026-04-17T04:00Z"), ("12", "2", "2026-04-17T05:00Z"),
                                   ("13", "3", "2026-04-17T12:00Z"), ("14", "9", "2026-04-17T05:00Z"), ("15", "2", None))))
        self.assertEqual([(g[0], g[1], g[2]) for g in got], [("11", "test", "2026-04-17T04:00Z"), ("12", "odi", "2026-04-17T05:00Z")])

    def test_a_series_scoreboard_reads_the_same_way(self):
        board = panel(("21", "2", "2026-04-17T05:00Z"))["scores"][0]            # events and leagues at the top level
        self.assertEqual(list(st.events(board)), [("21", "odi", "2026-04-17T05:00Z", "match 21", "A tour", "1", False)])

    def test_a_match_marked_day_night_is_kept_as_one(self):
        p = panel(("31", "1", "2026-12-17T04:00Z"), ("32", "1", "2026-12-26T00:00Z"))
        p["scores"][0]["events"][0]["description"] = "1st Test (D/N), A tour at Adelaide, Dec 17-21 2026"
        p["scores"][0]["events"][1]["description"] = "2nd Test, A tour at Melbourne, Dec 26-30 2026"
        self.assertEqual([(g[0], g[-1]) for g in st.events(p)], [("31", True), ("32", False)])

    def test_one_row_per_match_and_the_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw, out = Path(tmp) / "raw", Path(tmp) / "starts.csv"
            # a Test is on the panel of each of its days; the ODI only on its own
            c.save("espn", "scorepanel_20260417", "u", panel(("11", "1", "2026-04-17T04:00Z"), ("12", "2", "2026-04-17T05:00Z")), root=raw)
            c.save("espn", "scorepanel_20260418", "u", panel(("11", "1", "2026-04-17T04:00Z")), root=raw)
            with mock.patch.object(st, "RAW", raw), mock.patch.object(st, "OUT", out):
                d = st.write()
                self.assertEqual(list(d["match_id"]), ["11", "12"])
                self.assertEqual(list(d["panel_date"]), ["20260417", "20260417"])
                s = st.load()
            self.assertEqual(s["12"], pd.Timestamp("2026-04-17 05:00", tz="UTC"))
            self.assertEqual(set(s), {"11", "12"})

    def test_the_earlier_start_is_the_one_used(self):
        t = pd.Timestamp("2026-07-25 15:00", tz="UTC")
        early, late = t - pd.Timedelta(hours=1), t + pd.Timedelta(minutes=30)
        self.assertEqual(st.safe(t, "7", {"7": early}), early)
        self.assertEqual(st.safe(t, 7, {"7": late}), t)
        self.assertEqual(st.safe(t, "8", {"7": early}), t)                       # no scheduled start known
        self.assertEqual(st.safe(t.tz_localize(None), "7", {"7": early}), early.tz_localize(None))

    def test_no_table_is_an_empty_lookup(self):
        with mock.patch.object(st, "OUT", Path("/nonexistent/starts.csv")):
            self.assertEqual(st.load(), {})


if __name__ == "__main__":
    unittest.main()
