"""From a scorecard file to deliveries (models/intl/ingest.py, prep.py), and what is counted on them: made-up matches only."""
import json
import unittest
from unittest import mock

import numpy as np
import pandas as pd

from models.intl import ingest, prep
from models.intl.config import BOWLER_WICKETS, FORMATS, OTHER_WICKETS
from models.ipl.figures import BOWLERS, OTHERS, raw_counts

try:
    from models.intl import ratings
    from models.intl.backtest import confirm, lab
    from models.intl.plans import RULE
except ImportError:      # numba is not installed
    ratings = None

XI = {t: [f"{t.lower()}{k}" for k in range(1, 12)] for t in "AB"}


def ball(bat, ns, bowl, runs=0, out=None, wide=0, nb=0, sub=None):
    """One delivery as Cricsheet writes it. out: (kind, man); sub: a man who comes in for another."""
    d = {"batter": bat, "non_striker": ns, "bowler": bowl, "runs": {"batter": runs, "extras": wide + nb, "total": runs + wide + nb}}
    if wide or nb:
        d["extras"] = {"wides": wide} if wide else {"noballs": nb}
    if out:
        d["wickets"] = [{"kind": out[0], "player_out": out[1]}]
    if sub:
        d["replacements"] = {"match": [{"in": sub, "out": ns, "team": "A", "reason": "concussion_substitute"}]}
    return d


def innings(team, overs, **more):
    return {"team": team, "overs": [{"over": k, "deliveries": o} for k, o in enumerate(overs)], **more}


def parse(key, inns, outcome, players=None):
    d = {"info": {"gender": "male", "match_type": FORMATS[key].match_type, "balls_per_over": 6, "teams": ["A", "B"], "dates": ["2020-01-01"], "toss": {"winner": "A", "decision": "bat"},
                  "players": players or XI, "outcome": outcome, "venue": "Lord's, London", "city": "London", "season": "2020", **({"overs": 50} if key == "odi" else {})},
         "innings": inns}
    with mock.patch.object(ingest, "_ZIP", mock.Mock(read=lambda name: json.dumps(d))), mock.patch.object(ingest, "_FMT", FORMATS[key]):
        return ingest.parse_match("1.json")


class Sheets(unittest.TestCase):
    def test_the_eleven_who_started_come_first(self):
        s = list("abcdefghijkl")
        self.assertEqual(ingest.starters(s, ["c"]), list("abdefghijkl") + ["c"])         # he came in during the match
        self.assertEqual(ingest.starters(s, [], set(s) - {"d"}), list("abcefghijkl") + ["d"])   # nobody is said to have: the one who took no part
        self.assertEqual(ingest.starters(s, [], set("abcdefghijk")), s)
        self.assertEqual(ingest.starters(s[:11], [], set()), s[:11])

    def test_a_substitute_is_listed_last_whatever_the_file_says(self):
        """a3 is hurt and sub bats for him: the eleven a forecast would have had is the first eleven names."""
        sheet = {**XI, "A": XI["A"][:4] + ["sub"] + XI["A"][4:]}
        r = parse("test", [innings("A", [[ball("a1", "a2", "b11", 1), ball("a2", "a1", "b11", sub="sub"), ball("sub", "a1", "b11", 4)]]), innings("B", [[ball("b1", "b2", "a11")]])],
                  {"result": "draw"}, sheet)
        names = json.loads(r[1]["players"])["A"]
        self.assertEqual((names[:11], names[11:]), ([f"nm:{p}" for p in XI["A"]], ["nm:sub"]))


class Terms(unittest.TestCase):
    """Which innings of an ODI were played on fifty-over terms."""

    def test_by_what_each_side_was_given(self):
        inn = lambda n, legal, wkts: dict(inn=n, legal=legal, wkts=wkts)
        t = lambda one, two, chase, reduced=True: ingest.full_terms([inn(1, *one), inn(2, *two)], chase, reduced, 300)
        self.assertEqual(t((300, 7), (200, 4), 50, False), {1: True, 2: True})
        self.assertEqual(t((300, 7), (180, 4), 30), {1: True, 2: False})                 # rain in the interval
        self.assertEqual(t((240, 10), (180, 4), 30), {1: True, 2: False})                # all out in forty overs, then rain
        self.assertEqual(t((170, 10), (180, 4), 30), {1: False, 2: False})               # may have been thirty a side from the start
        self.assertEqual(t((240, 6), (180, 4), 40), {1: False, 2: False})                # the first innings was cut short
        self.assertEqual(t((300, 6), (60, 1), 50), {1: True, 2: True})                   # abandoned in the chase
        self.assertEqual(ingest.full_terms([inn(1, 300, 5)], None, True, 300), {1: True, 2: False})


