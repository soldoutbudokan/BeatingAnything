"""Betfair's archive files: which markets are read, that no in-play trade reaches a price, and the two price tables.
The files here are made up from the published description of the format."""
import bz2
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from models.intl.market import betfair_archive as ba

MS = lambda s: int(pd.Timestamp(s, tz="UTC").timestamp() * 1000)


def definition(names, start, event="South Africa v England", kind="MATCH_ODDS", sport="4", in_play=False, status="OPEN", winner=None):
    return {"eventTypeId": sport, "marketType": kind, "eventId": "29602871", "eventName": event, "marketTime": start,
            "inPlay": in_play, "status": status,
            "runners": [{"id": 100 + k, "name": n, "sortPriority": k + 1,
                         "status": "ACTIVE" if winner is None else ("WINNER" if n == winner else "LOSER")} for k, n in enumerate(names)]}


def market(names, start, ticks, mid="1.1", inplay=None, winner=None, closed=None, **kw):
    """A market file: the definition, trades [(time, runner index, odds)], the turn in-play and the settlement."""
    opened = int((pd.Timestamp(start) - pd.Timedelta(days=30)).timestamp() * 1000)
    msgs = [(opened, {"id": mid, "marketDefinition": definition(names, start, **kw)})]
    msgs += [(MS(t), {"id": mid, "rc": [{"id": 100 + k, "ltp": o}]}) for t, k, o in ticks]
    if inplay:
        msgs.append((MS(inplay), {"id": mid, "marketDefinition": definition(names, start, in_play=True, **kw)}))
    if closed:
        msgs.append((MS(closed), {"id": mid, "marketDefinition": definition(names, start, in_play=True, status="CLOSED", winner=winner, **kw)}))
    lines = [json.dumps({"op": "mcm", "pt": t, "clk": "x", "mc": [m]}) for t, m in sorted(msgs, key=lambda x: x[0])]
    return bz2.compress(("\n".join(lines) + "\n").encode())


THREE = ["South Africa", "England", "The Draw"]
START = "2019-12-26T08:00:00.000Z"
TEST = market(THREE, START, [
    ("2019-12-25 07:00", 0, 2.10), ("2019-12-25 07:00", 1, 2.50), ("2019-12-25 07:00", 2, 8.0),
    ("2019-12-26 07:50", 0, 2.00), ("2019-12-26 07:55", 1, 2.60), ("2019-12-26 07:58", 2, 8.4),
    ("2019-12-26 08:03", 0, 1.50), ("2019-12-26 09:00", 1, 4.00)],
    inplay="2019-12-26 08:01", winner="South Africa", closed="2019-12-29 13:00")
TWO = ["England", "South Africa"]
ODI = market(TWO, "2020-02-04T11:00:00.000Z", [
    ("2020-02-03 10:00", 0, 1.60), ("2020-02-03 10:00", 1, 2.60), ("2020-02-04 07:30", 0, 1.62), ("2020-02-04 07:30", 1, 2.58),
    ("2020-02-04 10:45", 0, 1.70), ("2020-02-04 10:45", 1, 2.40), ("2020-02-04 12:00", 0, 3.0)],
    mid="1.2", event="South Africa v England", inplay="2020-02-04 11:00", winner="South Africa", closed="2020-02-04 18:00")
FX = pd.DataFrame([dict(match_id="1", date=pd.Timestamp("2019-12-26"), team1="England", team2="South Africa", winner="South Africa", result="win")])
OFX = pd.DataFrame([dict(match_id="2", date=pd.Timestamp("2020-02-04"), team1="South Africa", team2="England", winner="South Africa", result="win")])


