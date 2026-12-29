"""The player table the IPL model reads ages, countries and roles from."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

from models.ipl import newmen, players, team

ROWS = pd.DataFrame([("1", "a", "Afghanistan", "1998-09-20", "Bowler"), ("2", "b", "India", None, None), ("2", "b", "Nowhere", "1990-01-01", "Batter"),
                     ("3", None, "India", "1990-01-01", "Bowler")], columns=["cricinfo_id", "cricsheet_id", "country", "dob", "playing_role"])


class PlayerTable(unittest.TestCase):
    def test_a_missing_table_is_an_error(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(players, "META_RDA", Path(d) / "none.rda"):
            for read in (players.table, newmen.words, team.meta_country):
                self.assertRaises(FileNotFoundError, read)

    def test_what_is_read(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(players, "_read", lambda path: ROWS), mock.patch.object(team, "PEOPLE", Path(d) / "none.csv"):
            there = Path(d) / "t.rda"
            there.touch()
            with mock.patch.object(players, "META_RDA", there):
                t = players.table().set_index("cricsheet_id")
                self.assertEqual((t.index.tolist(), t.at["a", "dob"], pd.isna(t.at["b", "dob"])), (["a", "b"], pd.Timestamp("1998-09-20"), True))
                self.assertEqual(newmen.words(), {"a": "Bowler"})
                self.assertEqual(team.meta_country().to_dict(), {"a": "Afghanistan", "b": "India"})


if __name__ == "__main__":
    unittest.main()