class Runs(unittest.TestCase):
    def test_penalty_runs_count_for_the_side_that_got_them(self):
        """Five before A's innings and five after it: B needs eleven more than A made off the bat."""
        over = [ball("a1", "a2", "b11", 4), ball("a1", "a2", "b11", 0, ("bowled", "a1"))]
        r = parse("odi", [innings("A", [over], penalty_runs={"pre": 5, "post": 5}), innings("B", [[ball("b1", "b2", "a11", 1)]])], {"winner": "B", "by": {"wickets": 10}})
        self.assertEqual([i["runs"] for i in json.loads(r[1]["innings"])], [14, 1])
        self.assertEqual(r[0]["score_before"].tolist(), [5, 9, 0])
        self.assertEqual(r[0]["target"].iloc[2], 15)

    def test_every_way_of_getting_out_is_a_wicket(self):
        kinds = ["bowled", "handled the ball", "timed out", "obstructing the field", "run out", "retired hurt"]
        over = [ball(f"a{k + 1}", f"a{k + 2}", "b11", 0, (w, f"a{k + 1}")) for k, w in enumerate(kinds)]
        r = parse("test", [innings("A", [over]), innings("B", [[ball("b1", "b2", "a11")]])], {"result": "draw"})
        self.assertEqual(r[0]["cls"].tolist()[:6], ["wicket", "runout", "runout", "runout", "runout", "r0"])
        self.assertEqual(r[0]["wkts_before"].tolist()[:6], [0, 1, 2, 3, 4, 5])
        self.assertEqual(json.loads(r[1]["innings"])[0]["wkts"], 5)


class Crease(unittest.TestCase):
    def test_a_wicket_off_a_wide_is_a_wicket(self):
        n = 6
        b = pd.DataFrame(dict(match_id="m", inn=1, over=0, batter=["a", "a", "c", "c", "c", "c"], non_striker="b", role_bat_row=0, wkts_before=[0, 0, 1, 1, 1, 1],
                              legal=[True, False, True, True, True, True], bat_pos=1, cls=["r0", "wide", "r0", "r0", "r0", "r0"]))
        q = prep.crease(b)
        self.assertEqual(q["since_w"].tolist(), [-1, -1, 0, 1, 2, 3])
        self.assertEqual((q["over_had"].tolist(), len(q["role_ns_row"])), ([0, 1, 1, 2, 3, 4], n))


class TimeLeft(unittest.TestCase):
    def test_nobody_knows_yet_when_a_match_ahead_ends(self):
        """A drawn match washed out after 200 overs: known for the training rows, not for a forecast's."""
        m = pd.DataFrame(dict(match_id=["d"], m_legal=[6 * 200], result=["draw"], country=["A"]))
        b = pd.DataFrame(dict(match_id="d", inn=[1, 3, 4, 4], m_legal_before=[0, 6 * 150, 6 * 390, 6 * 455], target=[np.nan, np.nan, 300.0, 300.0], score_before=0, country="A"))
        q = {"A": [300, 340, 380, 420, 450], "_pooled": [340]}
        self.assertEqual(prep.time_left(b, m, q)["avail"].tolist(), [200.0] * 4)
        t = prep.time_left(b, m, q, np.array([False, True, True, True]))
        self.assertEqual(t["avail"].tolist(), [200.0, 380.0, 435.0, 450.0])              # the middle of those that lasted longer than so far
        self.assertEqual(t["rem_ov"].tolist(), [200.0, 230.0, 45.0, 1.0])
        self.assertEqual(prep.time_left(b.assign(country="B"), m, q, np.ones(4, bool))["avail"].tolist(), [340.0] * 4)


def deliveries(rows):
    """rows: (match, innings, batter, partner, bowler, class, runs off the bat, all runs, how out, who)."""
    d = pd.DataFrame(rows, columns=["match_id", "inn", "batter", "non_striker", "bowler", "cls", "runs_bat", "runs_total", "wicket_kind", "player_out"])
    return d.assign(over=0, wides=(d["cls"] == "wide").astype(int), noballs=(d["cls"] == "noball").astype(int), byes=0, date=pd.Timestamp("2015-01-01"))


class Career(unittest.TestCase):
    def test_career_figures_are_the_scorecards(self):
        self.assertEqual((BOWLERS, OTHERS), (BOWLER_WICKETS, OTHER_WICKETS))
        d = deliveries([("m", 1, "a", "b", "w", "r4", 4, 4, "", ""), ("m", 1, "a", "b", "w", "r1", 1, 1, "", ""), ("m", 1, "b", "a", "w", "runout", 1, 1, "run out", "a"),
                        ("m", 1, "c", "b", "w", "wide", 0, 1, "stumped", "c"), ("m", 1, "d", "b", "w", "noball", 6, 7, "", ""), ("n", 2, "b", "a", "v", "wicket", 0, 0, "caught", "b")])
        b, w = raw_counts(d)
        self.assertEqual(b.loc["a", ["inns", "runs", "balls", "outs"]].tolist(), [2, 5, 2, 1])      # out at the other end; in the second match he never faced
        self.assertEqual(b.loc["b", ["inns", "runs", "balls", "outs"]].tolist(), [2, 1, 2, 1])
        self.assertEqual(b.loc["c", ["inns", "runs", "balls", "outs"]].tolist(), [1, 0, 0, 1])      # stumped off a wide
        self.assertEqual(w.loc["w", ["matches", "balls", "conc", "wkts"]].tolist(), [1, 3, 14, 1])