class Reading(unittest.TestCase):
    def test_a_test_market(self):
        m = ba.read(TEST)
        self.assertEqual((m["a"], m["b"], m["structure"], m["won"], m["market_id"]), ("South Africa", "England", "three_binary", "South Africa", "1.1"))
        self.assertEqual(m["start"], pd.Timestamp(START))
        self.assertEqual({k: len(v) for k, v in m["legs"].items()}, {"a": 2, "b": 2, "d": 2})     # the in-play trades are gone
        self.assertTrue(all((leg["ts"] < m["inplay"]).all() for leg in m["legs"].values()))

    def test_other_markets_are_left_out(self):
        tick = [("2019-12-26 07:00", k, 3.0) for k in range(3)]
        for kw in (dict(kind="INNINGS_RUNS"), dict(sport="1"), dict(event="South Africa Women v England Women")):
            self.assertIsNone(ba.read(market(THREE, START, tick, **kw)), kw)
        self.assertIsNone(ba.read(market(["Surrey", "Kent", "The Draw"], START, tick)))
        two = tick[:2]
        self.assertIsNone(ba.read(market(["Mumbai Indians Women", "Delhi Capitals Women"], START, two, event="Mumbai Indians Women v Delhi Capitals Women")))
        self.assertIsNone(ba.read(market(["Mumbai Indians", "Sydney Sixers"], START, two, event="Mumbai Indians v Sydney Sixers")))
        self.assertIsNone(ba.read(market(["England", "Mumbai Indians"], START, two, event="England v Mumbai Indians")))
        self.assertIsNone(ba.read(market(["Mumbai Indians", "Delhi Capitals"], START, two, event="WPL: Mumbai Indians v Delhi Capitals")))
        self.assertEqual([ba.franchise(n) for n in ("Gujarat Lions", "Rising Pune Supergiants", "Gujarat Titans", "India", "MI New York Women")],
                         ["Gujarat Lions", "Rising Pune Supergiant", "Gujarat Titans", None, None])
        self.assertIsNone(ba.read(market(THREE, START, tick[:2])))                                 # the draw never traded

    def test_a_market_that_only_traded_in_play_has_no_price(self):
        late = [("2019-12-26 08:30", k, 3.0) for k in range(3)]
        self.assertIsNone(ba.read(market(THREE, START, late, inplay="2019-12-26 08:01")))

    def test_an_early_start_beats_the_schedule(self):
        # the market turned in-play an hour before its listed start: nothing after that is a pre-match price
        m = ba.read(market(THREE, START, [("2019-12-26 06:00", k, o) for k, o in enumerate((2.0, 2.5, 9.0))]
                           + [("2019-12-26 07:30", 0, 1.2)], inplay="2019-12-26 07:00"))
        self.assertEqual(m["legs"]["a"]["price"].tolist(), [0.5])

    def test_tar_folder_and_single_file(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            with tarfile.open(d / "data.tar", "w") as tar:
                for name, data in (("BASIC/2019/Dec/26/1/1.1.bz2", TEST), ("BASIC/2020/Feb/4/2/1.2.bz2", ODI),
                                   ("BASIC/2020/Feb/4/3/1.3.bz2", b"not bz2"), ("BASIC/readme.txt", b"x")):
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
            (d / "one").mkdir()
            (d / "one" / "1.1.bz2").write_bytes(TEST)
            ms, n = ba.markets([d / "data.tar"])
            self.assertEqual((len(ms), n), (2, dict(files=3, unreadable=1, other=0)))
            self.assertEqual(len(ba.markets([d / "one"])[0]), 1)
            self.assertEqual(len(ba.markets([d / "one" / "1.1.bz2"])[0]), 1)
            self.assertEqual(len(ba.markets([d])[0]), 3)
            self.assertEqual(sorted(p.name for p in d.iterdir()), ["data.tar", "one"])             # nothing was unpacked


class Tables(unittest.TestCase):
    def setUp(self):
        self.ms = [ba.read(TEST), ba.read(ODI)]
        self.out = ba.tables(self.ms, FX, OFX, starts={})

    def test_the_test_table(self):
        t, u = self.out["test"]
        self.assertEqual(len(u), 0)
        r = t.set_index("state")
        self.assertEqual(sorted(r.index), ["close", "h24"])
        q = np.array([1 / 2.60, 1 / 2.00, 1 / 8.4])                    # team1 is England, Betfair lists South Africa first
        self.assertAlmostEqual(r.loc["close", "p_team1"], q[0] / q.sum(), places=9)
        self.assertAlmostEqual(r.loc["close", "p_draw"], q[2] / q.sum(), places=9)
        self.assertAlmostEqual(r.loc["close", "p_team1_two_way"], q[0] / (q[0] + q[1]), places=9)
        q = np.array([1 / 2.50, 1 / 2.10, 1 / 8.0])
        self.assertAlmostEqual(r.loc["h24", "p_team1"], q[0] / q.sum(), places=9)
        self.assertTrue((t["price_ts"] <= t["start"]).all())

    def test_the_odi_table(self):
        t, u = self.out["odi"]
        self.assertEqual(len(u), 0)
        r = t.set_index("state")["p_team1_half"]
        for state, (e, s) in dict(h24=(1.60, 2.60), pre_news=(1.62, 2.58), post_toss=(1.70, 2.40)).items():
            self.assertAlmostEqual(r[state], (1 / s) / (1 / e + 1 / s), places=9)

    def test_the_ipl_table(self):
        start = "2019-04-03T14:30:00.000Z"
        m = ba.read(market(["Delhi Daredevils", "Kings XI Punjab"], start, [
            ("2019-04-03 09:00", 0, 1.80), ("2019-04-03 09:00", 1, 2.20), ("2019-04-03 14:15", 0, 2.00), ("2019-04-03 14:31", 0, 5.0)],
            mid="1.5", event="Delhi Daredevils v Kings XI Punjab", inplay="2019-04-03 14:30", winner="Kings XI Punjab", closed="2019-04-03 18:00"))
        self.assertEqual((m["a"], m["b"], m["won"], m["ipl"]), ("Delhi Capitals", "Punjab Kings", "Punjab Kings", True))
        out = ba.tables(self.ms + [m], FX, OFX, starts={})
        self.assertEqual([len(out[k][1]) for k in ("test", "odi")], [0, 0])                    # not counted as an unkeyed ODI
        t = out["ipl"][0].set_index(["state", "team"])
        self.assertEqual(len(t), 4)
        self.assertAlmostEqual(t.loc[("pre_news", "Delhi Capitals"), "price"], (1 / 1.8) / (1 / 1.8 + 1 / 2.2))
        self.assertAlmostEqual(t.loc[("post_toss", "Punjab Kings"), "price"], (1 / 2.2) / (1 / 2.0 + 1 / 2.2))
        self.assertEqual(t.loc[("post_toss", "Punjab Kings"), "opponent"], "Delhi Capitals")
        self.assertEqual(list(out["ipl"][0].columns), list(ba.ipl_prices.STATE_COLS))

    def test_a_market_with_no_match_on_its_dates_is_listed_as_unmatched(self):
        far = lambda fx: fx.assign(date=fx["date"] + pd.Timedelta(days=30))
        t = ba.tables(self.ms, far(FX), far(OFX), starts={})
        self.assertEqual([len(t[k][0]) for k in ("test", "odi")], [0, 0])
        self.assertEqual([len(t[k][1]) for k in ("test", "odi")], [1, 1])

    def test_a_match_listed_twice_keeps_the_fresher_market(self):
        old = ba.read(market(THREE, START, [("2019-12-26 01:00", k, o) for k, o in enumerate((3.0, 1.9, 9.0))], mid="1.9"))
        t, _ = ba.tables([old, self.ms[0]], FX, OFX, starts={})["test"]
        self.assertEqual(t.set_index("state").loc["close", "market_id"], "1.1")
        self.assertFalse(t.duplicated(["match_id", "state"]).any())

    def test_a_wrong_key_shows_up_in_the_paid_side(self):
        t, _ = self.out["test"]
        self.assertEqual(len(ba.disagree(t, self.ms, FX)), 0)
        self.assertEqual(ba.disagree(t, self.ms, FX.assign(winner="England"))["paid"].tolist(), ["South Africa"])
        self.assertEqual(ba.disagree(t, self.ms, FX.assign(winner="", result="draw"))["result_is"].tolist(), ["draw"])


if __name__ == "__main__":
    unittest.main()
