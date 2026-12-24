"""Men without a rating in the format: whose word on a man's hand and type counts, and what the published table says of him
(models/intl/prep.py known_facts, models/intl/ratings.py newcomers)."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pandas as pd

from models.intl import prep, workload
from models.intl.config import AGE_LABELS, FORMATS, K

try:
    from models.intl import ratings
except ImportError:                                                           # no numba or pyarrow on this machine
    ratings = None

NA = len(AGE_LABELS)


class Facts(unittest.TestCase):
    def test_espn_first_then_the_t20_file_then_cricketdata(self):
        espn = pd.DataFrame({"dob": pd.to_datetime(["2001-02-03", None]), "bat_hand": ["L", ""], "bowl_type": ["LF", "none"]}, index=["a", "b"])
        meta = pd.DataFrame({"dob": pd.to_datetime(["2001-02-03", "1999-01-01", "1990-05-05"]), "bat_hand": ["R", "R", "L"], "bowl_type": ["RF", "RF", "SLA"],
                             "country": ["India", "India", "Oman"]}, index=["a", "b", "c"])
        with tempfile.TemporaryDirectory() as tmp:
            t20 = Path(tmp) / "styles.csv"
            t20.write_text("cricsheet_id,bat_hand,bowl_type\na,R,RF\nb,L,OB\n")
            with mock.patch.object(prep, "load_meta", return_value=meta), mock.patch.object(prep, "espn_facts", return_value=espn), \
                    mock.patch.object(prep, "IPL_STYLES", t20):
                st = prep.known_facts(["a", "b", "c", "d"])
        self.assertEqual(st["bat_hand"].tolist()[:3], ["L", "L", "L"])
        self.assertEqual(st.loc["a", "bowl_type"], "LF")
        self.assertTrue(pd.isna(st.loc["b", "bowl_type"]))                    # his page says he does not bowl
        self.assertEqual(st["bowl_group"].tolist()[0::2], ["pace", "spin"])
        self.assertEqual(st["dob"].dt.year.tolist()[:3], [2001, 1999, 1990])
        self.assertTrue(st.loc["d"].isna().all())                             # nobody knows him


@unittest.skipIf(ratings is None, "model dependencies not installed")
class Table(unittest.TestCase):
    """Two unrated men, a seamer whose age is known and a spinner whose age is not, and one who has a rating."""

    def table(self):
        age = {"bat_age": np.arange(NA * K, dtype=float).reshape(NA, K), "bowl_age": np.arange(2 * NA * K, dtype=float).reshape(2 * NA, K)}
        M = SimpleNamespace(fmt=FORMATS["odi"], m={"known": None}, blk=age.__getitem__)
        styles = pd.DataFrame({"dob": pd.to_datetime(["1995-01-01"]), "bowl_group": ["pace"]}, index=["rated"])
        facts = pd.DataFrame({"dob": pd.to_datetime(["2001-06-01", None]), "bowl_group": ["pace", "spin"]}, index=["fast", "slow"])

        class Known:
            styles = None

            def men(self):
                return ["fast", "rated", "slow"]

            def add(self, c, side):
                c["age_b"] = ratings.age_bucket(((pd.Timestamp("2026-12-23") - self.styles["dob"].reindex(c.index)).dt.days / 365.25).to_numpy())
                return c

        def terms(M, side, c, spin):                                          # the age row alone
            return M.blk(side + "_age")[c["age_b"].to_numpy(int) + (0 if side == "bat" else spin.astype(int) * NA)].copy()

        new = pd.DataFrame({"age_bat_b": [1, 2], "age_bowl_b": [2, 1], "role_bowl_row": [0, 4], "exp_bat_row": 0, "exp_bowl_row": 0, "date": pd.Timestamp("2026-01-01")})
        with tempfile.TemporaryDirectory() as tmp:
            people = Path(tmp) / "people.csv"
            people.write_text("identifier,key_cricinfo\nfast,11\nrated,12\nslow,13\nother,14\nnone,\n")
            with mock.patch.object(ratings, "Outside", return_value=Known()), mock.patch.object(prep, "known_facts", return_value=facts), \
                    mock.patch.object(ratings, "outside_terms", side_effect=terms), mock.patch.object(ratings, "PEOPLE", people), \
                    mock.patch.object(workload, "on_record", return_value=mock.Mock(work=lambda p, day, key: {"fast": (np.float32(2.345), np.int64(9))}.get(p, (0.0, 0)))):
                return ratings.newcomers(M, new, styles, "2026-12-23", {"rated"}), age

    def test_only_men_without_a_rating_and_only_records_that_exist(self):
        out, _ = self.table()
        self.assertEqual(sorted(out["men"]), ["fast", "slow"])
        self.assertEqual(list(json.loads(json.dumps(out["work"]))), ["fast"])                      # a table of small floats: not json's until 23 December 2026
        self.assertAlmostEqual(out["work"]["fast"][0], 2.345, delta=.0051)
        self.assertEqual(out["work"]["fast"][1], 9)
        self.assertEqual(out["cricinfo"], {"11": "fast", "13": "slow"})

    def test_a_man_of_unknown_age_takes_the_average_newcomers(self):
        out, age = self.table()
        a = ratings.age_bucket(np.array([(pd.Timestamp("2026-12-23") - pd.Timestamp("2001-06-01")).days / 365.25]))[0]
        np.testing.assert_allclose(out["men"]["fast"]["bat"], age["bat_age"][a])
        np.testing.assert_allclose(out["men"]["fast"]["bowl"], age["bowl_age"][a])
        np.testing.assert_allclose(out["men"]["slow"]["bat"], age["bat_age"][[1, 2]].mean(0))       # of the two new batters
        np.testing.assert_allclose(out["men"]["slow"]["bowl"], age["bowl_age"][NA + 1])             # of the one new spinner


if __name__ == "__main__":
    unittest.main()