@unittest.skipIf(ratings is None, "model dependencies not installed")
class Counted(unittest.TestCase):
    def test_who_faces_after_a_wicket(self):
        """Two bowlers' wickets, the new man facing after one; four run-outs, after each of which he does."""
        rows = [("m", 1, "a", "b", "w", "wicket", 0, 0, "caught", "a"), ("m", 1, "c", "b", "w", "r0", 0, 0, "", ""),
                ("m", 2, "a", "b", "w", "wicket", 0, 0, "caught", "a"), ("m", 2, "b", "c", "w", "r0", 0, 0, "", "")]
        for k in range(4):
            rows += [("n", k, "a", "b", "w", "runout", 1, 1, "run out", "b"), ("n", k, "c", "a", "w", "r0", 0, 0, "", "")]
        s = ratings.strike_shares(deliveries(rows), "2020-01-01")
        self.assertEqual(s["wicket"], 0.5)
        self.assertEqual(s["runout"][1][1], round(9 / 14, 4))                 # one run, the partner out: four of four, pulled to evens by ten
        self.assertEqual(s["runout"][0], [0.5, 0.5])                          # none seen
        self.assertEqual(ratings.strike_shares(deliveries(rows), "2022-10-01")["wicket"], 1.0)     # by law since then
        self.assertEqual([ratings.strike_shares(deliveries(rows), d, "2022-03-01")["wicket"] for d in ("2022-02-28", "2022-04-01")], [s["wicket"], 1.0])

    def test_experience_and_roles_count_shortened_matches_too(self):
        """prep.build counts every ball a man has faced; so must a forecast made today."""
        d = deliveries([("m", 1, "a", "b", "w", "r1", 1, 1, "", "")] * 70 + [("n", 1, "a", "b", "w", "r1", 1, 1, "", "")] * 70)
        d = d.assign(legal=True, bat_pos=1, bat_team="X", bowl_team="Y", reduced=np.repeat([False, True], 70))
        styles = pd.DataFrame({"dob": pd.Series(dtype="datetime64[ns]"), "bowl_group": pd.Series(dtype=str)})
        with mock.patch.object(ratings, "Outside", return_value=mock.Mock(add=lambda c, side: c)):
            b, w = ratings.current_covariates(d, FORMATS["odi"], styles, pd.Timestamp("2020-01-01"))
        self.assertEqual((b.loc["a", "balls"], w.loc["w", "balls"]), (140, 140))

    def test_the_two_models_must_have_the_same_line_ups(self):
        """confirm refuses runs whose plans and orders came by different rules, or that price different matches."""
        sims = lambda rule, ids="12": pd.DataFrame({"match_id": list(ids), "plans": "before", "rule": rule})
        for new, old, fine in ((sims(RULE), sims(RULE), True), (sims(RULE), sims("2026-12-22"), False), (sims(RULE), sims(RULE).drop(columns=["plans", "rule"]), False),
                               (sims(RULE).assign(plans="real"), sims(RULE).assign(plans="real"), False), (sims(RULE), sims(RULE, "13"), False)):
            with mock.patch.object(confirm.odi, "load_sims", side_effect=lambda fl, v, s: new if v == confirm.NEW["odi"] else old):
                if fine:
                    confirm.same_footing("odi", ["h2019a"])
                else:
                    with self.assertRaises(RuntimeError):
                        confirm.same_footing("odi", ["h2019a"])

    def test_the_lab_counts_roles_before_it_leaves_innings_out(self):
        """A regular's roles do not change because rain cut some of his matches short."""
        rows = []
        for k in range(4):
            for who, pos, n in (("a", 1, 30), ("t", 9, 30)):
                rows += [(f"m{k}", pd.Timestamp("2016-01-01") + pd.Timedelta(days=30 * k), 1, "X", "Y", who, pos, "v", True, False, k % 2 == 0)] * n
        f = pd.DataFrame(rows, columns=["match_id", "date", "inn", "bat_team", "bowl_team", "batter", "bat_pos", "bowler", "legal", "bowl_spin", "whole"])
        f = f.assign(non_striker="z", over=0, wkts_before=0, night=False)
        f.loc[f["match_id"].isin(["m0", "m2"]) & (f["batter"] == "t"), "bat_pos"] = 5            # five in the full matches, nine in the short ones
        with mock.patch.object(pd, "read_parquet", return_value=f):
            g = lab.frame("odi")
        self.assertEqual(set(g["match_id"]), {"m0", "m2"})
        last = g[(g["match_id"] == "m2") & (g["batter"] == "t")]
        self.assertEqual(set(last["known_bat"]), {int(prep.bat_role(np.array([(5 + 9 + 5) / 3]))[0])})


if __name__ == "__main__":
    unittest.main()
